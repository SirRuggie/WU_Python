"""Fixture-only startup/crash coverage for the one-time A2 storage move."""

import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from unittest.mock import patch

import pytest

from cwl_web.store import Store
from utils.dashboard_local_store import (
    DashboardLocalStore, LocalStoreUnavailable, SESSION_FIELDS, SCHEMA,
    completion_path, local_path,
)
from test_dashboard_local_store import session


LEGACY_CLAIMS = """
CREATE TABLE push_deliveries (
 subscription_id TEXT NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
 event TEXT NOT NULL, offset INTEGER NOT NULL, expires_at INTEGER NOT NULL,
 PRIMARY KEY(subscription_id,event,offset)
);
"""


def seed_legacy(main, *, columns=9, claims=True):
    """Literal source tables remain intentional pre-A2 migration fixtures."""
    definitions = (
        "token_hash TEXT PRIMARY KEY", "user_id TEXT NOT NULL", "username TEXT NOT NULL",
        "guild_owner INTEGER NOT NULL", "csrf TEXT NOT NULL", "expires_at INTEGER NOT NULL",
        "display_name TEXT", "avatar_url TEXT", "is_bot INTEGER NOT NULL DEFAULT 0",
    )
    values = [session('valid', expires=300), session('expired', expires=10), session('robot', expires=400)]
    values[-1]['is_bot'] = 1
    values[0]['display_name'] = None
    values[1]['avatar_url'] = 'https://fixture.invalid/avatar.png'
    with sqlite3.connect(main) as db:
        db.execute('CREATE TABLE sessions (' + ','.join(definitions[:columns]) + ')')
        for value in values:
            db.execute('INSERT INTO sessions VALUES (' + ','.join('?' for _ in range(columns)) + ')',
                       tuple(value[field] for field in SESSION_FIELDS[:columns]))
        if claims:
            db.executescript(LEGACY_CLAIMS)
            db.executemany('INSERT INTO push_deliveries VALUES (?,?,?,?)',
                           [('sub', f'event-{i}', i * 60, 900 + i) for i in range(4)])
    return [dict(zip(SESSION_FIELDS, [value[field] if field in SESSION_FIELDS[:columns]
                                    else 0 if field == 'is_bot' else None for field in SESSION_FIELDS]))
            for value in values]


def rows(path, table):
    with sqlite3.connect(path) as db:
        return db.execute(f'SELECT * FROM {table} ORDER BY 1,2,3').fetchall()


def assert_legacy_absent(main):
    with sqlite3.connect(main) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name IN ('sessions','push_deliveries')").fetchall() == []


@pytest.mark.parametrize('columns', [6, 7, 8, 9])
@pytest.mark.parametrize('claims', [False, True])
def test_exact_legacy_field_coverage_and_known_optional_defaults(tmp_path, columns, claims):
    main = tmp_path / 'fixture.sqlite'
    expected = seed_legacy(main, columns=columns, claims=claims)
    store = DashboardLocalStore.migrate_legacy(main)
    with store.read() as db:
        actual = [dict(row) for row in db.execute('SELECT * FROM sessions ORDER BY token_hash')]
        assert actual == sorted(expected, key=lambda row: row['token_hash'])
        assert db.execute('SELECT COUNT(*) FROM push_deliveries').fetchone()[0] == (4 if claims else 0)
    assert_legacy_absent(main)
    assert completion_path(main).exists()
    assert len(store.source_digest) == 64
    assert store.session('expired', 100) is None
    assert store.session('valid', 100)


def test_identical_keys_retained_missing_keys_inserted_and_local_superset_preserved(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    values = seed_legacy(main)
    with sqlite3.connect(local_path(main)) as db:
        db.executescript(SCHEMA)
        for value in (values[0], session('local-only')):
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)', tuple(value[field] for field in SESSION_FIELDS))
        db.execute("INSERT INTO push_deliveries VALUES('sub','event-0',0,900)")
        db.execute("INSERT INTO push_deliveries VALUES('extra','local-only',60,999)")
    store = DashboardLocalStore.migrate_legacy(main)
    assert store.session('local-only', 100)
    assert len(rows(store.path, 'sessions')) == 4
    assert len(rows(store.path, 'push_deliveries')) == 5
    assert_legacy_absent(main)


