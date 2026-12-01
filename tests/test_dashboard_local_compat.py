"""Compatibility release exercises completed-local and legacy modes on fixtures."""

import asyncio
import sqlite3
import time
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
import pytest

from cwl_web.app import API, COOKIE, _hash, create_app
from cwl_web import push
from cwl_web.store import Store, LogoutPushCleanupError
from utils.dashboard_local_store import LocalStoreUnavailable, completion_path, local_path
from test_dashboard_local_store import completed, session
from test_cwl_web_push import snapshot


def local_store(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    completed(main)
    return Store(str(main))


def subscribe(store, sid="sub", uid="123"):
    with store.tx() as db:
        db.execute(
            "INSERT INTO push_subscriptions(id,user_id,subscription,enabled,tags,war,cwl,offsets,updated_at) "
            "VALUES(?,?,?,1,'[\"#P2Y\",\"#Q2Y\",\"#R2Y\"]',1,1,'[30]',100)",
            (sid, uid, '{"endpoint":"fixture"}'),
        )
    return store.one("SELECT * FROM push_subscriptions WHERE id=?", (sid,))


def business_rows(store):
    tables = store.rows("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('sessions','push_deliveries') ORDER BY name")
    return {
        row["name"]: [tuple(value) for value in store.rows('SELECT * FROM "' + row["name"] + '" ORDER BY rowid')]
        for row in tables
    }


def test_fresh_startup_completes_local_storage_without_legacy_tables(tmp_path):
    main = tmp_path / "legacy.sqlite"
    store = Store(str(main))
    assert store.local is not None
    assert not store.rows("PRAGMA table_info(sessions)")
    assert not store.rows("PRAGMA table_info(push_deliveries)")
    assert local_path(main).exists()
    assert completion_path(main).exists()
    asyncio.run(store.close_writer())


def test_local_startup_does_not_recreate_legacy_tables(tmp_path):
    store = local_store(tmp_path)
    assert store.local is not None
    assert not store.rows("PRAGMA table_info(sessions)")
    assert not store.rows("PRAGMA table_info(push_deliveries)")
    asyncio.run(store.close_writer())
    second = Store(store.path)
    assert not second.rows("PRAGMA table_info(sessions)")
    assert not second.rows("PRAGMA table_info(push_deliveries)")
    asyncio.run(second.close_writer())


def test_old_mongo_image_does_not_resurrect_or_import_legacy_rows(tmp_path):
    main = tmp_path / "dashboard.sqlite"
    legacy = Store(str(main))
    with legacy.tx() as db:
        db.execute("CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,user_id TEXT,username TEXT,guild_owner INTEGER,csrf TEXT,expires_at INTEGER)")
        db.execute("INSERT INTO sessions VALUES('old','123','Old',0,'csrf',9999999999)")
        db.execute("INSERT INTO seasons(label) VALUES('Fixture')")
    before = business_rows(legacy)
    asyncio.run(legacy.close_writer())
    local = legacy.local
    local.create_session(session("current"), now=100)
    current = Store(str(main))
    assert current.session("old", 100) is None
    assert current.session("current", 100) is not None
    assert business_rows(current) == before
    assert not current.rows("PRAGMA table_info(sessions)")
    asyncio.run(current.close_writer())
    local_path(main).unlink()
    with pytest.raises(LocalStoreUnavailable):
        Store(str(main))
    assert not local_path(main).exists()


def test_local_session_and_claim_writes_keep_mongo_revision_and_business_rows(tmp_path):
    async def check():
        store = local_store(tmp_path)
        captured = subscribe(store)
        before = business_rows(store)
        class Owner:
            checks = 0
            publishes = 0
            def check(self):
                self.checks += 1
            def publish(self, db):
                self.publishes += 1
        owner = Owner()
        store.durability = owner
        try:
            await store.create_session(session(), now=100)
            assert store.session("token", 100) is not None
            assert store.latest_session_name("123") == "Display name"
            item = {"event": "event", "offset": 60, "expires_at": 999999}
            assert await store.claim_push_delivery(captured, item)
            assert not await store.claim_push_delivery(captured, item)
            await store.push_worker_users(100)
            await store.logout_session("token", "123")
            assert store.session("token", 100) is None
            assert owner.checks > 0
            assert owner.publishes == 0
            assert business_rows(store) == before
        finally:
            store.durability = None
            await store.close_writer()
    asyncio.run(check())


def test_logout_cleanup_failure_preserves_revocation_and_claims(tmp_path):
    async def check():
        store = local_store(tmp_path)
        subscribe(store)
        await store.create_session(session(), now=100)
        store.local.claim_delivery("sub", "event", 60, 200)
        class FailedPublish:
            def check(self):
                pass
            def publish(self, db):
                raise RuntimeError("fixture publish failure")
        store.durability = FailedPublish()
        with pytest.raises(LogoutPushCleanupError):
            await store.logout_session("token", "123", "sub")
        store.durability = None
        assert store.session("token", 100) is None
        assert store.one("SELECT * FROM push_subscriptions WHERE id='sub'")
        assert not store.local.claim_delivery("sub", "event", 60, 200)
        await store.logout_session("token", "123", "sub")
        assert not store.one("SELECT * FROM push_subscriptions WHERE id='sub'")
        assert store.local.claim_delivery("sub", "event", 60, 200)
        await store.close_writer()
    asyncio.run(check())


def test_claim_fences_current_subscription_and_expired_result_preserves_newer_edit(tmp_path):
    async def check():
        store = local_store(tmp_path)
        captured = subscribe(store)
        with store.tx() as db:
            db.execute("UPDATE push_subscriptions SET updated_at=101 WHERE id='sub'")
        item = {"event": "event", "offset": 60, "expires_at": 200}
        assert await store.claim_push_delivery(captured, item) is None
        assert not await store.remove_push_subscription("sub", "123", expected=captured)
        assert store.one("SELECT * FROM push_subscriptions WHERE id='sub'")
        assert not await store.remove_push_subscription("sub", "different")
        assert await store.remove_push_subscription("sub", "123")
        await store.close_writer()
    asyncio.run(check())


def test_startup_orphan_cleanup_uses_current_durable_parents(tmp_path):
    store = local_store(tmp_path)
    subscribe(store)
    store.local.claim_delivery("sub", "live", 60, 200)
    store.local.claim_delivery("orphan", "old", 60, 200)
    asyncio.run(store.close_writer())
    reopened = Store(store.path)
    assert not reopened.local.claim_delivery("sub", "live", 60, 200)
    assert reopened.local.claim_delivery("orphan", "old", 60, 200)
    asyncio.run(reopened.close_writer())


def test_local_dev_login_and_partial_logout_error_on_real_http_fixture(tmp_path):
    async def check():
        main = tmp_path / "dashboard.sqlite"
        completed(main)
        app = create_app(db_path=str(main), dev_fixture=True, secure_cookies=False)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            response = await client.post(API + "/dev/login")
            assert response.status == 200
            cookie = response.cookies[COOKIE].value
            user = await client.get(API + "/auth/me", headers={"Cookie": f"{COOKIE}={cookie}"})
            assert user.status == 200
            csrf = (await user.json())["csrf_token"]
            captured = app["store"].session(_hash(cookie), int(time.time()))
            subscribe(app["store"], uid=captured["user_id"])
            original = app["store"].local.delete_subscription_claims
            def fail(sid):
                raise LocalStoreUnavailable("fixture claim cleanup failed")
            app["store"].local.delete_subscription_claims = fail
            response = await client.post(API + "/auth/logout", json={"push_id": "sub"},
                                         headers={"Cookie": f"{COOKIE}={cookie}", "X-CSRF-Token": csrf})
            assert response.status == 503
            outcome = await response.json()
            assert outcome["error"] == "Sign-out worked, but notifications could not be turned off."
            assert outcome["signed_out"] is True
            assert response.cookies[COOKIE]["max-age"] == "0"
            assert app["store"].session(_hash(cookie), int(time.time())) is None
            app["store"].local.delete_subscription_claims = original
            expired = await client.get(API + "/auth/me", headers={"Cookie": f"{COOKIE}={cookie}"})
            assert expired.status == 401
        finally:
            await client.close()
    asyncio.run(check())


def test_push_failed_or_unknown_send_keeps_claim_across_restart(tmp_path):
    async def check():
        store = local_store(tmp_path)
        subscribe(store, uid="100")
        app = {"store": store}
        with patch.object(push, "fresh", AsyncMock(return_value=snapshot())), patch.object(push.time, "time", return_value=10000), patch.object(push, "send", return_value="failed") as send:
            await push.process_user(app, "100")
            assert send.call_count == 2
            await push.process_user(app, "100")
            assert send.call_count == 2
        await store.close_writer()
        reopened = Store(store.path)
        with patch.object(push, "fresh", AsyncMock(return_value=snapshot())), patch.object(push.time, "time", return_value=10000), patch.object(push, "send", return_value="sent") as send:
            await push.process_user({"store": reopened}, "100")
            send.assert_not_called()
        await reopened.close_writer()
    asyncio.run(check())


def test_cancel_after_local_claim_preserves_receipt_and_blocks_resend(tmp_path):
    import threading
    async def check():
        store = local_store(tmp_path)
        subscribe(store, uid="100")
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        def uncertain_send(*args):
            started.set()
            release.wait(5)
            finished.set()
            return "sent"
        with patch.object(push, "fresh", AsyncMock(return_value=snapshot())), patch.object(push.time, "time", return_value=10000), patch.object(push, "send", side_effect=uncertain_send):
            task = asyncio.create_task(push.process_user({"store": store}, "100"))
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            release.set()
            assert await asyncio.to_thread(finished.wait, 2)
        with patch.object(push, "fresh", AsyncMock(return_value=snapshot())), patch.object(push.time, "time", return_value=10000), patch.object(push, "send", return_value="sent") as send:
            # One clan was claimed before cancellation. The other remains eligible.
            await push.process_user({"store": store}, "100")
            assert send.call_count == 1
        await store.close_writer()
    asyncio.run(check())


def test_cancelled_logout_drains_revocation_and_requested_cleanup(tmp_path):
    import threading
    async def check():
        store = local_store(tmp_path)
        subscribe(store)
        await store.create_session(session(), now=100)
        store.local.claim_delivery("sub", "event", 60, 200)
        started = threading.Event()
        release = threading.Event()
        revoke = store.local.revoke_session
        def paused_revoke(token_hash):
            result = revoke(token_hash)
            started.set()
            release.wait(5)
            return result
        store.local.revoke_session = paused_revoke
        task = asyncio.create_task(store.logout_session("token", "123", "sub"))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert store.session("token", 100) is None
        assert store.one("SELECT * FROM push_subscriptions WHERE id='sub'") is None
        assert store.local.claim_delivery("sub", "event", 60, 200)
        await store.close_writer()
    asyncio.run(check())


def test_subscription_recreation_clears_only_confirmed_orphan_claims(tmp_path):
    from test_cwl_web_push import Providers, subscription
    async def check():
        main = tmp_path / "dashboard.sqlite"
        local = completed(main)
        sid = __import__("hashlib").sha256(subscription()["endpoint"].encode()).hexdigest()
        local.claim_delivery(sid, "event", 60, 200)
        app = create_app(db_path=str(main), providers=Providers(), dev_fixture=True,
                         dev_identity={"id": "100", "username": "Fixture"}, secure_cookies=False)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            response = await client.post(API + "/dev/login")
            cookie = response.cookies[COOKIE].value
            session_row = app["store"].session(_hash(cookie), int(time.time()))
            headers = {"Cookie": f"{COOKIE}={cookie}", "X-CSRF-Token": session_row["csrf"]}
            body = {"subscription": subscription(), "enabled": True, "tags": ["#P2Y"],
                    "war": True, "cwl": True, "offsets": [30]}
            with patch.object(push, "available", return_value=True):
                response = await client.put(push.API + "/subscriptions", json=body, headers=headers)
                assert response.status == 200, await response.text()
                assert local.claim_delivery(sid, "event", 60, 200)
                response = await client.put(push.API + "/subscriptions", json=body, headers=headers)
                assert response.status == 200
                assert not local.claim_delivery(sid, "event", 60, 200)
                response = await client.delete(push.API + "/subscriptions/" + sid, headers=headers)
                assert response.status == 200
                assert local.claim_delivery(sid, "event", 60, 200)
        finally:
            await client.close()
    asyncio.run(check())


@pytest.mark.parametrize("account_count", [26, 65, 125])
def test_local_compatibility_preserves_every_business_table_on_fixture_sizes(tmp_path, account_count):
    import hashlib
    import json
    async def check():
        store = local_store(tmp_path)
        with store.tx() as db:
            db.execute("INSERT INTO seasons(id,label) VALUES(1,'Fixture season')")
            db.execute("INSERT INTO clans(tag,name) VALUES('#CLAN','Fixture clan')")
            db.execute("INSERT INTO lineup VALUES(1,'#CLAN')")
            db.execute("INSERT INTO lineup_rules(season_id,tag,pool,capacity) VALUES(1,'#CLAN','main',30)")
            for index in range(account_count):
                tag = f"#FIX{index:05}"
                db.execute(
                    "INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                    "VALUES(1,?,?,?,0,?,18)",
                    (tag, str(100 + index), 'lazy' if index % 3 == 0 else 'main', f"Fixture {index}"),
                )
                db.execute(
                    "INSERT INTO roster_entries(season_id,tag,manual_weight,assigned_clan_tag,kept) VALUES(1,?,176000,?,?)",
                    (tag, '#CLAN' if index % 4 else None, int(index % 5 == 0)),
                )
            db.execute(
                "INSERT INTO roster_publications(season_id,version,revision,published_by,published_at,"
                "joining_instructions,assigned_count,unassigned_count,clans_json) "
                "VALUES(1,1,0,'fixture','2026-11-30T00:00:00Z','Fixture',0,0,'[]')"
            )
        subscribe(store)
        def evidence():
            with store.read() as db:
                schema = [tuple(row) for row in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
                rows = business_rows(store)
                pools = [dict(row) for row in db.execute(
                    "SELECT s.pool,COUNT(*) signups,SUM(r.assigned_clan_tag IS NOT NULL) assigned,SUM(r.kept) locks "
                    "FROM signups s JOIN roster_entries r USING(season_id,tag) GROUP BY s.pool ORDER BY s.pool"
                )]
            return {"schema_sha256": hashlib.sha256(json.dumps(schema).encode()).hexdigest(),
                    "tables": {name: {"count": len(values), "sha256": hashlib.sha256(json.dumps(values).encode()).hexdigest()}
                               for name, values in rows.items()}, "pools": pools}
        before = evidence()
        for token, expires, is_bot in [('valid', 200, 0), ('expired', 99, 0), ('robot', 200, 1)]:
            value = session(token, expires=expires)
            value['is_bot'] = is_bot
            await store.create_session(value, now=0, prune=False)
        for index in range(4):
            assert store.local.claim_delivery('sub', f'event-{index}', 60, 200)
        assert store.session('valid', 100)
        assert store.session('expired', 100) is None
        assert store.session('robot', 100)['is_bot'] == 1
        await store.logout_session('valid', '123')
        assert store.session('valid', 100) is None
        after = evidence()
        assert before == after
        print(json.dumps({"fixture_accounts": account_count, "before": before, "after": after}, sort_keys=True))
        await store.close_writer()
    asyncio.run(check())


async def push_http_fixture(tmp_path):
    from test_cwl_web_push import Providers, subscription
    main = tmp_path / "dashboard.sqlite"
    completed(main)
    app = create_app(db_path=str(main), providers=Providers(), dev_fixture=True,
                     dev_identity={"id": "100", "username": "Fixture"}, secure_cookies=False)
    client = TestClient(TestServer(app))
    await client.start_server()
    response = await client.post(API + "/dev/login")
    cookie = response.cookies[COOKIE].value
    row = app['store'].session(_hash(cookie), int(time.time()))
    headers = {"Cookie": f"{COOKIE}={cookie}", "X-CSRF-Token": row['csrf']}
    body = {"subscription": subscription(), "enabled": True, "tags": ["#P2Y", "#Q2Y", "#R2Y"],
            "war": True, "cwl": True, "offsets": [30]}
    return app, client, headers, body


def test_same_second_recreation_rejects_stale_claim_generation(tmp_path):
    async def check():
        app, client, headers, body = await push_http_fixture(tmp_path)
        store = app['store']
        try:
            with patch.object(push, 'available', return_value=True), patch.object(push.time, 'time', return_value=10000):
                response = await client.put(push.API + '/subscriptions', json=body, headers=headers)
                assert response.status == 200
                sid = (await response.json())['id']
                old_row = store.one('SELECT * FROM push_subscriptions WHERE id=?', (sid,))
                captured = asyncio.Event()
                release = asyncio.Event()
                claim = store.claim_push_delivery
                async def paused_claim(row, item, *, generation=None):
                    captured.set()
                    await release.wait()
                    return await claim(row, item, generation=generation)
                store.claim_push_delivery = paused_claim
                with patch.object(push, 'fresh', AsyncMock(return_value=snapshot())), patch.object(push, 'send', return_value='sent') as send:
                    task = asyncio.create_task(push.process_user(app, '100'))
                    await asyncio.wait_for(captured.wait(), 2)
                    response = await client.delete(push.API + '/subscriptions/' + sid, headers=headers)
                    assert response.status == 200
                    response = await client.put(push.API + '/subscriptions', json=body, headers=headers)
                    assert response.status == 200
                    assert store.one('SELECT * FROM push_subscriptions WHERE id=?', (sid,)) == old_row
                    release.set()
                    await task
                    send.assert_not_called()
        finally:
            await client.close()
    asyncio.run(check())


def test_same_second_recreation_preserves_new_claim_after_old_expired_send(tmp_path):
    import threading
    async def check():
        app, client, headers, body = await push_http_fixture(tmp_path)
        store = app['store']
        release = threading.Event()
        started = threading.Event()
        def expired_send(*args):
            started.set()
            release.wait(5)
            return 'expired'
        try:
            with patch.object(push, 'available', return_value=True), patch.object(push.time, 'time', return_value=10000):
                response = await client.put(push.API + '/subscriptions', json=body, headers=headers)
                assert response.status == 200
                sid = (await response.json())['id']
                old_row = store.one('SELECT * FROM push_subscriptions WHERE id=?', (sid,))
                item = push.plan(snapshot(), old_row, 10000)[0]
                with patch.object(push, 'fresh', AsyncMock(return_value=snapshot())), patch.object(push, 'send', side_effect=expired_send):
                    task = asyncio.create_task(push.process_user(app, '100'))
                    assert await asyncio.to_thread(started.wait, 2)
                    response = await client.delete(push.API + '/subscriptions/' + sid, headers=headers)
                    assert response.status == 200
                    response = await client.put(push.API + '/subscriptions', json=body, headers=headers)
                    assert response.status == 200
                    assert store.one('SELECT * FROM push_subscriptions WHERE id=?', (sid,)) == old_row
                    assert store.local.claim_delivery(sid, item['event'], item['offset'], item['expires_at'])
                    release.set()
                    await task
                assert store.one('SELECT * FROM push_subscriptions WHERE id=?', (sid,)) == old_row
                assert not store.local.claim_delivery(sid, item['event'], item['offset'], item['expires_at'])
        finally:
            release.set()
            await client.close()
    asyncio.run(check())


@pytest.mark.parametrize("migrated", [False, True])
def test_logout_cannot_invalidate_another_users_subscription_generation(tmp_path, migrated):
    async def check():
        store = local_store(tmp_path) if migrated else Store(str(tmp_path / "legacy.sqlite"))
        subscribe(store, uid="123")
        generation = await store.run_writer(lambda: store.subscription_generation("sub"))
        value = session() | {"user_id": "100"}
        await store.create_session(value, now=100)
        await store.logout_session("token", "100", "sub")
        assert store.session("token", 100) is None
        assert store.one("SELECT user_id FROM push_subscriptions WHERE id='sub'")["user_id"] == "123"
        assert store.subscription_generation_matches("sub", generation)
        await store.close_writer()
    asyncio.run(check())
