from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import sqlite3
import asyncio
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from cwl_web.store import Store
from dashboard_local_fixture import transfer_local_fixture
from utils.clan_weight_store import ClanWeightStore
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.cwl_dashboard_state import (
    MongoDashboardState, DashboardDurabilityError, encode, decode, utcnow, database_lock,
)


def saved_weights_snapshot():
    """A genuine encoded dashboard image with both saved-weight owners."""
    with sqlite3.connect(':memory:') as db:
        db.executescript('''
            CREATE TABLE seasons(id INTEGER);
            CREATE TABLE signups(tag TEXT);
            CREATE TABLE roster_entries(tag TEXT);
            CREATE TABLE player_weights(tag TEXT, weight INTEGER, player_name TEXT, updated_at TEXT);
            CREATE TABLE clan_player_weights(tag TEXT, weight INTEGER, player_name TEXT, updated_at TEXT);
            INSERT INTO player_weights VALUES('#SAVED',140000,'Manual','2026-12-23T10:00:00+00:00');
            INSERT INTO player_weights VALUES('#BLANK',150000,'Old','2026-12-23T10:00:00+00:00');
            INSERT INTO player_weights VALUES('#MANUAL',130000,'Manual only',NULL);
            INSERT INTO clan_player_weights VALUES('#SAVED',145000,'Official','2026-12-22T10:00:00+00:00');
            INSERT INTO clan_player_weights VALUES('#BLANK',NULL,'Cleared','2026-12-22T10:00:00+00:00');
        ''')
        return {**encode(db), 'revision': 9, 'owner': 'fixture',
                'lease_until': utcnow() + timedelta(seconds=60)}


def snapshot_mongo(document):
    seen = []
    read = AsyncMock(return_value=document)

    def with_options(**options):
        seen.append(options)
        return SimpleNamespace(find_one=read)

    return SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=with_options)), read, seen


def test_saved_weight_snapshot_preserves_blank_precedence_and_read_only(monkeypatch):
    from utils import cwl_dashboard_state as state
    from utils.clan_weights import replacement_weights
    monkeypatch.delenv('CWL_WEB_DB_PATH', raising=False)
    document = saved_weights_snapshot()
    original = deepcopy(document)
    mongo, read, options = snapshot_mongo(document)
    saved = asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    assert saved == {
        '#SAVED': {'tag': '#SAVED', 'name': 'Official', 'saved_weight': 145000,
                   'saved_at': '2026-12-22T10:00:00+00:00'},
        '#BLANK': {'tag': '#BLANK', 'name': 'Cleared', 'saved_weight': None,
                   'saved_at': '2026-12-22T10:00:00+00:00'},
        '#MANUAL': {'tag': '#MANUAL', 'name': 'Manual only', 'saved_weight': 130000,
                    'saved_at': None},
    }
    assert replacement_weights([{'player_tag': tag} for tag in saved], saved,
                               {'#SAVED': 100000, '#BLANK': 160000}) == {
        '#SAVED': 145000, '#BLANK': None, '#MANUAL': 130000}
    assert document == original
    assert options[0]['read_concern'].level == 'majority'
    assert options[0]['read_preference'] == state.ReadPreference.PRIMARY
    read.assert_awaited_once_with({'_id': 'warriors-united-dashboard'})


@pytest.mark.parametrize('failure', ['missing', 'checksum', 'expired', 'missing-tables', 'missing-column'])
def test_saved_weights_missing_or_corrupt_snapshot_fails(failure):
    from utils import cwl_dashboard_state as state
    document = saved_weights_snapshot()
    if failure == 'missing':
        document = None
    elif failure == 'checksum':
        document['sha256'] = 'incorrect'
    elif failure == 'expired':
        document['lease_until'] = utcnow() - timedelta(seconds=1)
    else:
        db = decode(document)
        try:
            if failure == 'missing-tables':
                db.execute('DROP TABLE clan_player_weights')
                db.execute('DROP TABLE player_weights')
            else:
                db.execute('ALTER TABLE clan_player_weights RENAME COLUMN weight TO invalid')
            document.update(encode(db))
        finally:
            db.close()
    mongo, _, _ = snapshot_mongo(document)
    with pytest.raises(DashboardDurabilityError, match='Saved weights state unavailable'):
        asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))


