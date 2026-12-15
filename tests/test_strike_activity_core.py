"""159 core failures must remain errors; optional clan names never hide rows."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pymongo.errors import NetworkTimeout
from utils.strike_store import StrikeService
from utils.player_activity_overview import family_activity_rows, activity_view_context
from datetime import datetime, timezone


def fixture(profile_error=False, count_error=False, clan_error=False, header_error=False, gate=None):
    async def read(label, value, fail):
        if gate:
            await gate(label)
        if fail:
            raise NetworkTimeout('isolated '+label)
        return value
    profiles = [{'player_tag': '#PYY', 'current_clan_tag': '#2UVGQU9', 'player_name': 'Known'}]
    counts = [{'_id': '#PYY', 'active_strikes': 3, 'total_strikes': 5,
               'new_this_week': 1, 'replacement_active': 3, 'invalid': 0}]
    db = SimpleNamespace(
        player_activity=SimpleNamespace(find=Mock(return_value=SimpleNamespace(to_list=lambda **kw: read('headers', [], header_error)))),
        strike_profiles=SimpleNamespace(find=Mock(return_value=SimpleNamespace(to_list=lambda **kw: read('profiles', profiles, profile_error)))),
        strike_records=SimpleNamespace(aggregate=AsyncMock(return_value=SimpleNamespace(to_list=lambda **kw: read('counts', counts, count_error)))),
        clans=SimpleNamespace(find=Mock(return_value=SimpleNamespace(to_list=lambda **kw: read('clans', [{'tag': '#2UVGQU9', 'name': 'Family'}], clan_error)))))
    ledger = StrikeService(db)
    ledger.settings = lambda guild: read('settings', {'strike_limit': 4}, False)
    return ledger


@pytest.mark.parametrize('field', ['profiles', 'counts', 'headers'])
def test_missing_core_read_is_an_error_not_zero_counts(field):
    async def run():
        ledger = fixture(profile_error=field == 'profiles', count_error=field == 'counts', header_error=field == 'headers')
        with pytest.raises(NetworkTimeout):
            await ledger.activity_core(123)
        assert not [task for task in asyncio.all_tasks() if task is not asyncio.current_task() and not task.done()]
    asyncio.run(run())


def test_plain_header_timeout_maps_to_the_core_service_unavailable_error():
    async def run():
        from aiohttp import web
        from cwl_web.server_management import mongo
        ledger = fixture()
        ledger.mongo.player_activity.find.return_value.to_list = AsyncMock(side_effect=TimeoutError('fixture'))
        with pytest.raises(NetworkTimeout, match='scope read timed out'):
            await ledger.activity_core(123)
        request = SimpleNamespace(app={'server_management_mongo': ledger.mongo})
        with pytest.raises(web.HTTPServiceUnavailable) as caught:
            async with mongo(request):
                await ledger.activity_core(123)
        assert caught.value.status == 503
        assert isinstance(caught.value.__cause__, NetworkTimeout)
    asyncio.run(run())


def test_clan_failure_fails_closed_instead_of_expanding_stored_profile_scope():
    async def run():
        with pytest.raises(NetworkTimeout, match='Family clans could not be checked'):
            await fixture(clan_error=True).activity_core(123)
    asyncio.run(run())


def test_core_clan_projection_includes_type_so_fwa_can_be_told_apart():
    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        projection = ledger.mongo.clans.find.call_args.args[1]
        assert projection['type'] == 1
    asyncio.run(run())


def test_independent_core_reads_start_together_and_cancel_without_orphans():
    async def run():
        started = set()
        ready, release = asyncio.Event(), asyncio.Event()
        async def gate(label):
            started.add(label)
            if len(started) == 5:
                ready.set()
            await release.wait()
        task = asyncio.create_task(fixture(gate=gate).activity_core(123))
        await asyncio.wait_for(ready.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert started == {'profiles', 'counts', 'settings', 'clans', 'headers'}
        assert not [item for item in asyncio.all_tasks() if item is not asyncio.current_task() and not item.done()]
    asyncio.run(run())


def test_family_departure_filter_matches_mongo_date_type_comparison():
    async def run():
        core = await fixture().activity_core(123)
        now = datetime.now(timezone.utc)
        base = {'current_clan_tag': None, 'departed_clan_tag': '#2UVGQU9'}
        core['profiles'] = [dict(base, player_tag='#PYY', departed_last_seen_at=now),
                            dict(base, player_tag='#QYY', departed_last_seen_at=now.isoformat())]
        selected = activity_view_context(core, [], [], now=now)
        assert [row['player_tag'] for row in selected['profiles']] == ['#PYY']
    asyncio.run(run())


def test_cold_account_set_only_adds_rows_when_activity_fills_and_counts_stay_equal():
    async def run():
        from datetime import timedelta
        from copy import deepcopy
        core = await fixture().activity_core(123)
        now = datetime.now(timezone.utc)
        family = '#2UVGQU9'
        core['profiles'] += [
            {'player_tag': '#QYY', 'current_clan_tag': '#OUT'},
            {'player_tag': '#RYY', 'departed_clan_tag': family, 'departed_last_seen_at': now-timedelta(days=2)},
            {'player_tag': '#UYY', 'departed_clan_tag': family, 'departed_last_seen_at': now-timedelta(days=100)},
        ]
        for player in ('#QYY', '#RYY', '#UYY', '#VYY'):
            core['record_totals'][player] = {'active_strikes': 2, 'total_strikes': 5, 'new_this_week': False}
        # Fresh headers exclude the contradictory family profile from cold,
        # matching the exact955 filled visibility rather than overriding it.
        activity = [{'tag': '#PYY', 'current_clan_tag': '#OUT'},
                    {'tag': '#QYY', 'current_clan_tag': family},
                    {'tag': '#VYY', 'current_clan_tag': family}]
        core['activity_headers'] = deepcopy(activity)
        before = deepcopy(core)
        cold = {row['player_tag']: row for row in family_activity_rows([], **activity_view_context(core, None, None, now=now), now=now)}
        filled = {row['player_tag']: row for row in family_activity_rows(activity, **activity_view_context(core, activity, [], now=now), now=now)}
        assert set(cold) == {'#RYY'}
        assert '#PYY' not in filled
        assert set(cold) <= set(filled)
        assert {'#QYY', '#VYY'} <= set(filled)
        assert '#UYY' not in cold
        for player in cold:
            assert cold[player]['active_strikes'] == filled[player]['active_strikes']
            assert cold[player]['total_strikes'] == filled[player]['total_strikes']
        assert core == before
    asyncio.run(run())


def test_historical_clan_types_survive_awaiting_archived_removed_without_becoming_choices():
    from utils.clan_directory import AWAITING
    async def run():
        ledger = fixture()
        metadata = [{'tag': '#ACTIVE', 'type': 'FWA'},
                    {'tag': '#WAIT', 'type': AWAITING},
                    {'tag': '#ARCHIVED', 'type': 'FWA', 'archived': True},
                    {'tag': '#REMOVED', 'type': 'CWL', 'removed': True}]
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(return_value=metadata)
        core = await ledger.activity_core(123)
        assert core['all_clan_types'] == {row['tag']: row['type'] for row in metadata}
        assert [row['tag'] for row in core['clans']] == ['#ACTIVE']
        assert ledger.mongo.clans.find.call_args.args[0] == {}
    asyncio.run(run())


def test_clan_timeout_reuses_recent_rows_across_service_instances(monkeypatch):
    import utils.strike_store as store
    clock = [1000.0]
    monkeypatch.setattr(store, 'monotonic', lambda: clock[0])

    async def run():
        first = fixture()
        initial = await first.activity_core(123)
        clock[0] += 180
        first.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('slow clans'))
        second = StrikeService(first.mongo)
        second.settings = AsyncMock(return_value={'strike_limit': 5})
        first.mongo.strike_profiles.find.return_value.to_list = AsyncMock(return_value=[
            {'player_tag': '#PYY', 'current_clan_tag': '#2UVGQU9', 'player_name': 'Updated'}])
        first.mongo.strike_records.aggregate.return_value.to_list = AsyncMock(return_value=[
            {'_id': '#PYY', 'active_strikes': 4, 'total_strikes': 6,
             'new_this_week': 1, 'replacement_active': 4, 'invalid': 0}])
        result = await second.activity_core(123)
        assert result['clans'] == initial['clans']
        assert result['clans'][0]['name'] == 'Family'
        assert result['clan_warning'] is False
        assert result['profiles'][0]['player_name'] == 'Updated'
        assert result['record_totals']['#PYY']['active_strikes'] == 4
        assert result['record_totals']['#PYY']['total_strikes'] == 6
        assert result['strike_limit'] == 5
        assert first.mongo.strike_profiles.find.call_count == 2
        assert first.mongo.strike_records.aggregate.await_count == 2
        second.settings.assert_awaited_once_with(123)
        assert first.mongo.player_activity.find.call_count == 2
    asyncio.run(run())


def test_clan_read_real_timeout_uses_recent_rows_and_drains_reader(monkeypatch):
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    async def run():
        ledger = fixture()
        initial = await ledger.activity_core(123)
        cancelled = asyncio.Event()

        async def slow_read(**kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        ledger.mongo.clans.find.return_value.to_list = slow_read
        result = await ledger.activity_core(123)
        assert result['clans'] == initial['clans']
        assert result['clan_warning'] is False
        assert cancelled.is_set()
        assert not [task for task in asyncio.all_tasks()
                    if task is not asyncio.current_task() and not task.done()]
    asyncio.run(run())


@pytest.mark.parametrize('age, usable', [(600, True), (601, False)])
def test_clan_fallback_expires_ten_minutes_after_the_successful_read(monkeypatch, age, usable):
    import utils.strike_store as store
    clock = [1000.0]
    monkeypatch.setattr(store, 'monotonic', lambda: clock[0])

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        clock[0] += age
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=TimeoutError('clans'))
        if usable:
            assert (await ledger.activity_core(123))['clans'][0]['name'] == 'Family'
        else:
            with pytest.raises(NetworkTimeout, match='Family clans could not be checked'):
                await ledger.activity_core(123)
    asyncio.run(run())


def test_fallback_does_not_extend_clan_cache_lifetime(monkeypatch):
    import utils.strike_store as store
    clock = [1000.0]
    monkeypatch.setattr(store, 'monotonic', lambda: clock[0])

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        clock[0] += 590
        assert (await ledger.activity_core(123))['clans'][0]['name'] == 'Family'
        clock[0] += 11
        with pytest.raises(NetworkTimeout, match='Family clans could not be checked'):
            await ledger.activity_core(123)
    asyncio.run(run())


@pytest.mark.parametrize('different', ['pool', 'guild'])
def test_clan_cache_never_crosses_pool_or_guild(monkeypatch, different):
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        if different == 'pool':
            other = fixture(clan_error=True)
            guild = 123
        else:
            other = ledger
            guild = 456
            other.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        with pytest.raises(NetworkTimeout, match='Family clans could not be checked'):
            await other.activity_core(guild)
    asyncio.run(run())


def test_cached_clan_rows_are_copied_and_fresh_reads_replace_them(monkeypatch):
    import utils.strike_store as store
    clock = [1000.0]
    monkeypatch.setattr(store, 'monotonic', lambda: clock[0])

    async def run():
        ledger = fixture()
        raw = [{'tag': '#2UVGQU9', 'name': 'Original', 'type': 'FWA', 'nested': {'kept': True}}]
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(return_value=raw)
        first = await ledger.activity_core(123)
        raw[0]['name'] = 'Changed outside cache'
        first['clans'][0]['name'] = 'Changed response'
        first['clans'][0]['nested']['kept'] = False
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        cached = await ledger.activity_core(123)
        assert cached['clans'][0]['name'] == 'Original'
        assert cached['clans'][0]['nested']['kept'] is True
        clock[0] += 500
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(return_value=[
            {'tag': '#2UVGQU9', 'name': 'Latest', 'type': 'CWL'}])
        assert (await ledger.activity_core(123))['clans'][0]['name'] == 'Latest'
        clock[0] += 500
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        assert (await ledger.activity_core(123))['clans'][0]['name'] == 'Latest'
    asyncio.run(run())


def test_successful_empty_clan_list_replaces_cached_membership(monkeypatch):
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(return_value=[])
        assert (await ledger.activity_core(123))['clans'] == []
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        empty = await ledger.activity_core(123)
        assert empty['clans'] == []
        assert empty['all_clan_types'] == {}
    asyncio.run(run())


@pytest.mark.parametrize('field', ['profiles', 'counts', 'settings', 'headers'])
def test_clan_fallback_preserves_fresh_core_failure(monkeypatch, field):
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=NetworkTimeout('clans'))
        error = NetworkTimeout('fresh ' + field)
        if field == 'profiles':
            ledger.mongo.strike_profiles.find.return_value.to_list = AsyncMock(side_effect=error)
        elif field == 'counts':
            ledger.mongo.strike_records.aggregate.side_effect = error
        elif field == 'settings':
            ledger.settings = AsyncMock(side_effect=error)
        else:
            ledger.mongo.player_activity.find.return_value.to_list = AsyncMock(side_effect=error)
        with pytest.raises(NetworkTimeout, match='fresh ' + field):
            await ledger.activity_core(123)
    asyncio.run(run())


def test_unexpected_clan_reader_error_is_not_hidden_by_cached_metadata(monkeypatch):
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    async def run():
        ledger = fixture()
        await ledger.activity_core(123)
        ledger.mongo.clans.find.return_value.to_list = AsyncMock(side_effect=ValueError('bad fixture reader'))
        with pytest.raises(ValueError, match='bad fixture reader'):
            await ledger.activity_core(123)
    asyncio.run(run())


def test_clan_cache_does_not_keep_a_discarded_pool_alive(monkeypatch):
    import gc
    import weakref
    import utils.strike_store as store
    monkeypatch.setattr(store, 'monotonic', lambda: 1000.0)

    class Pool:
        pass

    async def run():
        ledger = fixture()
        pool = Pool()
        pool.__dict__.update(vars(ledger.mongo))
        ledger.mongo = pool
        reference = weakref.ref(pool)
        await ledger.activity_core(123)
        del ledger
        del pool
        gc.collect()
        assert reference() is None
    asyncio.run(run())
