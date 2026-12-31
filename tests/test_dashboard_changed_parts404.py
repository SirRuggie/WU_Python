"""Isolated compatibility and read-during-save regressions for the reader release."""
import asyncio
from copy import deepcopy
from datetime import timedelta
import gzip
import hashlib
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import zlib

from aiohttp.test_utils import TestClient, TestServer
from bson import BSON
import pytest

from cwl_web.app import API, _hash, create_app
from cwl_web.store import Store
from tools.backup.dashboard_image import verify_dashboard_dump, verify_export
from utils import cwl_dashboard_state as state
from test_cwl_dashboard_state import Collection, saved_weights_snapshot


def split_image(document):
    raw = zlib.decompress(document['payload'])
    chunks = [raw[offset:offset + 16384] for offset in range(0, len(raw), 16384)]
    parts = {}
    for raw_part in chunks:
        digest = hashlib.sha256(raw_part).hexdigest()
        parts[digest] = {'_id': digest, 'payload': zlib.compress(raw_part),
                         'raw_bytes': len(raw_part), 'last_used_at': state.utcnow()}
    head = {key: deepcopy(value) for key, value in document.items() if key != 'payload'}
    head.update(format=2, parts=list(parts))
    return head, parts


def async_parts_collection(documents):
    def find(query):
        rows = [deepcopy(documents[digest]) for digest in query['_id']['$in'] if digest in documents]
        return SimpleNamespace(to_list=AsyncMock(return_value=rows), close=AsyncMock())
    return SimpleNamespace(
        find_one=AsyncMock(side_effect=lambda query: deepcopy(documents.get(query['_id']))),
        find=Mock(side_effect=find),
    )


def image_with_schema():
    with sqlite3.connect(':memory:') as db:
        db.executescript('''
            CREATE TABLE seasons(id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT);
            CREATE TABLE signups(tag TEXT PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE roster_entries(tag TEXT PRIMARY KEY, note BLOB);
            CREATE INDEX roster_note ON roster_entries(note);
            CREATE TABLE audit(value TEXT);
            CREATE TRIGGER save_audit AFTER INSERT ON roster_entries
              BEGIN INSERT INTO audit VALUES(new.tag); END;
            INSERT INTO seasons(label) VALUES('Fixture');
            INSERT INTO signups VALUES('#P2Y');
            INSERT INTO roster_entries VALUES('#P2Y',X'00FF');
        ''')
        return state.encode(db)


def test_formats_preserve_every_row_schema_trigger_index_and_sequence():
    one = image_with_schema()
    two, parts = split_image(one)
    first, second = state.decode(one), state.decode(two, parts)
    try:
        assert list(first.iterdump()) == list(second.iterdump())
        assert first.execute('SELECT * FROM sqlite_master').fetchall() == second.execute('SELECT * FROM sqlite_master').fetchall()
        assert first.execute('SELECT * FROM sqlite_sequence').fetchall() == second.execute('SELECT * FROM sqlite_sequence').fetchall()
        second.execute("INSERT INTO roster_entries VALUES('#Q2Y',NULL)")
        assert second.execute('SELECT value FROM audit ORDER BY value').fetchall() == [('#P2Y',), ('#Q2Y',)]
    finally:
        first.close()
        second.close()


