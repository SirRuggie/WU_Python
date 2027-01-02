"""Projected reads and bounded cached hosts use both actual recovery formats."""
import asyncio
import base64
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace

from bson.int64 import Int64
import pytest

from utils import cwl_dashboard_state as state

HEAD_ID = 'warriors-united-dashboard'
PROJECTION = {'_id': 1, 'revision': 1, 'owner': 1, 'lease_until': 1, 'format': 1}


def image(image_format, revision=17, *, version='before'):
    fixture = json.loads((Path(__file__).parent / 'fixtures/dashboard-hosting420b.json').read_text())
    assert fixture['held_head'] == '5120ec0faaacad867798870e2f12d1c957874e23'
    saved = fixture[version]
    document = deepcopy(saved['inline' if image_format == 1 else 'manifest'])
    if image_format == 1:
        document['payload'] = base64.b64decode(document['payload'])
    parts = deepcopy(saved['parts'])
    for part in parts.values():
        part['payload'] = base64.b64decode(part['payload'])
    document.update(_id=HEAD_ID, revision=revision, owner='fixture',
                    lease_until=state.utcnow() + timedelta(minutes=2))
    return document, parts


class Collection:
    def __init__(self, document, parts, replacement=None):
        self.document = deepcopy(document)
        self.parts = deepcopy(parts)
        self.replacement = replacement
        self.small_reads = self.image_reads = self.part_reads = 0
        self.cursors = []
        self.fail_small = self.fail_image = False

    def with_options(self, **kwargs):
        return self

    async def find_one(self, query, projection=None):
        assert query == {'_id': HEAD_ID}
        if projection is not None:
            assert projection == PROJECTION
            self.small_reads += 1
            if self.fail_small:
                raise RuntimeError('Synthetic unavailable metadata')
            result = {k: deepcopy(v) for k, v in self.document.items() if projection.get(k)}
            if self.replacement is not None:
                self.document, parts = deepcopy(self.replacement)
                self.parts.update(parts)
                self.replacement = None
            return result
        self.image_reads += 1
        if self.fail_image:
            raise RuntimeError('Synthetic unavailable image')
        return deepcopy(self.document)

    def find(self, query):
        self.part_reads += 1
        rows = [deepcopy(self.parts[key]) for key in query['_id']['$in'] if key in self.parts]
        cursor = SimpleNamespace(closed=False)
        async def to_list(length):
            return rows[:length]
        async def close():
            cursor.closed = True
        cursor.to_list, cursor.close = to_list, close
        self.cursors.append(cursor)
        return cursor


def mongo(collection):
    return SimpleNamespace(cwl_dashboard_state=collection)


@pytest.mark.parametrize('image_format', [1, 2])
def test_actual_inline_and_held_manifest_images_return_bound_metadata(image_format):
    async def run():
        collection = Collection(*image(image_format, Int64(17)))
        metadata = await state.read_dashboard_snapshot_metadata(mongo(collection))
        assert metadata['revision'] == 17 and type(metadata['revision']) is int
        assert set(metadata) == {'revision', 'owner', 'lease_until', 'format'}
        result = await state.read_lazy_hosting_snapshot(mongo(collection))
        assert result['clans'] == [{'tag': '#P2Y', 'name': 'Synthetic Lazy host'}]
        assert result['snapshot_revision'] == 17 and result['snapshot_owner'] == 'fixture'
        assert result['snapshot_lease_until'] == metadata['lease_until']
        legacy = await state.read_lazy_hosting_clans(mongo(collection))
        assert legacy == {k: v for k, v in result.items() if not k.startswith('snapshot_')}
        assert collection.small_reads == 1 and collection.image_reads == 2
        assert collection.part_reads == (2 if image_format == 2 else 0)
        assert all(cursor.closed for cursor in collection.cursors)
    asyncio.run(run())


@pytest.mark.parametrize('before,after', [(1, 1), (1, 2), (2, 1), (2, 2)])
def test_cache_uses_the_decoded_image_revision_after_small_read_race(before, after):
    async def run():
        collection = Collection(*image(before), replacement=image(after, 18, version='after'))
        cache = state.LazyHostingSnapshotCache()
        result = await cache.read(mongo(collection), cycle='2027-01', season_id=2)
        assert result['snapshot_revision'] == 18
        assert result['clans'][0]['tag'] == '#P2L'
        assert not result['snapshot_stale']
        assert (await cache.read(mongo(collection)))['snapshot_revision'] == 18
        assert collection.small_reads == 2 and collection.image_reads == 1
    asyncio.run(run())


