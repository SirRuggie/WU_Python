from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3

import pytest

from utils.dashboard_local_store import (
    DashboardLocalStore, LocalStoreUnavailable, SCHEMA, local_path, completion_path,
)


def completed(main):
    path = local_path(main)
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO migration_complete VALUES(1,1,?)", ("a" * 64,))
    return DashboardLocalStore.open_completed(main)


def session(token="token", *, expires=200, name="Display name"):
    return {
        "token_hash": token, "user_id": "123", "username": "name",
        "guild_owner": 1, "csrf": "csrf", "expires_at": expires,
        "display_name": name, "avatar_url": None, "is_bot": 0,
    }


def test_compatibility_without_completion_does_not_create_or_move_data(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    with sqlite3.connect(main) as db:
        db.execute("CREATE TABLE sessions(token_hash TEXT PRIMARY KEY)")
        db.execute("INSERT INTO sessions VALUES('legacy')")
    before = main.read_bytes()
    assert DashboardLocalStore.open_completed(main) is None
    assert not local_path(main).exists()
    assert main.read_bytes() == before
    with sqlite3.connect(local_path(main)) as db:
        db.executescript(SCHEMA)
    assert DashboardLocalStore.open_completed(main) is None


def test_required_missing_file_or_marker_fails_without_creating(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    with pytest.raises(LocalStoreUnavailable, match="Restore the verified SQLite backup"):
        DashboardLocalStore.open_completed(main, required=True)
    assert not local_path(main).exists()
    local_path(main).touch()
    with pytest.raises(LocalStoreUnavailable, match=str(local_path(main))):
        DashboardLocalStore.open_completed(main, required=True)


@pytest.mark.parametrize("damage", ["corrupt", "schema", "empty_marker", "bad_version", "bad_digest"])
def test_invalid_local_file_fails_closed(tmp_path, damage):
    main = tmp_path / "dashboard.sqlite"
    store = completed(main)
    path = Path(store.path)
    if damage == "corrupt":
        path.write_bytes(b"invalid SQLite fixture")
    else:
        with sqlite3.connect(path) as db:
            if damage == "schema":
                db.execute("ALTER TABLE sessions ADD COLUMN unexpected TEXT")
            elif damage == "empty_marker":
                db.execute("DELETE FROM migration_complete")
            elif damage == "bad_version":
                db.execute("UPDATE migration_complete SET version=2")
            else:
                db.execute("UPDATE migration_complete SET source_digest='bad'")
    with pytest.raises(LocalStoreUnavailable, match="Restore the verified"):
        DashboardLocalStore.open_completed(main, required=True)


def test_file_loss_during_runtime_fails_closed_without_recreation(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    Path(store.path).unlink()
    with pytest.raises(LocalStoreUnavailable):
        store.claim_delivery("sub", "event", 60, 200)
    assert not Path(store.path).exists()


def test_replaced_marker_cannot_silently_switch_receipt_ledger(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE migration_complete SET source_digest=?", ("b" * 64,))
    with pytest.raises(LocalStoreUnavailable):
        store.session("token", 100)


def test_sessions_preserve_fields_expiry_and_latest_name_semantics(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    store.create_session(session("old", expires=100), now=100)
    store.create_session(session("new"), now=100)
    assert store.session("old", 0) is None
    assert dict(store.session("new", 100)) == session("new")
    assert store.session("new", 200) is None
    # Attribution deliberately retains the latest name even when expired.
    assert store.latest_session_name("123") == "Display name"
    store.create_session(session("latest", expires=300, name=""), now=100)
    assert store.latest_session_name("123") == "name"
    assert store.latest_session_name("missing") is None
    assert store.revoke_session("latest") == 1
    assert store.revoke_session("latest") == 0
    assert os.stat(store.path).st_mode & 0o777 == 0o600
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_failed_session_insert_rolls_back_expiry_prune(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    store.create_session(session("old", expires=100), now=0)
    store.create_session(session("new"), now=0)
    with pytest.raises(LocalStoreUnavailable):
        store.create_session(session("new"), now=100)
    assert store.session("old", 0) is not None


def test_concurrent_duplicate_claim_is_committed_once_and_keeps_original_expiry(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: store.claim_delivery("sub", "event", 60, 200), range(12)))
    assert sum(results) == 1
    assert not store.claim_delivery("sub", "event", 60, 999)
    assert store.prune_claims(200) == 0
    assert store.prune_claims(201) == 1
    assert store.claim_delivery("sub", "event", 60, 300)
    assert store.delete_subscription_claims("sub") == 1
    assert store.delete_subscription_claims("sub") == 0


def test_orphan_cleanup_preserves_live_parent_claims(tmp_path):
    store = completed(tmp_path / "dashboard.sqlite")
    store.claim_delivery("live", "event", 60, 200)
    store.claim_delivery("orphan", "event", 60, 200)
    store.remove_orphan_claims(["live"])
    assert not store.claim_delivery("live", "event", 60, 200)
    assert store.claim_delivery("orphan", "event", 60, 200)


def test_marker_only_recovers_private_receipt_once(tmp_path, caplog):
    main = tmp_path / "dashboard.sqlite"
    store = completed(main)
    receipt = completion_path(main)
    assert receipt.exists()
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert "Recovered dashboard local completion receipt" in caplog.text
    caplog.clear()
    assert DashboardLocalStore.open_completed(main).source_digest == store.source_digest
    assert not caplog.text


def test_receipt_preserves_completion_expectation_when_local_file_is_lost(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    completed(main)
    local_path(main).unlink()
    with pytest.raises(LocalStoreUnavailable):
        DashboardLocalStore.open_completed(main)
    assert not local_path(main).exists()


def test_receipt_only_rejects_unmarked_replacement(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    completed(main)
    with sqlite3.connect(local_path(main)) as db:
        db.execute("DELETE FROM migration_complete")
    with pytest.raises(LocalStoreUnavailable):
        DashboardLocalStore.open_completed(main)


def test_corrupt_or_divergent_receipt_fails_closed(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    completed(main)
    for content in ("bad", '{"version":1,"source_digest":"wrong"}'):
        completion_path(main).write_text(content)
        with pytest.raises(LocalStoreUnavailable):
            DashboardLocalStore.open_completed(main)


def test_session_reads_keep_committed_snapshot_during_local_writer(tmp_path):
    import threading
    import time
    store = completed(tmp_path / "dashboard.sqlite")
    store.create_session(session(), now=100)
    started = threading.Event()
    release = threading.Event()
    def writer():
        with store.tx() as db:
            db.execute("UPDATE sessions SET display_name='Uncommitted' WHERE token_hash='token'")
            started.set()
            release.wait(2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(writer)
        assert started.wait(1)
        try:
            begin = time.monotonic()
            assert store.session("token", 100)["display_name"] == "Display name"
            assert store.latest_session_name("123") == "Display name"
            assert time.monotonic() - begin < 0.2
        finally:
            release.set()
        future.result(timeout=2)
    assert store.latest_session_name("123") == "Uncommitted"