@pytest.mark.parametrize('failure', ['missing', 'changed', 'order', 'extra', 'duplicate', 'bad-size', 'compressed-limit', 'raw-limit', 'empty'])
def test_malformed_parts_fail_closed(failure):
    one = image_with_schema()
    raw = zlib.decompress(one['payload'])
    a, b = raw[:len(raw) // 2], raw[len(raw) // 2:]
    parts = {hashlib.sha256(value).hexdigest(): {'_id': hashlib.sha256(value).hexdigest(),
             'payload': zlib.compress(value), 'raw_bytes': len(value)} for value in (a, b)}
    head = {**one, 'format': 2, 'parts': list(parts)}
    head.pop('payload')
    first = head['parts'][0]
    if failure == 'missing':
        parts.pop(first)
    elif failure == 'changed':
        parts[first]['payload'] = zlib.compress(b'changed')
    elif failure == 'order':
        head['parts'].reverse()
    elif failure == 'extra':
        parts['f' * 64] = {'_id': 'f' * 64}
    elif failure == 'empty':
        digest = hashlib.sha256(b'').hexdigest()
        head['parts'].append(digest)
        parts[digest] = {'_id': digest, 'payload': zlib.compress(b''), 'raw_bytes': 0}
    elif failure == 'duplicate':
        head['parts'].append(first)
    elif failure == 'bad-size':
        parts[first]['raw_bytes'] = True
    elif failure == 'compressed-limit':
        parts[first]['payload'] = b'x' * (state.MAX_COMPRESSED + 1)
    else:
        value = b'x' * (state.MAX_PART_RAW + 1)
        digest = hashlib.sha256(value).hexdigest()
        parts[digest] = {'_id': digest, 'payload': zlib.compress(value), 'raw_bytes': len(value)}
        parts.pop(first)
        head['parts'][0] = digest
    with pytest.raises(state.DashboardDurabilityError):
        state.decode(head, parts)


class SyncCursor:
    def __init__(self, rows, close):
        self.rows = rows
        self.close = close

    def __iter__(self):
        return iter(self.rows)


class PartsCollection(Collection):
    def __init__(self, head, parts):
        super().__init__()
        self.doc = deepcopy(head)
        self.parts = deepcopy(parts)
        self.reads = []
        self.missing_once = None
        self.batches = []
        self.closed_cursors = 0

    def find(self, query, projection=None):
        hashes = query['_id']['$in']
        self.batches.append(list(hashes))
        rows = [deepcopy(self.parts[digest]) for digest in hashes if digest in self.parts]
        if self.missing_once in hashes:
            rows = [part for part in rows if part['_id'] != self.missing_once]
            self.missing_once = None
        def close():
            self.closed_cursors += 1
        if projection:
            rows = [{'_id': part['_id']} for part in rows]
        return SyncCursor(rows, close)

    def find_one(self, query):
        key = query['_id']
        self.reads.append(key)
        if key == self.doc['_id']:
            return deepcopy(self.doc)
        if self.missing_once == key:
            self.missing_once = None
            return None
        return deepcopy(self.parts.get(key))


def leased_image():
    head, parts = split_image(saved_weights_snapshot())
    head.update(_id='warriors-united-dashboard', write_token='initial')
    return head, parts


def test_missing_part_rereads_head_once_and_can_recover():
    head, parts = leased_image()
    collection = PartsCollection(head, parts)
    collection.missing_once = head['parts'][0]
    read, db = state.read_image(collection)
    db.close()
    assert read == head
    assert collection.reads.count(head['_id']) == 2
    assert collection.batches == [head['parts'], head['parts']]
    assert collection.closed_cursors == 2
    collection.parts.clear()
    collection.reads.clear()
    with pytest.raises(state.DashboardPartMissing):
        state.read_image(collection)
    assert collection.reads.count(head['_id']) == 2


def test_restore_recovery_and_writer_publish_format_two(tmp_path):
    head, parts = leased_image()
    head.update(owner=None, lease_until=state.utcnow() - timedelta(seconds=1))
    collection = PartsCollection(head, parts)
    owner = state.MongoDashboardState(collection)
    path = tmp_path / 'restored.sqlite'
    owner.restore(path)
    with sqlite3.connect(path) as db:
        assert state.encode(db)['sha256'] == state.canonical_image_sha256(head, collection)
        assert state.encode(db)['format'] == 1
        owner.publish(db)
    assert collection.doc['format'] == 2
    assert 'payload' not in collection.doc
    assert {digest: collection.parts[digest] for digest in parts} == parts
    decoded = owner.decode_image(collection.doc)
    try:
        with sqlite3.connect(path) as local:
            assert list(decoded.iterdump()) == list(local.iterdump())
    finally:
        decoded.close()
    owner.poisoned = True
    recovery = owner.recovery_image()
    db = owner.decode_image(recovery)
    db.close()
    owner.confirm_recovery(recovery)
    owner.finish_recovery(recovery)
    assert not owner.poisoned


@pytest.mark.parametrize('reader', ['weights', 'hosting'])
def test_bot_readers_accept_format_two_and_never_change_head(reader):
    head, parts = leased_image()
    documents = {head['_id']: head, **parts}
    collection = async_parts_collection(documents)
    read = collection.find_one
    mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=lambda **_: collection))
    if reader == 'weights':
        from utils.constants import WARRIORS_UNITED_GUILD_ID
        result = asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
        assert result['#SAVED']['saved_weight'] == 145000
    else:
        result = asyncio.run(state._read_hosting_snapshot(mongo, lambda db: db.execute('SELECT COUNT(*) FROM player_weights').fetchone()[0]))
        assert result == 3
    assert documents == {head['_id']: head, **parts}
    assert all(call.args[0].keys() == {'_id'} for call in read.await_args_list)