def test_saved_weights_reader_has_no_cache_and_closes_decoded_connections(monkeypatch):
    from utils import cwl_dashboard_state as state
    original_decode = state.decode
    opened = []

    class Tracked(sqlite3.Connection):
        closed = False

        def close(self):
            super().close()
            self.closed = True

    def tracked_decode(document):
        original = original_decode(document)
        db = sqlite3.connect(':memory:', factory=Tracked)
        original.backup(db)
        original.close()
        opened.append(db)
        return db

    monkeypatch.setattr(state, 'decode', tracked_decode)
    mongo, read, _ = snapshot_mongo(saved_weights_snapshot())
    asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    assert read.await_count == 2 and len(opened) == 2
    for db in opened:
        assert db.closed


def test_saved_weights_all_rows_supports_low_sqlite_variable_limit():
    from utils.clan_weights import replacement_saved_weights
    db = decode(saved_weights_snapshot())
    try:
        db.executemany('INSERT INTO player_weights VALUES(?,?,?,NULL)',
                       [(f'#M{i}', 140000, 'Many') for i in range(1200)])
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 10)
        before = list(db.iterdump())
        assert len(replacement_saved_weights(db)) == 1203
        assert replacement_saved_weights(db, []) == {}
        assert replacement_saved_weights(db, ['#BLANK'])['#BLANK']['saved_weight'] is None
        assert list(db.iterdump()) == before
        assert db.row_factory is None
        assert db.execute('SELECT 1').fetchone() == (1,)
    finally:
        db.close()


@pytest.mark.parametrize('retained', ['player_weights', 'clan_player_weights'])
def test_saved_weights_one_available_table_is_compatible(retained):
    from utils import cwl_dashboard_state as state
    document = saved_weights_snapshot()
    db = decode(document)
    try:
        removed = 'player_weights' if retained == 'clan_player_weights' else 'clan_player_weights'
        db.execute('DROP TABLE ' + removed)
        document.update(encode(db))
    finally:
        db.close()
    mongo, _, _ = snapshot_mongo(document)
    saved = asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    assert saved['#SAVED']['saved_weight'] == (145000 if retained == 'clan_player_weights' else 140000)
    assert saved['#BLANK']['saved_weight'] == (None if retained == 'clan_player_weights' else 150000)


@pytest.mark.parametrize('guild', [7, None, True, str(WARRIORS_UNITED_GUILD_ID)])
def test_saved_weights_other_guild_never_reads_global_snapshot(guild):
    from utils import cwl_dashboard_state as state
    mongo, read, options = snapshot_mongo(saved_weights_snapshot())
    with pytest.raises(DashboardDurabilityError):
        asyncio.run(state.read_saved_weights(mongo, guild))
    assert not options
    read.assert_not_awaited()


def test_saved_weights_connection_close_on_query_failure(monkeypatch):
    from utils import cwl_dashboard_state as state
    from utils import clan_weights
    original_decode = state.decode
    opened = []

    class Tracked(sqlite3.Connection):
        closed = False

        def close(self):
            super().close()
            self.closed = True

    def tracked_decode(document):
        original = original_decode(document)
        db = sqlite3.connect(':memory:', factory=Tracked)
        original.backup(db)
        original.close()
        opened.append(db)
        return db

    def fail(db, tags=None):
        assert db.execute('PRAGMA query_only').fetchone()[0] == 1
        raise sqlite3.OperationalError('fixture error')

    monkeypatch.setattr(state, 'decode', tracked_decode)
    monkeypatch.setattr(clan_weights, 'replacement_saved_weights', fail)
    mongo, _, _ = snapshot_mongo(saved_weights_snapshot())
    with pytest.raises(DashboardDurabilityError):
        asyncio.run(state.read_saved_weights(mongo, WARRIORS_UNITED_GUILD_ID))
    assert opened[0].closed


class PartCursor:
    def __init__(self, rows):
        self.rows = rows

    def __iter__(self):
        return iter(self.rows)

    def close(self):
        pass


