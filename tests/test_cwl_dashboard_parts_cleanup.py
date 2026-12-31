"""Transaction-shaped synthetic checks; real interleavings have separate rehearsal."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import re
import threading
from types import SimpleNamespace

import pytest

from test_cwl_dashboard_format2_publish import Collection, Cursor, setup
from utils.cwl_dashboard_state import utcnow


class Session:
    def __init__(self, collection):
        self.collection = collection
        self.active = False
    def __enter__(self):
        return self
    def start_transaction(self, **options):
        self.collection.events.append(('start', options))
        self.original = self.collection.documents
        self.collection.documents = deepcopy(self.original)
        self.active = True
    def commit_transaction(self):
        self.collection.events.append(('commit',))
        if self.collection.fault == 'commit-before':
            raise TimeoutError('synthetic commit failure')
        self.original.clear()
        self.original.update(self.collection.documents)
        self.collection.documents = self.original
        self.active = False
        if self.collection.fault == 'commit-after':
            raise TimeoutError('synthetic commit reply lost')
    def __exit__(self, *args):
        if self.active:
            self.collection.events.append(('abort',))
            self.collection.documents = self.original


class LimitedCursor(Cursor):
    def limit(self, limit):
        self.rows = self.rows[:limit]
        return self
    def max_time_ms(self, value):
        assert value == 500
        return self


class CleanupCollection(Collection):
    def __init__(self, document):
        super().__init__(document)
        self.events = []
        self.fault = None
        self.database = SimpleNamespace(client=SimpleNamespace(start_session=lambda: Session(self)))
    def matches(self, document, query):
        for field, value in query.items():
            if isinstance(value, dict):
                current = document.get(field)
                if '$regex' in value and (not isinstance(current, str) or not re.fullmatch(value['$regex'], current)):
                    return False
                if '$nin' in value and current in value['$nin']:
                    return False
                if '$lt' in value and (current is None or not current < value['$lt']):
                    return False
        return super().matches(document, query)
    def find_one(self, query, **kwargs):
        return super().find_one(query)
    def update_one(self, query, update, **kwargs):
        if kwargs.get('session'):
            self.events.append(('guard', deepcopy(query)))
            if self.fault == 'guard':
                return SimpleNamespace(matched_count=0)
        return super().update_one(query, update)
    def find(self, query, projection=None, **kwargs):
        if kwargs.get('session'):
            self.events.append(('select',))
            return LimitedCursor([deepcopy(row) for row in self.documents.values() if self.matches(row, query)])
        return super().find(query, projection)
    def update_many(self, query, update, **kwargs):
        return super().update_many(query, update)
    def delete_many(self, query, **kwargs):
        self.events.append(('delete', deepcopy(query)))
        if self.fault == 'delete':
            raise TimeoutError('synthetic delete deadline')
        keys = [key for key, row in self.documents.items() if self.matches(row, query)]
        for key in keys:
            del self.documents[key]
        return SimpleNamespace(deleted_count=len(keys))


@pytest.fixture
def cleanup_setup(setup):
    db, original, owner = setup
    collection = CleanupCollection(original.documents[owner.key])
    owner.collection = collection
    owner.publish(db)
    for index in range(4):
        key = hashlib.sha256(str(index).encode()).hexdigest()
        collection.documents[key] = {'_id': key, 'last_used_at': utcnow() - timedelta(hours=49)}
    return db, collection, owner


def test_small_stale_unused_batch_has_head_guard_and_one_commit(cleanup_setup):
    db, collection, owner = cleanup_setup
    head = deepcopy(collection.documents[owner.key])
    result = owner.cleanup_parts(limit=2)
    assert result == {'status': 'complete', 'deleted': 2}
    assert all(key in collection.documents for key in head['parts'])
    assert [event[0] for event in collection.events] == ['start', 'guard', 'select', 'delete', 'commit']
    options = collection.events[0][1]
    assert options['write_concern'].document == {'w': 'majority', 'j': True}
    assert options['max_commit_time_ms'] == 250
    owner.publish(db)


@pytest.mark.parametrize('fault', ['guard', 'delete', 'commit-before', 'commit-after'])
def test_failed_cleanup_keeps_save_viable_without_callback_retry(cleanup_setup, fault):
    db, collection, owner = cleanup_setup
    collection.fault = fault
    result = owner.cleanup_parts()
    assert result['status'] in ('failed', 'lost_owner')
    assert not owner.poisoned
    assert sum(event[0] == 'start' for event in collection.events) == 1
    assert sum(event[0] == 'commit' for event in collection.events) <= 1
    assert all(key in collection.documents for key in collection.documents[owner.key]['parts'])
    collection.fault = None
    owner.publish(db)


def test_new_owner_or_expired_lease_blocks_deletion(cleanup_setup):
    db, collection, owner = cleanup_setup
    collection.documents[owner.key]['owner'] = 'replacement'
    before = deepcopy(collection.documents)
    assert owner.cleanup_parts()['status'] == 'lost_owner'
    assert collection.documents == before
    assert not owner.poisoned


def test_recent_and_referenced_parts_remain(cleanup_setup):
    db, collection, owner = cleanup_setup
    recent = hashlib.sha256(b'recent').hexdigest()
    collection.documents[recent] = {'_id': recent, 'last_used_at': utcnow() - timedelta(hours=47)}
    assert owner.cleanup_parts()['deleted'] == 4
    assert recent in collection.documents
    assert all(key in collection.documents for key in collection.documents[owner.key]['parts'])


def test_busy_owner_skips_without_starting_session(cleanup_setup):
    db, collection, owner = cleanup_setup
    acquired, release = threading.Event(), threading.Event()
    def hold():
        with owner.operation_lock:
            acquired.set()
            release.wait(3)
    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert acquired.wait(1)
        assert owner.cleanup_parts() == {'status': 'busy', 'deleted': 0}
        assert collection.events == []
    finally:
        release.set()
        thread.join()


def test_unpublished_and_poisoned_owner_skip(cleanup_setup):
    db, collection, owner = cleanup_setup
    owner._publishing = True
    assert owner.cleanup_parts()['status'] == 'inactive'
    owner._publishing = False
    owner.poisoned = True
    assert owner.cleanup_parts()['status'] == 'inactive'
    assert collection.events == []


def test_lifecycle_runs_maintenance_as_separate_writer_job_and_cancels(monkeypatch):
    import asyncio
    from cwl_web import durability as lifecycle_module
    async def check():
        observed = []
        completed = asyncio.Event()
        original_sleep = asyncio.sleep
        used = False
        async def sleep(seconds):
            nonlocal used
            if seconds == 300 and not used:
                used = True
                await original_sleep(0)
                return
            await asyncio.Event().wait()
        class Owner:
            poisoned = False
            def heartbeat(self):
                observed.append('heartbeat')
            def cleanup_parts(self, **kwargs):
                observed.append('cleanup')
                completed.set()
        owner = Owner()
        class Store:
            durability = owner
            async def run_writer(self, operation):
                observed.append('writer-job')
                return operation()
        monkeypatch.setattr(lifecycle_module.asyncio, 'sleep', sleep)
        lifecycle = lifecycle_module.lifecycle({'store': Store()})
        await anext(lifecycle)
        await asyncio.wait_for(completed.wait(), 1)
        await lifecycle.aclose()
        assert observed == ['writer-job', 'cleanup']
    asyncio.run(check())


def test_maintenance_refreshes_current_head_and_skips_duplicate_batch_refresh(cleanup_setup, monkeypatch):
    db, collection, owner = cleanup_setup
    referenced = collection.documents[owner.key]['parts']
    for digest in referenced:
        collection.documents[digest]['last_used_at'] = utcnow() - timedelta(hours=60)
    refreshes = []
    original = collection.update_many
    def update(query, values, **kwargs):
        refreshes.append(query)
        return original(query, values, **kwargs)
    monkeypatch.setattr(collection, 'update_many', update)
    assert owner.cleanup_parts(limit=2)['deleted'] == 2
    assert owner.cleanup_parts(limit=2, refresh=False)['deleted'] == 2
    assert owner.cleanup_parts(limit=2, refresh=False)['deleted'] == 0
    assert len(refreshes) == 1
    assert all(collection.documents[d]['last_used_at'] > utcnow() - timedelta(minutes=1) for d in referenced)
    # A later maintenance pass must refresh even the unchanged head again.
    owner.cleanup_parts()
    assert len(refreshes) == 2


def test_lifecycle_drains_backlog_in_separate_jobs_with_saves_between(monkeypatch):
    import asyncio
    from cwl_web import durability as module
    async def check():
        completed = asyncio.Event()
        original_sleep = asyncio.sleep
        events = []
        first_sleep = True
        async def sleep(seconds):
            nonlocal first_sleep
            if seconds == 300 and first_sleep:
                first_sleep = False
                return
            if seconds == 0:
                await original_sleep(0)
                return
            await asyncio.Event().wait()
        class Owner:
            poisoned = False
            remaining = 60
            def cleanup_parts(self, **kwargs):
                events.append(('batch', kwargs['refresh']))
                count = min(20, self.remaining)
                self.remaining -= count
                if not count:
                    completed.set()
                return {'status': 'complete', 'deleted': count}
            def heartbeat(self):
                pass
        owner = Owner()
        class Store:
            durability = owner
            async def run_writer(self, operation):
                result = operation()
                events.append(('save',)) # Queued save admitted before next batch.
                await original_sleep(0)
                return result
        monkeypatch.setattr(module.asyncio, 'sleep', sleep)
        lifecycle = module.lifecycle({'store': Store()})
        await anext(lifecycle)
        await asyncio.wait_for(completed.wait(), 1)
        await lifecycle.aclose()
        assert owner.remaining == 0
        assert events == [('batch', True), ('save',), ('batch', False), ('save',), ('batch', False), ('save',), ('batch', False), ('save',)]
    asyncio.run(check())


def test_backlog_empties_with_actual_saves_interleaved(cleanup_setup):
    db, collection, owner = cleanup_setup
    for index in range(60):
        key = hashlib.sha256(f'backlog-{index}'.encode()).hexdigest()
        collection.documents[key] = {'_id': key, 'last_used_at': utcnow() - timedelta(hours=49)}
    deleted = 0
    saves = 0
    for index in range(10):
        result = owner.cleanup_parts(refresh=index == 0)
        assert result['status'] == 'complete'
        deleted += result['deleted']
        if result['deleted'] < 20:
            break
        db.execute('INSERT INTO seasons VALUES(?)', (index + 2,))
        owner.publish(db)
        saves += 1
    assert deleted == 64
    assert saves == 3
    restored = owner.decode_image(collection.documents[owner.key])
    try:
        assert restored.execute('SELECT * FROM seasons').fetchall() == db.execute('SELECT * FROM seasons').fetchall()
    finally:
        restored.close()
    assert owner.cleanup_parts()['deleted'] == 0