def write_dump(tmp_path, head, parts):
    folder = tmp_path / 'dump' / 'settings'
    folder.mkdir(parents=True)
    with gzip.open(folder / 'cwl_dashboard_state.bson.gz', 'wb') as file:
        for document in [head, *parts.values()]:
            file.write(BSON.encode(document))
    return folder.parent


def test_exported_backup_decodes_both_formats_and_detects_missing_part(tmp_path):
    head, parts = leased_image()
    dump = write_dump(tmp_path, head, parts)
    assert verify_dashboard_dump(dump) == 1
    path = next(dump.glob('*/*.bson.gz'))
    with gzip.open(path, 'wb') as file:
        file.write(BSON.encode(head))
    with pytest.raises(state.DashboardPartMissing):
        verify_dashboard_dump(dump)
    one = {**saved_weights_snapshot(), '_id': head['_id']}
    with gzip.open(path, 'wb') as file:
        file.write(BSON.encode(one))
    assert verify_dashboard_dump(dump) == 1


def test_query_only_rejects_hidden_writes_off_event_loop(tmp_path):
    async def check():
        store = Store(tmp_path / 'working.sqlite')
        main_thread = threading.get_ident()
        try:
            thread = await store.run_read(lambda db: threading.get_ident())
            assert thread != main_thread
            with pytest.raises(sqlite3.OperationalError, match='readonly'):
                await store.run_read(lambda db: db.execute("INSERT INTO grants(user_id,granted_by) VALUES('hidden','fixture')"))
            assert store.rows('SELECT * FROM grants') == []
        finally:
            await store.close_writer()
    asyncio.run(check())


@pytest.mark.parametrize('endpoint', ['roster?background=1', 'signups?all=1', 'seasons'])
def test_roster_get_during_slow_publish_returns_confirmed_revision(tmp_path, record_property, endpoint):
    async def check():
        app = create_app(db_path=str(tmp_path / 'working.sqlite'), dev_fixture=True, secure_cookies=False)
        store = app['store']
        with store.local.tx() as db:
            db.execute('INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) VALUES(?,?,?,?,?,?)',
                       (_hash('fixture-cookie'), '505227988229554179', 'Owner', 0, 'csrf', int(time.time()) + 60))
        with store.tx() as db:
            for index in range(125):
                value = '#P' + str(index)
                db.execute('INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES(1,?,?,?,0,?,17)',
                           (value, str(index), 'main' if index < 100 else 'lazy', 'Fixture ' + str(index)))
                db.execute('INSERT INTO roster_entries(season_id,tag) VALUES(1,?)', (value,))
        with store.tx() as db:
            db.execute('CREATE TABLE fixture_padding(value TEXT)')
            db.execute('INSERT INTO fixture_padding VALUES(?)', ('x' * 4_550_000,))
        entered, release = threading.Event(), threading.Event()
        class Owner:
            poisoned = False
            def check(self):
                pass
            def publish(self, db):
                entered.set()
                assert release.wait(5)
        client = TestClient(TestServer(app))
        await client.start_server()
        store.durability = Owner()
        pending = None
        try:
            before = store.one('SELECT revision FROM roster_meta WHERE season_id=1')
            old_revision = before['revision'] if before else 0
            def change(db):
                db.execute("UPDATE signups SET player_name='Unconfirmed' WHERE tag='#P0'")
                db.execute('INSERT INTO roster_meta VALUES(1,99) ON CONFLICT(season_id) DO UPDATE SET revision=99')
            pending = asyncio.create_task(store.run_tx(change))
            assert await asyncio.to_thread(entered.wait, 1)
            started = time.monotonic()
            path = API + ('/seasons' if endpoint == 'seasons' else '/seasons/1/' + endpoint)
            response = await client.get(path, headers={'Cookie': 'cwl_session=fixture-cookie'})
            elapsed = time.monotonic() - started
            body = await response.json()
            assert response.status == 200, body
            record_property('roster_get_seconds', elapsed)
            record_property('fixture_counts', 'main=100/lazy=25/assigned=0/locks=0')
            with store.read() as db:
                record_property('fixture_raw_bytes', state.encode(db)['raw_bytes'])
            assert elapsed < .3, elapsed
            if endpoint == 'seasons':
                assert len(body['seasons']) == 1
            else:
                assert body['revision'] == old_revision
                accounts = body['accounts'] if endpoint.startswith('roster') else body['signups']
                assert len(accounts) == 125
                assert next(row for row in accounts if row['tag'] == '#P0')['player_name'] == 'Fixture 0'
            assert not pending.done()
        finally:
            release.set()
            if pending:
                await pending
            store.durability = None
            await client.close()
    asyncio.run(check())