class Collection:
    def __init__(self):
        self.doc = None
        self.parts = {}
        self.fail = None

    def matches(self, query, document=None):
        document = self.doc if document is None else document
        if document is None:
            return False
        for key, value in query.items():
            if key == '$or':
                if not any(self.matches(item, document) for item in value):
                    return False
            elif isinstance(value, dict) and '$lte' in value:
                if document[key] > value['$lte']:
                    return False
            elif isinstance(value, dict) and '$gt' in value:
                if document[key] <= value['$gt']:
                    return False
            elif isinstance(value, dict) and '$in' in value:
                if document.get(key) not in value['$in']:
                    return False
            elif document.get(key) != value:
                return False
        return True

    def insert_one(self, document):
        if self.doc:
            raise DuplicateKeyError('existing')
        self.doc = deepcopy(document)

    def update_one(self, query, update):
        if self.fail == 'before':
            raise RuntimeError('offline')
        matches = self.matches(query)
        if matches:
            self.doc.update(deepcopy(update.get('$set', {})))
            for key, value in update.get('$inc', {}).items():
                self.doc[key] += value
            for key in update.get('$unset', {}):
                self.doc.pop(key, None)
        if self.fail == 'after':
            raise RuntimeError('lost acknowledgement')
        return SimpleNamespace(matched_count=int(matches))

    def find(self, query, projection=None):
        rows = [deepcopy(row) for row in [self.doc, *self.parts.values()]
                if row is not None and self.matches(query, row)]
        if projection:
            rows = [{key: value for key, value in row.items() if projection.get(key)} for row in rows]
        return PartCursor(rows)

    def find_one(self, query):
        return next(iter(self.find(query)), None)

    def bulk_write(self, operations, **kwargs):
        for operation in operations:
            key = operation._filter['_id']
            self.parts.setdefault(key, deepcopy(operation._doc['$setOnInsert']))
        return SimpleNamespace(acknowledged=True)

    def update_many(self, query, update):
        rows = [row for row in self.parts.values() if self.matches(query, row)]
        for row in rows:
            row.update(deepcopy(update.get('$set', {})))
        return SimpleNamespace(matched_count=len(rows))

    def find_one_and_update(self, query, update, **kwargs):
        result = self.update_one(query, update)
        return deepcopy(self.doc) if result.matched_count else None


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / 'original.sqlite'
    store = Store(path)
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'November 2026')")
        db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES(1,'#ABC','123','lazy',0,'Name',17)")
        db.execute("INSERT INTO roster_entries(season_id,tag,manual_weight) VALUES(1,'#ABC',149000)")
    collection = Collection()
    owner = MongoDashboardState(collection)
    owner.seed(path)
    owner.restore(path)
    store = Store(path, durability=owner)
    return path, store, owner, collection


def test_successful_save_recovers_on_empty_replacement_server(setup, tmp_path):
    path, store, owner, collection = setup
    with store.tx() as db:
        db.execute('UPDATE roster_entries SET manual_weight=150000')
    trial = ClanWeightStore(path, transaction_factory=store.tx)
    trial.save({'tag': '#CLAN', 'name': 'FWA clan', 'members': [
        {'tag': '#ABC', 'name': 'Name', 'town_hall': 17}]},
        [{'tag': '#ABC', 'revision': 0, 'weight': 149000, 'storages': 5}], '123', 'Discord name')
    trial.remember_lineup('#CLAN', {'order': {'#ABC': 1}, 'state': 'warEnded', 'end_time': '20261021T070000.000Z'})
    owner.close()
    replacement = tmp_path / 'new-server' / 'recovered.sqlite'
    recovered = MongoDashboardState(collection)
    recovered.restore(replacement)
    transfer_local_fixture(path, replacement)
    new = Store(replacement, durability=recovered)
    assert new.one('SELECT manual_weight FROM roster_entries')['manual_weight'] == 150000
    assert new.one('SELECT count(*) n FROM signups')['n'] == 1
    assert new.one('SELECT weight FROM clan_player_weights')['weight'] == 149000
    assert ClanWeightStore(replacement).saved_lineup('#CLAN')['order'] == {'#ABC': 1}
    assert new.one('SELECT actor_name FROM clan_player_weight_history')['actor_name'] == 'Discord name'


@pytest.mark.parametrize('failure,expected', [('before', 149000), ('after', 151000)])
def test_unknown_mongo_result_fences_writes_and_restores_truth(setup, tmp_path, failure, expected):
    path, store, owner, collection = setup
    collection.fail = failure
    with pytest.raises(DashboardDurabilityError):
        with store.tx() as db:
            db.execute('UPDATE roster_entries SET manual_weight=151000')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT manual_weight FROM roster_entries').fetchone()[0] == 149000
    with pytest.raises(DashboardDurabilityError):
        with store.tx():
            pass
    collection.fail = None
    owner.close()
    replacement = MongoDashboardState(collection)
    recovered = tmp_path / 'recovered.sqlite'
    replacement.restore(recovered)
    transfer_local_fixture(path, recovered)
    assert Store(recovered).one('SELECT manual_weight FROM roster_entries')['manual_weight'] == expected