@pytest.mark.parametrize('table', ['sessions', 'push_deliveries'])
def test_divergent_same_key_stops_without_overwriting_or_marker(tmp_path, table):
    main = tmp_path / 'fixture.sqlite'
    expected = seed_legacy(main)
    with sqlite3.connect(local_path(main)) as db:
        db.executescript(SCHEMA)
        if table == 'sessions':
            value = expected[0] | {'username': 'Conflicting identity'}
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)', tuple(value[field] for field in SESSION_FIELDS))
        else:
            db.execute("INSERT INTO push_deliveries VALUES('sub','event-0',0,999999)")
    before = rows(local_path(main), table)
    with pytest.raises(LocalStoreUnavailable, match='divergent'):
        DashboardLocalStore.migrate_legacy(main)
    assert rows(local_path(main), table) == before
    assert len(rows(main, 'sessions')) == 3
    assert rows(local_path(main), 'migration_complete') == []
    assert not completion_path(main).exists()


@pytest.mark.parametrize('phase', ['before_local_commit', 'after_local_commit', 'receipt', 'before_main_commit'])
def test_crash_boundaries_leave_recoverable_authority(tmp_path, phase):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    connect = sqlite3.connect
    class CrashConnection(sqlite3.Connection):
        def execute(self, sql, parameters=(), /):
            if phase == 'before_local_commit' and str(self.file) == str(local_path(main)) and sql.startswith('INSERT INTO migration_complete'):
                raise OSError('fixture crash before marker commit')
            return super().execute(sql, parameters)
        def commit(self):
            if phase == 'before_main_commit' and str(self.file) == str(main):
                raise OSError('fixture crash before main commit')
            return super().commit()
    def crash_connect(file, *args, **kwargs):
        # Read-only URI verification should use ordinary connections.
        if not kwargs.get('uri'):
            kwargs['factory'] = CrashConnection
            db = connect(file, *args, **kwargs)
            db.file = file
            return db
        return connect(file, *args, **kwargs)
    if phase == 'after_local_commit':
        interception = patch.object(DashboardLocalStore, '__init__', side_effect=OSError('fixture crash before readback'))
    elif phase == 'receipt':
        interception = patch.object(DashboardLocalStore, 'write_completion_receipt', side_effect=OSError('fixture receipt failure'))
    else:
        interception = patch('utils.dashboard_local_store.sqlite3.connect', side_effect=crash_connect)
    with interception, pytest.raises(LocalStoreUnavailable):
        DashboardLocalStore.migrate_legacy(main)
    assert len(rows(main, 'sessions')) == 3
    assert len(rows(main, 'push_deliveries')) == 4
    if phase != 'before_local_commit':
        assert len(rows(local_path(main), 'migration_complete')) == 1
    recovered = DashboardLocalStore.migrate_legacy(main)
    assert len(rows(recovered.path, 'sessions')) == 3
    assert len(rows(recovered.path, 'push_deliveries')) == 4
    assert_legacy_absent(main)
    assert completion_path(main).exists()