@pytest.mark.parametrize('always_missing', [False, True])
def test_incomplete_export_retries_once(always_missing, tmp_path):
    head, parts = leased_image()
    dump = write_dump(tmp_path, head, {})
    path = next(dump.glob('*/*.bson.gz'))
    calls = []
    def export():
        calls.append(len(calls))
        if len(calls) == 2 and not always_missing:
            with gzip.open(path, 'wb') as file:
                for document in [head, *parts.values()]:
                    file.write(BSON.encode(document))
        return dump
    if always_missing:
        with pytest.raises(state.DashboardPartMissing):
            verify_export(export)
    else:
        assert verify_export(export) == 1
    assert len(calls) == 2


def test_corrupt_export_fails_without_retry(tmp_path):
    head, parts = leased_image()
    head['sha256'] = 'f' * 64
    dump = write_dump(tmp_path, head, parts)
    calls = []
    def export():
        calls.append(True)
        return dump
    with pytest.raises(state.DashboardDurabilityError):
        verify_export(export)
    assert len(calls) == 1


def test_all_public_bot_readers_accept_both_formats(tmp_path):
    store = Store(tmp_path / 'fixture.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'December 2026')")
        db.execute('UPDATE member_season SET season_id=1 WHERE id=1')
        db.execute("INSERT INTO clans(tag,name,pool) VALUES('#P2Y','Fixture Lazy','lazy')")
        db.execute("INSERT INTO lineup VALUES(1,'#P2Y')")
        db.execute("INSERT INTO lineup_rules(season_id,tag,pool,capacity) VALUES(1,'#P2Y','lazy',15)")
    with store.read() as db:
        one = {**state.encode(db), '_id': 'warriors-united-dashboard', 'revision': 4,
               'owner': 'fixture', 'lease_until': state.utcnow() + timedelta(seconds=60)}
    for version in (1, 2):
        head, parts = (one, {}) if version == 1 else split_image(one)
        documents = {head['_id']: head, **parts}
        original = deepcopy(documents)
        collection = async_parts_collection(documents)
        mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=lambda **_: collection))
        member = asyncio.run(state.read_member_signup_state(mongo))
        assert member['cycle'] == '2026-12' and member['snapshot_revision'] == 4
        lazy = asyncio.run(state.read_lazy_hosting_clans(mongo))
        assert lazy['clans'] == [{'tag': '#P2Y', 'name': 'Fixture Lazy'}]
        assert asyncio.run(state.read_cwl_hosting_pools(mongo, '2026-12')) == {'#P2Y': 'lazy'}
        assert asyncio.run(state.read_cwl_hosting_pools(mongo, '2027-01')) == {}
        assert documents == original
    asyncio.run(store.close_writer())


def test_canonical_tool_digest_does_not_require_same_fragment_sql_order():
    one = image_with_schema()
    raw = b'-- format two fixture\n' + zlib.decompress(one['payload'])
    digest = hashlib.sha256(raw).hexdigest()
    head = {**one, 'format': 2, 'parts': [digest], 'raw_bytes': len(raw), 'sha256': digest,
            '_id': 'warriors-united-dashboard'}
    head.pop('payload')
    parts = {digest: {'_id': digest, 'payload': zlib.compress(raw), 'raw_bytes': len(raw)}}
    assert digest != one['sha256']
    assert state.canonical_image_sha256(head, PartsCollection(head, parts)) == one['sha256']