@pytest.mark.parametrize('image_format', [1, 2])
def test_sixty_checks_nine_send_checks_and_one_save_reload_only_changed_image(image_format):
    async def run():
        collection = Collection(*image(image_format))
        cache = state.LazyHostingSnapshotCache()
        for _ in range(60 + 9):
            result = await cache.read(mongo(collection))
            assert not result['snapshot_stale']
        assert collection.small_reads == 69 and collection.image_reads == 1
        collection.document, new_parts = image(image_format, 18, version='after')
        collection.parts.update(new_parts)
        assert (await cache.read(mongo(collection)))['clans'][0]['tag'] == '#P2L'
        assert collection.image_reads == 2
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['lease', 'metadata', 'new-image'])
def test_fallback_expires_six_hours_after_decode_even_with_future_lease(failure):
    async def run():
        clock = [0.0]
        collection = Collection(*image(1))
        cache = state.LazyHostingSnapshotCache(clock=lambda: clock[0])
        await cache.read(mongo(collection))
        if failure == 'lease':
            collection.document['lease_until'] = state.utcnow() - timedelta(minutes=10)
        elif failure == 'metadata':
            collection.fail_small = True
        else:
            collection.document['revision'] = 18
            collection.document['lease_until'] = state.utcnow() + timedelta(days=999)
            collection.fail_image = True
        clock[0] = 60 * 60
        result = await cache.read(mongo(collection))
        assert result['snapshot_stale']
        assert result['snapshot_stale_reason'] == ('lease_expired' if failure == 'lease' else 'read_failed')
        clock[0] = 6 * 60 * 60
        assert (await cache.read(mongo(collection)))['snapshot_stale']
        clock[0] += .001
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection))
    asyncio.run(run())


@pytest.mark.parametrize('constraint', [{'cycle': '2027-02'}, {'season_id': 3}])
def test_known_other_month_or_season_never_falls_back_to_old_hosts(constraint):
    async def run():
        collection = Collection(*image(1))
        cache = state.LazyHostingSnapshotCache()
        await cache.read(mongo(collection))
        collection.fail_small = True
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection), **constraint)
        collection.fail_small = False
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection), **constraint)
        collection.fail_small = True
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection))
    asyncio.run(run())


def test_restart_has_no_fallback_and_callers_cannot_mutate_retained_rows():
    async def run():
        collection = Collection(*image(1))
        cache = state.LazyHostingSnapshotCache()
        result = await cache.read(mongo(collection))
        result['clans'].clear()
        assert len((await cache.read(mongo(collection)))['clans']) == 1
        collection.fail_small = True
        with pytest.raises(state.DashboardDurabilityError):
            await state.LazyHostingSnapshotCache().read(mongo(collection))
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('revision', True), ('revision', -1), ('owner', ''),
                                         ('lease_until', 'tomorrow'), ('format', True), ('format', 3)])
def test_invalid_small_metadata_fails_closed_without_image_read(field, value):
    async def run():
        collection = Collection(*image(1))
        collection.document[field] = value
        with pytest.raises(state.DashboardDurabilityError):
            await state.read_dashboard_snapshot_metadata(mongo(collection))
        assert collection.image_reads == 0
    asyncio.run(run())


def test_missing_parts_reread_binds_replacement_head_revision():
    async def run():
        first, parts = image(2)
        replacement = image(1, 19, version='after')
        collection = Collection(first, parts)
        collection.parts.clear()
        original = collection.find_one
        async def changing_head(query, projection=None):
            result = await original(query, projection)
            if projection is None and collection.image_reads == 1:
                collection.document = deepcopy(replacement[0])
            return result
        collection.find_one = changing_head
        result = await state.LazyHostingSnapshotCache().read(mongo(collection))
        assert result['snapshot_revision'] == 19
        assert result['clans'][0]['tag'] == '#P2L'
        assert collection.small_reads == 1 and collection.image_reads == 2
        assert collection.part_reads == 1 and collection.cursors[0].closed
    asyncio.run(run())


def test_simultaneous_checks_decode_once_and_a_new_cache_cannot_use_expired_lease():
    async def run():
        collection = Collection(*image(2))
        cache = state.LazyHostingSnapshotCache()
        results = await asyncio.gather(*(cache.read(mongo(collection)) for _ in range(9)))
        assert len(results) == 9 and collection.small_reads == 9
        assert collection.image_reads == 1 and collection.part_reads == 1
        collection.document['lease_until'] = state.utcnow() - timedelta(seconds=1)
        with pytest.raises(state.DashboardDurabilityError):
            await state.LazyHostingSnapshotCache().read(mongo(collection))
    asyncio.run(run())


def test_monotonic_clock_regression_invalidates_fallback():
    async def run():
        clock = [100.0]
        collection = Collection(*image(1))
        cache = state.LazyHostingSnapshotCache(clock=lambda: clock[0])
        await cache.read(mongo(collection))
        clock[0] = 99.0
        collection.fail_small = True
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection))
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['lease', 'metadata', 'new-image'])
def test_healthy_unchanged_revision_past_six_hours_cannot_extend_stale_fallback(failure):
    async def run():
        clock = [0.0]
        collection = Collection(*image(1))
        cache = state.LazyHostingSnapshotCache(clock=lambda: clock[0])
        await cache.read(mongo(collection))
        for hour in range(1, 7):
            clock[0] = hour * 60 * 60
            await cache.read(mongo(collection))
        assert collection.image_reads == 1
        clock[0] = 7 * 60 * 60
        assert not (await cache.read(mongo(collection)))['snapshot_stale']
        assert collection.image_reads == 1
        if failure == 'lease':
            collection.document['lease_until'] = state.utcnow() - timedelta(seconds=1)
        elif failure == 'metadata':
            collection.fail_small = True
        else:
            collection.document['revision'] = 18
            collection.fail_image = True
        with pytest.raises(state.DashboardDurabilityError):
            await cache.read(mongo(collection))
        assert collection.image_reads == (2 if failure == 'new-image' else 1)
    asyncio.run(run())