def test_completed_local_wins_after_cleanup_before_publish_and_old_mongo_restore(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    snapshot = tmp_path / 'old-mongo.sqlite'
    shutil.copyfile(main, snapshot)
    store = DashboardLocalStore.migrate_legacy(main)
    assert store.revoke_session('valid') == 1
    store.prune_claims(10000)
    store.claim_delivery('sub', 'new-event', 30, 10000)
    digest = store.source_digest
    for _ in range(2):
        # Simulate Mongo restoring its old durable snapshot after an uncertain
        # startup publish. Even a divergent old key must never be imported again.
        shutil.copyfile(snapshot, main)
        with sqlite3.connect(main) as db:
            db.execute("UPDATE sessions SET username='stale identity'")
        recovered = DashboardLocalStore.migrate_legacy(main)
        assert recovered.source_digest == digest
        assert recovered.session('valid', 100) is None
        assert len(rows(recovered.path, 'push_deliveries')) == 1
        assert not recovered.claim_delivery('sub', 'new-event', 30, 10000)
        assert_legacy_absent(main)


@pytest.mark.parametrize('damage', ['missing', 'empty', 'corrupt', 'unmarked', 'schema', 'receipt'])
def test_completed_loss_and_damage_refuse_startup_even_with_old_source(tmp_path, damage):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    snapshot = tmp_path / 'old.sqlite'
    shutil.copyfile(main, snapshot)
    DashboardLocalStore.migrate_legacy(main)
    shutil.copyfile(snapshot, main)
    if damage in ('missing', 'empty', 'corrupt'):
        local_path(main).unlink()
        if damage != 'missing':
            local_path(main).write_bytes(b'' if damage == 'empty' else b'broken fixture')
    elif damage == 'receipt':
        completion_path(main).write_text('{"version":1,"source_digest":"wrong"}')
    else:
        with sqlite3.connect(local_path(main)) as db:
            db.execute('DELETE FROM migration_complete' if damage == 'unmarked' else 'ALTER TABLE sessions ADD COLUMN unexpected TEXT')
    with pytest.raises(LocalStoreUnavailable, match='Restore the verified SQLite backup'):
        DashboardLocalStore.migrate_legacy(main)
    assert len(rows(main, 'sessions')) == 3


def test_existing_migrated_main_without_both_local_signals_is_not_fresh_install(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    with sqlite3.connect(main) as db:
        db.execute('CREATE TABLE durable_business(id INTEGER PRIMARY KEY)')
    with pytest.raises(LocalStoreUnavailable):
        DashboardLocalStore.migrate_legacy(main)
    assert not local_path(main).exists()


def test_marker_checks_replace_full_integrity_scan_on_every_operation(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    store = DashboardLocalStore.migrate_legacy(main)
    with patch.object(store, '_validate', side_effect=AssertionError('full scan on hot path')):
        assert store.session('valid', 100)
        assert store.latest_session_name('123')
        assert store.claim_delivery('sub', 'new', 30, 1000)
        store.revoke_session('valid')
    with sqlite3.connect(store.path) as db:
        db.execute('DELETE FROM migration_complete')
    with pytest.raises(LocalStoreUnavailable):
        store.claim_delivery('sub', 'forbidden', 30, 1000)


@pytest.mark.parametrize('accounts', [26, 65, 125])
def test_migration_preserves_every_other_table_schema_content_and_pool_counts(tmp_path, accounts):
    main = tmp_path / 'fixture.sqlite'
    initial = Store(str(main))
    initial._writer.shutdown(wait=True)
    with initial.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'Fixture')")
        db.execute("INSERT INTO clans(tag,name) VALUES('#CLAN','Fixture clan')")
        for i in range(accounts):
            tag = f'#FIX{i:05}'
            db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES(1,?,?,?,0,?,18)",
                       (tag, str(100+i), 'lazy' if i % 3 == 0 else 'main', f'Fixture {i}'))
            db.execute('INSERT INTO roster_entries(season_id,tag,manual_weight,assigned_clan_tag,kept) VALUES(1,?,176000,?,?)',
                       (tag, '#CLAN' if i % 4 else None, int(i % 5 == 0)))
        db.execute("INSERT INTO push_subscriptions(id,user_id,subscription,enabled,tags,war,cwl,offsets,updated_at) VALUES('sub','123','{}',1,'[]',1,1,'[30]',100)")
    local_path(main).unlink()
    completion_path(main).unlink()
    seed_legacy(main)
    def evidence():
        with sqlite3.connect(main) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('sessions','push_deliveries') ORDER BY name")]
            values = {table: db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall() for table in tables}
            schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE tbl_name NOT IN ('sessions','push_deliveries') ORDER BY type,name").fetchall()
            pools = db.execute('SELECT s.pool,COUNT(*),SUM(r.assigned_clan_tag IS NOT NULL),SUM(r.kept) FROM signups s JOIN roster_entries r USING(season_id,tag) GROUP BY s.pool ORDER BY s.pool').fetchall()
        return {'schema': schema, 'rows': values, 'pools': pools}
    before = evidence()
    moved = DashboardLocalStore.migrate_legacy(main)
    assert len(rows(moved.path, 'sessions')) == 3
    assert len(rows(moved.path, 'push_deliveries')) == 4
    assert before == evidence()
    reopened = Store(str(main))
    reopened._writer.shutdown(wait=True)
    assert before == evidence()
    counts = {table: len(values) for table, values in before['rows'].items()}
    print(json.dumps({'accounts': accounts, 'before_counts': counts, 'after_counts': counts,
                      'before_pools': before['pools'], 'after_pools': evidence()['pools'],
                      'schema_and_content_sha256': hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest()}))


@pytest.mark.parametrize('mutation', ['extra_column', 'unknown_default', 'null_key', 'blob'])
def test_unknown_or_unrepresentable_source_refuses_without_losing_rows(tmp_path, mutation):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    with sqlite3.connect(main) as db:
        if mutation == 'extra_column':
            db.execute('ALTER TABLE sessions ADD COLUMN unknown TEXT')
        elif mutation == 'unknown_default':
            db.execute('ALTER TABLE sessions RENAME TO prior')
            db.execute('CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL,username TEXT NOT NULL,guild_owner INTEGER NOT NULL,csrf TEXT NOT NULL,expires_at INTEGER NOT NULL,display_name TEXT,avatar_url TEXT,is_bot INTEGER NOT NULL DEFAULT 1)')
            db.execute('INSERT INTO sessions SELECT * FROM prior')
            db.execute('DROP TABLE prior')
        elif mutation == 'null_key':
            db.execute("UPDATE sessions SET token_hash=NULL WHERE token_hash='valid'")
        else:
            db.execute("UPDATE sessions SET username=? WHERE token_hash='valid'", (b'not canonical text',))
    with pytest.raises(LocalStoreUnavailable):
        DashboardLocalStore.migrate_legacy(main)
    with sqlite3.connect(main) as db:
        assert db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 3
    assert not completion_path(main).exists()


def test_unreadable_completed_local_refuses_migration(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    seed_legacy(main)
    DashboardLocalStore.migrate_legacy(main)
    path = local_path(main)
    path.chmod(0)
    try:
        with pytest.raises(LocalStoreUnavailable, match='Restore the verified SQLite backup'):
            DashboardLocalStore.migrate_legacy(main)
    finally:
        path.chmod(0o600)


def test_source_digest_covers_canonical_fields_in_stable_key_order(tmp_path):
    main = tmp_path / 'fixture.sqlite'
    values = seed_legacy(main, columns=6)
    source = {
        'sessions': [tuple(row[field] for field in SESSION_FIELDS)
                     for row in sorted(values, key=lambda row: row['token_hash'])],
        'push_deliveries': [('sub', f'event-{i}', i * 60, 900 + i) for i in range(4)],
    }
    expected = hashlib.sha256(json.dumps(source, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()
    store = DashboardLocalStore.migrate_legacy(main)
    assert store.source_digest == expected
    assert json.loads(completion_path(main).read_text()) == {'version': 1, 'source_digest': expected}


def test_both_completion_files_lost_restore_local_pair_before_old_mongo_startup(tmp_path):
    """A verified local backup restores revocations and send receipts together."""
    import asyncio
    from contextlib import closing
    from unittest.mock import AsyncMock

    from cwl_web import push
    from test_cwl_web_push import snapshot
    from test_dashboard_local_compat import subscribe
    from dashboard_local_fixture import transfer_local_fixture

    main = tmp_path / 'fixture.sqlite'
    initial = Store(str(main))
    captured = subscribe(initial, uid='100')
    initial._writer.shutdown(wait=True)
    local_path(main).unlink()
    completion_path(main).unlink()
    seed_legacy(main)
    planned = push.plan(snapshot(), captured, 10000)
    assert planned
    with closing(sqlite3.connect(main)) as db:
        db.execute('DELETE FROM push_deliveries')
        db.executemany('INSERT INTO push_deliveries VALUES (?,?,?,?)', [
            (captured['id'], item['event'], item['offset'], item['expires_at'])
            for item in planned
        ])
        db.commit()
        with closing(sqlite3.connect(tmp_path / 'old-mongo.sqlite')) as old:
            db.backup(old)
    migrated = Store(str(main))
    assert migrated.local.revoke_session('valid') == 1
    migrated._writer.shutdown(wait=True)
    backup_main = tmp_path / 'verified-local-backup.sqlite'
    transfer_local_fixture(main, backup_main)
    # Disaster loses BOTH completion signals. Restore the local SQLite snapshot
    # plus matching independent receipt before allowing startup over old Mongo.
    local_path(main).unlink()
    completion_path(main).unlink()
    with closing(sqlite3.connect(tmp_path / 'old-mongo.sqlite')) as old:
        with closing(sqlite3.connect(main)) as target:
            old.backup(target)
    transfer_local_fixture(backup_main, main)
    recovered = Store(str(main))
    try:
        assert recovered.session('valid', 100) is None
        assert recovered.session('robot', 100)['is_bot'] == 1
        assert_legacy_absent(main)
        assert len(rows(recovered.local.path, 'push_deliveries')) == len(planned)
        async def process():
            with patch.object(push, 'fresh', AsyncMock(return_value=snapshot())), \
                    patch.object(push.time, 'time', return_value=10000), \
                    patch.object(push, 'send', return_value='sent') as send:
                await push.process_user({'store': recovered}, '100')
                send.assert_not_called()
        asyncio.run(process())
        assert recovered.session('valid', 100) is None
        assert len(rows(recovered.local.path, 'push_deliveries')) == len(planned)
    finally:
        recovered._writer.shutdown(wait=True)


def recovery_with_legacy_image(tmp_path, *, mismatch=None):
    """Use real encode/decode and durability fencing with an in-memory Mongo fake."""
    from contextlib import closing
    from test_dashboard_fenced_recovery import RecoveryCollection
    from utils.cwl_dashboard_state import MongoDashboardState

    main = tmp_path / 'runtime.sqlite'
    store = Store(str(main))
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'Authoritative fixture')")
        db.execute("INSERT INTO push_subscriptions(id,user_id,subscription,enabled,tags,war,cwl,offsets,updated_at) VALUES('sub','123','{}',1,'[]',1,1,'[30]',100)")
    legacy = tmp_path / 'legacy-recovery.sqlite'
    with closing(sqlite3.connect(main)) as source:
        with closing(sqlite3.connect(legacy)) as target:
            source.backup(target)
    seed_legacy(legacy)
    with closing(sqlite3.connect(legacy)) as old:
        if mismatch == 'table':
            old.execute('CREATE TABLE unexpected_business(id INTEGER PRIMARY KEY)')
        elif mismatch == 'column':
            old.execute('ALTER TABLE signups ADD COLUMN unexpected TEXT')
        elif mismatch == 'trigger':
            old.execute('CREATE TRIGGER unexpected_business AFTER UPDATE ON seasons BEGIN SELECT 1; END')
        old.commit()
    collection = RecoveryCollection()
    owner = MongoDashboardState(collection)
    owner.seed(legacy)
    owner.acquire()
    with store.tx() as db:
        db.execute("UPDATE seasons SET label='Unconfirmed local fixture' WHERE id=1")
    store.local.create_session(session('valid'), now=0)
    assert store.local.revoke_session('valid') == 1
    assert store.local.claim_delivery('sub', 'already-sent-locally', 30, 10000)
    store.durability = owner
    owner.poisoned = True
    return store, owner, collection


def fixture_main_dump(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        return '\n'.join(db.iterdump())


def test_runtime_recovery_strips_only_private_decoded_legacy_tables_without_reimport(tmp_path):
    store, owner, collection = recovery_with_legacy_image(tmp_path)
    original_payload = {key: collection.doc[key] for key in ('payload', 'sha256', 'raw_bytes', 'tables')}
    local_before = {table: rows(store.local.path, table)
                    for table in ('sessions', 'push_deliveries', 'migration_complete')}
    try:
        assert store.recover_durability()
        assert not owner.poisoned
        assert store.one('SELECT label FROM seasons WHERE id=1')['label'] == 'Authoritative fixture'
        assert store.session('valid', 0) is None
        assert not store.local.claim_delivery('sub', 'already-sent-locally', 30, 10000)
        assert local_before == {table: rows(store.local.path, table) for table in local_before}
        assert_legacy_absent(store.path)
        # The Mongo payload remains the original authoritative receipt. Only its
        # private decoded copy was stripped; the lease/revision fence may advance.
        assert original_payload == {key: collection.doc[key] for key in original_payload}
        from utils.cwl_dashboard_state import decode
        original = decode(collection.doc)
        try:
            assert original.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 3
            assert original.execute('SELECT COUNT(*) FROM push_deliveries').fetchone()[0] == 4
        finally:
            original.close()
    finally:
        owner.close()
        store._writer.shutdown(wait=True)


@pytest.mark.parametrize('mismatch', ['table', 'column', 'trigger'])
def test_runtime_recovery_legacy_exclusion_preserves_unrelated_schema_fence(tmp_path, mismatch):
    from utils.cwl_dashboard_state import DashboardDurabilityAttention
    store, owner, collection = recovery_with_legacy_image(tmp_path, mismatch=mismatch)
    main_before = fixture_main_dump(store.path)
    local_before = {table: rows(store.local.path, table)
                    for table in ('sessions', 'push_deliveries', 'migration_complete')}
    original_payload = collection.doc['payload']
    try:
        with pytest.raises(DashboardDurabilityAttention):
            store.recover_durability()
        assert owner.poisoned
        assert fixture_main_dump(store.path) == main_before
        assert local_before == {table: rows(store.local.path, table) for table in local_before}
        assert collection.doc['payload'] == original_payload
    finally:
        owner.close()
        store._writer.shutdown(wait=True)


def test_runtime_recovery_with_invalid_local_marker_never_changes_original_main(tmp_path):
    from utils.cwl_dashboard_state import DashboardDurabilityError
    store, owner, collection = recovery_with_legacy_image(tmp_path)
    with sqlite3.connect(store.local.path) as db:
        db.execute('DELETE FROM migration_complete')
    main_before = fixture_main_dump(store.path)
    original_payload = collection.doc['payload']
    try:
        with pytest.raises(DashboardDurabilityError):
            store.recover_durability()
        assert owner.poisoned
        assert fixture_main_dump(store.path) == main_before
        assert collection.doc['payload'] == original_payload
        assert rows(store.local.path, 'migration_complete') == []
        assert len(rows(store.local.path, 'push_deliveries')) == 1
    finally:
        owner.close()
        store._writer.shutdown(wait=True)