@pytest.mark.parametrize('failure', ['absent-database', 'absent-collection', 'parts-only', 'unrelated-head'])
def test_backup_requires_configured_dashboard_head(tmp_path, failure):
    from utils.mongo_routes import Namespace
    namespace = Namespace('routed-settings', 'dashboard-images')
    dump = tmp_path / 'dump'
    folder = dump / namespace.database
    if failure != 'absent-database':
        folder.mkdir(parents=True)
    if failure == 'parts-only':
        _, parts = leased_image()
        with gzip.open(folder / (namespace.collection + '.bson.gz'), 'wb') as file:
            for part in parts.values():
                file.write(BSON.encode(part))
    elif failure == 'unrelated-head':
        head, parts = leased_image()
        with gzip.open(folder / 'unrelated.bson.gz', 'wb') as file:
            for document in [head, *parts.values()]:
                file.write(BSON.encode(document))
    with pytest.raises(state.DashboardDurabilityError, match='missing'):
        verify_dashboard_dump(dump, namespace=namespace, databases=[namespace.database])


def test_backup_routes_head_and_allows_explicit_other_database_scope(tmp_path):
    from utils.mongo_routes import Namespace
    head, parts = leased_image()
    dump = write_dump(tmp_path, head, parts)
    (dump / 'settings').rename(dump / 'routed-settings')
    (dump / 'routed-settings/cwl_dashboard_state.bson.gz').rename(dump / 'routed-settings/dashboard-images.bson.gz')
    namespace = Namespace('routed-settings', 'dashboard-images')
    assert verify_dashboard_dump(dump, namespace=namespace, databases=['routed-settings']) == 1
    assert verify_dashboard_dump(dump, namespace=namespace, databases=['other-database']) == 0
    assert verify_export(lambda: dump, namespace=namespace, databases=['routed-settings']) == 1
    with pytest.raises(state.DashboardDurabilityError):
        verify_export(lambda: dump, databases=['settings', 'routed-settings'])


def test_130_part_bot_image_fits_existing_timeout_with_batch_fetch():
    from utils.constants import WARRIORS_UNITED_GUILD_ID
    one = saved_weights_snapshot()
    chunks = [f'-- immutable fragment {index}\n'.encode() for index in range(129)]
    chunks.append(zlib.decompress(one['payload']))
    raw = b''.join(chunks)
    parts = {hashlib.sha256(value).hexdigest(): {'_id': hashlib.sha256(value).hexdigest(),
             'payload': zlib.compress(value), 'raw_bytes': len(value)} for value in chunks}
    head = {key: value for key, value in one.items() if key != 'payload'}
    head.update(_id='warriors-united-dashboard', format=2, parts=list(parts),
                raw_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    assert len(parts) == 130
    async def find_one(query):
        await asyncio.sleep(.16)
        return deepcopy(head if query['_id'] == head['_id'] else parts.get(query['_id']))
    async def rows(*, length):
        await asyncio.sleep(.16)
        assert length == 131
        return list(reversed(deepcopy(list(parts.values()))))
    cursor = SimpleNamespace(to_list=AsyncMock(side_effect=rows), close=AsyncMock())
    collection = SimpleNamespace(find_one=AsyncMock(side_effect=find_one), find=Mock(return_value=cursor))
    mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=lambda **_: collection))
    async def check():
        started = time.monotonic()
        saved = await asyncio.wait_for(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID), 20)
        assert saved['#SAVED']['saved_weight'] == 145000
        assert time.monotonic() - started < 2
    asyncio.run(check())
    collection.find.assert_called_once_with({'_id': {'$in': head['parts']}})
    assert collection.find_one.await_count == 1
    cursor.close.assert_awaited_once()


