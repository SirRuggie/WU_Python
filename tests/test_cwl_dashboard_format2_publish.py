"""Synthetic Mongo durability protocol checks; no external connection."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import sqlite3

import pytest

from utils.cwl_dashboard_state import MongoDashboardState, DashboardDurabilityError, encode, decode, utcnow


class Cursor:
    def __init__(self, rows):
        self.rows = rows
    def __iter__(self):
        return iter(self.rows)
    def close(self):
        pass


class Collection:
    def __init__(self, document):
        self.documents = {document['_id']: deepcopy(document)}
        self.failure = None
        self.uploaded = []
        self.downloads = []
        self.head_writes = 0
        self.options = None

    def with_options(self, **options):
        self.options = options
        return self

    def matches(self, document, query):
        for field, value in query.items():
            current = document.get(field)
            if field == '$or':
                if not any(self.matches(document, part) for part in value):
                    return False
            elif isinstance(value, dict):
                if '$in' in value and current not in value['$in']:
                    return False
                if '$gt' in value and not current > value['$gt']:
                    return False
                if '$lte' in value and not current <= value['$lte']:
                    return False
            elif current != value:
                return False
        return True

    def find(self, query, projection=None):
        result = [deepcopy(row) for row in self.documents.values() if self.matches(row, query)]
        if projection:
            return Cursor([{'_id': row['_id']} for row in result])
        self.downloads.append([row['_id'] for row in result])
        return Cursor(result)

    def find_one(self, query):
        return next((deepcopy(row) for row in self.documents.values() if self.matches(row, query)), None)

    def update_one(self, query, update):
        is_head = 'format' in update.get('$set', {})
        if is_head:
            self.head_writes += 1
            if self.failure == 'head-before':
                raise TimeoutError('synthetic head timeout')
        row = next((row for row in self.documents.values() if self.matches(row, query)), None)
        if row:
            row.update(deepcopy(update.get('$set', {})))
            for field, value in update.get('$inc', {}).items():
                row[field] = row.get(field, 0) + value
            for field in update.get('$unset', {}):
                row.pop(field, None)
        if is_head and self.failure == 'head-after':
            raise TimeoutError('synthetic accepted head reply lost')
        return SimpleNamespace(matched_count=int(row is not None))

    def find_one_and_update(self, query, update, **kwargs):
        result = self.update_one(query, update)
        return self.find_one({'_id': query['_id']}) if result.matched_count else None

    def bulk_write(self, operations, **kwargs):
        if self.failure == 'upload-before':
            raise TimeoutError('synthetic upload timeout')
        for index, operation in enumerate(operations):
            digest = operation._filter['_id']
            self.documents.setdefault(digest, deepcopy(operation._doc['$setOnInsert']))
            self.uploaded.append(digest)
            if self.failure == 'upload-partial' and index == 0:
                raise TimeoutError('synthetic partial upload')
        if self.failure == 'upload-after':
            raise TimeoutError('synthetic upload reply lost')

    def update_many(self, query, update):
        if self.failure == 'touch':
            raise TimeoutError('synthetic touch timeout')
        rows = [row for row in self.documents.values() if self.matches(row, query)]
        for row in rows:
            row.update(deepcopy(update['$set']))
        return SimpleNamespace(matched_count=len(rows))


@pytest.fixture
def setup():
    db = sqlite3.connect(':memory:')
    db.executescript('CREATE TABLE seasons(id INTEGER);CREATE TABLE signups(tag TEXT);CREATE TABLE roster_entries(tag TEXT);INSERT INTO seasons VALUES(1);')
    head = {**encode(db), '_id': 'warriors-united-dashboard', 'revision': 1,
            'owner': None, 'lease_until': utcnow() - timedelta(seconds=1)}
    collection = Collection(head)
    owner = MongoDashboardState(collection)
    owner.acquire()
    yield db, collection, owner
    db.close()


def test_missing_only_upload_and_reused_parts_are_touched(setup):
    db, collection, owner = setup
    owner.publish(db)
    first = len(collection.uploaded)
    assert first > 0
    head = collection.find_one({'_id': owner.key})
    assert head['format'] == 2 and 'payload' not in head
    prior_times = {digest: collection.documents[digest]['last_used_at'] for digest in head['parts']}
    owner.publish(db)
    assert len(collection.uploaded) == first
    assert all(collection.documents[digest]['last_used_at'] >= stamp for digest, stamp in prior_times.items())
    assert owner.revision == 3
    restored = owner.decode_image(collection.find_one({'_id': owner.key}))
    assert restored.execute('SELECT * FROM seasons').fetchall() == [(1,)]
    restored.close()
    assert owner.last_part_read['downloaded_parts'] == 0


@pytest.mark.parametrize('failure', ['upload-before', 'upload-partial', 'upload-after', 'touch', 'head-before', 'head-after'])
def test_ambiguous_stage_fences_without_automatic_save_retry(setup, failure):
    db, collection, owner = setup
    collection.failure = failure
    with pytest.raises(DashboardDurabilityError):
        owner.publish(db)
    assert owner.poisoned
    writes = collection.head_writes
    with pytest.raises(DashboardDurabilityError):
        owner.publish(db)
    assert collection.head_writes == writes
    collection.failure = None
    image = owner.recovery_image()
    recovered = owner.decode_image(image)
    assert recovered.execute('SELECT * FROM seasons').fetchall() == [(1,)]
    recovered.close()
    owner.confirm_recovery(image)
    owner.finish_recovery(image)
    assert not owner.poisoned
    if failure == 'head-after':
        assert owner.last_part_read['downloaded_parts'] == 0


def test_recovery_downloads_only_evicted_or_missing_cache_entries(setup):
    db, collection, owner = setup
    owner.publish(db)
    hashes = list(owner._part_cache)
    removed = owner._part_cache.pop(hashes[0])
    owner._part_cache_bytes -= len(removed['payload'])
    collection.downloads.clear()
    owner.poisoned = True
    image = owner.recovery_image()
    assert collection.downloads == [[hashes[0]]]
    assert owner.last_part_read['downloaded_parts'] == 1
    owner.finish_recovery(image)


def test_new_owner_restores_all_parts_and_rejects_unknown_receipt(setup, tmp_path):
    db, collection, owner = setup
    owner.publish(db)
    owner.close()
    replacement = MongoDashboardState(collection)
    collection.downloads.clear()
    replacement.restore(tmp_path / 'replacement.sqlite')
    assert len(collection.downloads) == 1
    assert len(collection.downloads[0]) == len(collection.find_one({'_id': replacement.key})['parts'])
    replacement.poisoned = True
    collection.documents[replacement.key]['write_token'] = 'unknown'
    with pytest.raises(DashboardDurabilityError, match='attention'):
        replacement.recovery_image()


def test_expired_same_owner_can_publish(setup):
    db, collection, owner = setup
    collection.documents[owner.key]['lease_until'] = utcnow() - timedelta(seconds=1)
    owner.publish(db)
    assert not owner.poisoned
    assert collection.documents[owner.key]['format'] == 2


def test_replaced_owner_cannot_publish(setup):
    db, collection, owner = setup
    collection.documents[owner.key]['owner'] = 'replacement'
    with pytest.raises(DashboardDurabilityError):
        owner.publish(db)
    assert owner.poisoned
    assert collection.documents[owner.key]['format'] == 1


def test_corrupt_existing_content_hash_is_not_reused(setup):
    db, collection, owner = setup
    owner.publish(db)
    digest = next(iter(owner._part_cache))
    owner._part_cache.clear()
    owner._part_cache_bytes = 0
    collection.documents[digest]['payload'] = b'corrupt'
    owner._confirmed_parts = frozenset() # Force unconfirmed reuse, not trusted current head.
    with pytest.raises(DashboardDurabilityError):
        owner.publish(db)
    assert owner.poisoned


def test_verified_cache_is_bounded(setup):
    import hashlib
    import zlib
    db, collection, owner = setup
    for index in range(4100):
        raw = str(index).encode()
        owner._remember_part({'_id': hashlib.sha256(raw).hexdigest(), 'payload': zlib.compress(raw), 'raw_bytes': len(raw)})
    assert len(owner._part_cache) == 4096
    assert owner._part_cache_bytes <= 12 * 1024 * 1024


def test_open_keeps_majority_journal_and_primary(monkeypatch):
    from utils import cwl_dashboard_state as state
    collection = Collection({'_id': 'fixture'})
    client = SimpleNamespace()
    monkeypatch.setattr(state, 'MongoClient', lambda *args, **kwargs: client)
    monkeypatch.setattr(state, 'collection_for', lambda *args, **kwargs: collection)
    owner = state.MongoDashboardState.open('mongodb://synthetic.invalid')
    assert owner.collection is collection
    assert collection.options['write_concern'].document == {'w': 'majority', 'j': True}
    assert collection.options['read_concern'].level == 'majority'
    assert collection.options['read_preference'] == state.ReadPreference.PRIMARY


def test_sqlite_commit_failure_fences_then_recovers_confirmed_parts(tmp_path, monkeypatch):
    from cwl_web.store import Store
    path = tmp_path / 'working.sqlite'
    store = Store(path)
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'Synthetic')")
    with store.read() as db:
        head = {**encode(db), '_id': 'warriors-united-dashboard', 'revision': 1,
                'owner': None, 'lease_until': utcnow() - timedelta(seconds=1)}
    collection = Collection(head)
    owner = MongoDashboardState(collection)
    owner.acquire()
    store.durability = owner
    connect = sqlite3.connect
    class FailedCommit(sqlite3.Connection):
        def commit(self):
            raise sqlite3.OperationalError('synthetic local commit failure')
    def failing_connect(database, *args, **kwargs):
        if str(database) == str(path):
            kwargs['factory'] = FailedCommit
        return connect(database, *args, **kwargs)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, 'connect', failing_connect)
            with pytest.raises(sqlite3.OperationalError):
                with store.tx() as db:
                    db.execute("INSERT INTO grants(user_id,granted_by) VALUES('confirmed','fixture')")
        assert owner.poisoned
        with connect(path) as db:
            assert db.execute('SELECT COUNT(*) FROM grants').fetchone()[0] == 0
        assert store.recover_durability()
        assert not owner.poisoned
        assert store.one('SELECT user_id FROM grants')['user_id'] == 'confirmed'
        assert owner.last_part_read['downloaded_parts'] == 0
    finally:
        store._writer.shutdown(wait=True)


def test_recovery_reread_batches_only_parts_still_missing_from_verified_cache(setup, monkeypatch):
    db, collection, owner = setup
    owner.publish(db)
    absent = list(owner._part_cache)[:2]
    assert len(absent) == 2
    for digest in absent:
        held = owner._part_cache.pop(digest)
        owner._part_cache_bytes -= len(held['payload'])
    batches = []
    original = collection.find

    def find(query, projection=None):
        hashes = list(query['_id']['$in'])
        batches.append(hashes)
        cursor = original(query, projection)
        rows = list(cursor)
        cursor.close()
        if len(batches) == 1:
            rows = [part for part in rows if part['_id'] != absent[1]]
        return Cursor(rows)

    monkeypatch.setattr(collection, 'find', find)
    owner.poisoned = True
    image = owner.recovery_image()
    assert batches == [absent, [absent[1]]]
    assert owner.last_part_read['downloaded_parts'] == 2
    recovered = owner.decode_image(image)
    try:
        assert recovered.execute('SELECT * FROM seasons').fetchall() == [(1,)]
    finally:
        recovered.close()
    assert batches == [absent, [absent[1]]]
    assert owner.last_part_read['downloaded_parts'] == 0
    owner.finish_recovery(image)


def test_confirmed_head_parts_are_not_queried_or_touched(setup, monkeypatch):
    db, collection, owner = setup
    owner.publish(db)
    def unexpected(*args, **kwargs):
        raise AssertionError("confirmed parts need no lookup or touch")
    monkeypatch.setattr(collection, 'find', unexpected)
    monkeypatch.setattr(collection, 'update_many', unexpected)
    owner._part_cache.clear()  # Membership is confirmed head, not cache contents.
    owner.publish(db)
    assert owner.revision == 3


def test_startup_and_fenced_recovery_confirm_only_authoritative_manifest(setup, tmp_path, monkeypatch):
    db, collection, owner = setup
    owner.publish(db)
    owner.close()
    replacement = MongoDashboardState(collection)
    replacement.restore(tmp_path / 'restart.sqlite')
    expected = frozenset(collection.documents[owner.key]['parts'])
    assert replacement._confirmed_parts == expected
    replacement.poisoned = True
    image = replacement.recovery_image()
    replacement.finish_recovery(image)
    assert replacement._confirmed_parts == expected
    monkeypatch.setattr(collection, 'find', lambda *a, **k: pytest.fail('confirmed lookup'))
    monkeypatch.setattr(collection, 'update_many', lambda *a, **k: pytest.fail('confirmed touch'))
    replacement.publish(db)


def test_cold_upload_bson_budget_and_single_oversized_part(setup, monkeypatch):
    import os
    from bson import BSON
    from utils.cwl_dashboard_state import UPLOAD_BATCH_BYTES
    db, collection, owner = setup
    db.execute('CREATE TABLE large_data(value BLOB)')
    # Incompressible blobs force both multiple batches and valid oversized parts.
    db.executemany('INSERT INTO large_data VALUES(?)', [(os.urandom(45000),) for _ in range(10)])
    batches = []
    original = collection.bulk_write
    def bulk(operations, **kwargs):
        sizes = [len(BSON.encode({'q': op._filter, 'u': op._doc, 'upsert': True})) + 16 for op in operations]
        batches.append(sizes)
        return original(operations, **kwargs)
    monkeypatch.setattr(collection, 'bulk_write', bulk)
    owner.publish(db)
    assert len(batches) > 1
    assert all(sum(batch) + 1024 <= UPLOAD_BATCH_BYTES or len(batch) == 1 for batch in batches)
    restored = owner.decode_image(collection.documents[owner.key])
    try:
        assert restored.execute('SELECT value FROM large_data').fetchall() == db.execute('SELECT value FROM large_data').fetchall()
    finally:
        restored.close()