def test_crash_after_mongo_before_sqlite_commit_recovers_change(setup, tmp_path):
    path, store, owner, collection = setup
    with sqlite3.connect(path) as db:
        db.execute('UPDATE roster_entries SET manual_weight=152000')
        owner.publish(db)
        db.rollback()  # Crash loses the local transaction, but not the Mongo head.
    collection.doc['lease_until'] = utcnow() - timedelta(seconds=1)
    replacement = MongoDashboardState(collection)
    recovered = tmp_path / 'crash-recovered.sqlite'
    replacement.restore(recovered)
    transfer_local_fixture(path, recovered)
    assert Store(recovered).one('SELECT manual_weight FROM roster_entries')['manual_weight'] == 152000
    with pytest.raises(DashboardDurabilityError):
        with store.tx() as db:
            db.execute('UPDATE roster_entries SET manual_weight=153000')


def test_second_server_cannot_claim_active_writer(setup):
    _, _, _, collection = setup
    with pytest.raises(DashboardDurabilityError):
        MongoDashboardState(collection).acquire()


def test_rollback_does_not_publish(setup):
    _, store, owner, collection = setup
    revision = owner.revision
    with pytest.raises(ValueError):
        with store.tx() as db:
            db.execute('UPDATE roster_entries SET manual_weight=160000')
            raise ValueError('invalid request')
    assert collection.doc['revision'] == revision


def test_read_only_transaction_does_not_write_checkpoint(setup):
    _, store, owner, collection = setup
    revision = owner.revision
    with store.tx() as db:
        db.execute('SELECT * FROM signups').fetchall()
    assert collection.doc['revision'] == revision


def test_corrupt_checkpoint_does_not_replace_local_database(setup):
    path, store, owner, collection = setup
    owner.close()
    collection.doc['sha256'] = 'corrupted'
    with pytest.raises(DashboardDurabilityError):
        MongoDashboardState(collection).restore(path)
    assert Store(path).one('SELECT count(*) n FROM signups')['n'] == 1


def test_missing_mongo_never_initializes_empty_replacement(tmp_path):
    path = tmp_path / 'absent.sqlite'
    with pytest.raises(DashboardDurabilityError):
        MongoDashboardState(Collection()).restore(path)
    assert not path.exists()


def test_seed_does_not_overwrite_existing_state(setup):
    path, _, owner, _ = setup
    with pytest.raises(DuplicateKeyError):
        owner.seed(path)


def test_local_process_lock_blocks_recovery_race(tmp_path):
    path = tmp_path / 'database.sqlite'
    with database_lock(path):
        with pytest.raises(DashboardDurabilityError):
            with database_lock(path):
                pass


def test_empty_or_invalid_database_cannot_seed(tmp_path):
    owner = MongoDashboardState(Collection())
    with pytest.raises(DashboardDurabilityError):
        owner.seed(tmp_path / 'missing.sqlite')
    bad = tmp_path / 'bad.sqlite'
    with sqlite3.connect(bad) as db:
        db.execute('CREATE TABLE wrong(x)')
    with pytest.raises(DashboardDurabilityError):
        owner.seed(bad)


def test_corrupt_local_file_is_replaced_from_verified_mongo(setup):
    path, _, owner, collection = setup
    owner.close()
    path.write_bytes(b'corrupt local database')
    replacement = MongoDashboardState(collection)
    replacement.restore(path)
    assert Store(path).one('SELECT count(*) n FROM signups')['n'] == 1
    assert path.with_name(path.name + '.before-mongo').read_bytes() == b'corrupt local database'