@pytest.mark.parametrize('failure', ['missing-once', 'missing-twice', 'duplicate', 'extra'])
def test_async_part_batch_checks_manifest_and_rereads_missing_head(failure):
    from utils.constants import WARRIORS_UNITED_GUILD_ID
    head, parts = leased_image()
    collection = async_parts_collection({head['_id']: head, **parts})
    rows = deepcopy(list(parts.values()))
    if failure == 'duplicate':
        rows.append(deepcopy(rows[0]))
    elif failure == 'extra':
        rows.append({'_id': 'f' * 64, 'payload': b'wrong', 'raw_bytes': 1})
    attempts = []
    def find(query):
        attempts.append(query)
        result = ([] if failure.startswith('missing') and (len(attempts) == 1 or failure == 'missing-twice') else rows)
        return SimpleNamespace(to_list=AsyncMock(return_value=deepcopy(result)), close=AsyncMock())
    collection.find.side_effect = find
    mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=lambda **_: collection))
    if failure == 'missing-once':
        result = asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
        assert result['#SAVED']['saved_weight'] == 145000
    else:
        with pytest.raises(state.DashboardDurabilityError):
            asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    assert len(attempts) == (2 if failure.startswith('missing') else 1)
    assert collection.find_one.await_count == (2 if failure.startswith('missing') else 1)


def test_normal_format_two_image_can_convert_to_legacy_codec():
    """Synthetic codec compatibility only; actual PR1 startup is rehearsed separately."""
    head, parts = split_image(image_with_schema())
    recovered = state.decode(head, parts)
    try:
        legacy = state.encode(recovered)
        assert legacy['format'] == 1
        old_decoded = state.decode(legacy)
        try:
            assert list(old_decoded.iterdump()) == list(recovered.iterdump())
            assert state.table_counts(old_decoded) == head['tables']
        finally:
            old_decoded.close()
    finally:
        recovered.close()


def test_sync_130_part_image_uses_one_batch_and_closes_cursor():
    one = saved_weights_snapshot()
    chunks = [f'-- synchronous immutable fragment {index}\n'.encode() for index in range(129)]
    chunks.append(zlib.decompress(one['payload']))
    raw = b''.join(chunks)
    parts = {hashlib.sha256(value).hexdigest(): {'_id': hashlib.sha256(value).hexdigest(),
             'payload': zlib.compress(value), 'raw_bytes': len(value)} for value in chunks}
    head = {key: value for key, value in one.items() if key != 'payload'}
    head.update(_id='warriors-united-dashboard', format=2, parts=list(parts),
                raw_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    assert len(parts) == 130
    collection = PartsCollection(head, parts)
    document, db = state.read_image(collection)
    try:
        assert document == head
        assert db.execute("SELECT weight FROM player_weights WHERE tag='#SAVED'").fetchone() == (140000,)
    finally:
        db.close()
    assert collection.reads == [head['_id']]
    assert collection.batches == [head['parts']]
    assert collection.closed_cursors == 1


@pytest.mark.parametrize('failure', ['duplicate', 'extra', 'malformed', 'iteration'])
def test_sync_part_batch_rejects_invalid_rows_and_closes_cursor(failure):
    head, parts = leased_image()
    rows = list(deepcopy(parts).values())
    closed = []
    if failure == 'duplicate':
        rows.append(deepcopy(rows[0]))
    elif failure == 'extra':
        rows.append({'_id': 'f' * 64})
    elif failure == 'malformed':
        rows.append(None)

    class FailingCursor(SyncCursor):
        def __iter__(self):
            yield from self.rows
            raise TimeoutError('isolated interrupted part cursor')

    cursor_type = FailingCursor if failure == 'iteration' else SyncCursor
    cursor = cursor_type(rows, lambda: closed.append(True))
    collection = SimpleNamespace(find=Mock(return_value=cursor), find_one=Mock(return_value=head))
    expected = TimeoutError if failure == 'iteration' else state.DashboardDurabilityError
    with pytest.raises(expected):
        state.read_image(collection)
    collection.find.assert_called_once_with({'_id': {'$in': head['parts']}})
    collection.find_one.assert_called_once_with({'_id': head['_id']})
    assert closed == [True]


@pytest.mark.parametrize('field', ['payload', 'sha256', 'raw_bytes'])
def test_member_signup_format_one_missing_integrity_fields_fails_as_durability_error(field):
    document = saved_weights_snapshot()
    document.pop(field)
    read = AsyncMock(return_value=document)
    collection = SimpleNamespace(find_one=read)
    mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=lambda **_: collection))
    with pytest.raises(state.DashboardDurabilityError, match='checksum or size'):
        asyncio.run(state.read_member_signup_state(mongo))
    read.assert_awaited_once_with({'_id': 'warriors-united-dashboard'})