def test_real_mongo_recovery_when_local_binary_is_available(setup, tmp_path, monkeypatch):
    """Opt-in standalone authenticated Mongo; no production URI or test credentials."""
    import os
    import secrets
    import socket
    import subprocess
    import time
    from pymongo import MongoClient
    from urllib.parse import quote

    binary = os.environ.get('CWL_RECOVERY_MONGOD')
    if not binary:
        pytest.skip('Set CWL_RECOVERY_MONGOD to run an isolated real Mongo recovery drill')
    monkeypatch.delenv('MONGODB_ROUTES', raising=False)
    source, _, _, _ = setup
    data = tmp_path / 'mongodata'
    data.mkdir()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    uri = f'mongodb://127.0.0.1:{port}/?directConnection=true'
    with (tmp_path / 'mongod.log').open('w') as log:
        proc = subprocess.Popen([binary, '--dbpath', str(data), '--bind_ip', '127.0.0.1',
            '--port', str(port), '--auth', '--nounixsocket', '--wiredTigerCacheSizeGB', '0.25'], stdout=log, stderr=log)
        first = second = None
        try:
            with MongoClient(uri, serverSelectionTimeoutMS=500) as bootstrap:
                for _ in range(40):
                    try:
                        bootstrap.admin.command('ping')
                        break
                    except Exception:
                        assert proc.poll() is None
                        time.sleep(0.1)
                password = secrets.token_urlsafe(24)
                bootstrap.admin.command('createUser', 'recovery', pwd=password, roles=[{'role': 'root', 'db': 'admin'}])
            authenticated = f'mongodb://recovery:{quote(password, safe="")}@127.0.0.1:{port}/?authSource=admin&directConnection=true'
            first = MongoDashboardState.open(authenticated)
            first.seed(source)
            first.restore(source)
            store = Store(source, durability=first)
            with store.tx() as db:
                db.execute('UPDATE roster_entries SET manual_weight=179000')
                from utils.cwl_bonus_allowance import AllowanceStore
                allowance = AllowanceStore(db, 1, '2026-11')
                allowance.capture_league('#C2Y', 'Crystal League I', '2026-11-02T00:00:00Z')
                allowance.capture_war('#Y2Y', {'state': 'ENDED', 'team_size': 30,
                    'clan': {'tag': '#C2Y', 'stars': 70, 'destruction': 90},
                    'opponent': {'tag': '#J2Y', 'stars': 60, 'destruction': 80}})
            first.close()
            first = None
            second = MongoDashboardState.open(authenticated)
            replacement = tmp_path / 'replacement-server.sqlite'
            second.restore(replacement)
            transfer_local_fixture(source, replacement)
            recovered = Store(replacement)
            assert recovered.one('SELECT manual_weight FROM roster_entries')['manual_weight'] == 179000
            assert recovered.one('SELECT league FROM bonus_allowance_leagues')['league'] == 'Crystal League I'
            assert recovered.one('SELECT war_tag FROM bonus_allowance_wars')['war_tag'] == '#Y2Y'
            assert second.collection.write_concern.document == {'w': 'majority', 'j': True}
        finally:
            for client in (first, second):
                if client:
                    client.close()
            proc.terminate()
            proc.wait(timeout=20)


def test_local_commit_failure_fences_process_but_mongo_has_saved_change(setup, monkeypatch):
    _, store, owner, collection = setup
    original = sqlite3.connect

    class FailedCommit(sqlite3.Connection):
        def commit(self):
            raise sqlite3.OperationalError('simulated disk failure')

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', lambda *args, **kwargs: original(*args, factory=FailedCommit, **kwargs))
        with pytest.raises(sqlite3.OperationalError):
            with store.tx() as db:
                db.execute('UPDATE roster_entries SET manual_weight=155000')
    assert owner.poisoned
    recovered = decode(collection.doc, collection.parts)
    try:
        assert recovered.execute('SELECT manual_weight FROM roster_entries').fetchone()[0] == 155000
    finally:
        recovered.close()


def test_heartbeat_failure_fences_further_writes(setup):
    _, store, owner, collection = setup
    collection.fail = 'before'
    with pytest.raises(DashboardDurabilityError):
        owner.heartbeat()
    with pytest.raises(DashboardDurabilityError):
        with store.tx():
            pass



def test_replacement_server_requires_explicit_local_ledger_restore(setup, tmp_path):
    from utils.dashboard_local_store import LocalStoreUnavailable
    path, store, owner, collection = setup
    store.local.create_session({
        'token_hash': 'local-only', 'user_id': '123', 'username': 'Fixture',
        'guild_owner': 0, 'csrf': 'csrf', 'expires_at': 9999999999,
        'display_name': None, 'avatar_url': None, 'is_bot': 0,
    }, now=100)
    owner.close()
    replacement = tmp_path / 'replacement.sqlite'
    recovered = MongoDashboardState(collection)
    try:
        recovered.restore(replacement)
        with pytest.raises(LocalStoreUnavailable, match='Restore the verified SQLite backup'):
            Store(replacement)
        transfer_local_fixture(path, replacement)
        new = Store(replacement, durability=recovered)
        assert new.session('local-only', 100)['user_id'] == '123'
    finally:
        recovered.close()
