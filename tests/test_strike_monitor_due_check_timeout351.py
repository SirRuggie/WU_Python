"""Due checks use small synthetic reads and retain observable failure semantics."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from extensions.commands import strikes
from utils.strike_tracking import StrikeTracking
from test_strike_monitor_fair_queue350 import (
    CLANS, GUILD, Collection, Cursor, install_scan, matches,
)


def project(row, fields):
    if fields is None:
        return deepcopy(row)
    included = {key for key, enabled in fields.items() if enabled}
    if not included:
        return {key: deepcopy(value) for key, value in row.items()
                if fields.get(key, True)}
    result = {key: deepcopy(row[key]) for key in included if key in row}
    if fields.get('_id', True) and '_id' in row:
        result['_id'] = row['_id']
    return result


class ProjectedCursor(Cursor):
    def __init__(self, owner, query, projection, rows):
        super().__init__(rows)
        self.owner = owner
        self.query = deepcopy(query)
        self.projection = deepcopy(projection)
        self.order = []
        self.maximum = None

    def sort(self, *args):
        self.order = args[0] if isinstance(args[0], list) else [args]
        return super().sort(*args)

    def limit(self, count):
        self.maximum = count
        return super().limit(count)

    async def to_list(self, length=None):
        rows = await super().to_list(length)
        if self.query.get('status') == 'observing':
            self.owner.materialized.extend(row['_id'] for row in rows)
        else:
            self.owner.newest_calls.append(
                (self.query, self.projection, self.order, self.maximum, length))
            assert self.maximum == length == 1
        return [project(row, self.projection) for row in rows]


class ProjectedSnapshots(Collection):
    """Enforce returned projection and the one-row history cursor limit."""
    def __init__(self, rows):
        super().__init__(rows)
        self.find_calls = []
        self.newest_calls = []
        self.materialized = []

    def find(self, query, projection=None):
        selected = [row for row in self.rows.values() if matches(row, query)]
        if query.get('status') == 'observing':
            self.find_calls.append((deepcopy(query), deepcopy(projection)))
        return ProjectedCursor(self, query, projection, selected)


def test_due_selection_projects_twenty_observations_without_loading_five_thousand_history_rows():
    async def run():
        now = datetime.now(timezone.utc)
        rows = []
        for index in range(5000):
            rows.append({
                '_id': f'history-{index}', 'guild_id': GUILD, 'clan_tag': CLANS[0],
                'end_time': now-timedelta(days=1, seconds=index),
                'status': 'finalized', 'war': {'members': ['unrelated']*50},
            })
        expected = []
        for index in range(20):
            ended = now-timedelta(hours=2, minutes=index)
            row = {
                '_id': f'observing-{index}', 'guild_id': GUILD, 'clan_tag': CLANS[index % 2],
                'end_time': ended, 'status': 'observing',
                'next_check_at': now-timedelta(seconds=1), 'seen_active': True,
                'war': {'state': 'warEnded', 'complete': True, 'end_time': ended},
                'unrelated_large_field': ['ignored']*50,
            }
            expected.append(row)
            rows.append(row)
        newest_end = now-timedelta(minutes=1)
        rows.append({'_id': 'latest-finalized', 'guild_id': GUILD, 'clan_tag': CLANS[0],
                     'end_time': newest_end, 'status': 'finalized', 'war': {'members': ['ignored']*50}})
        snapshots = ProjectedSnapshots(rows)
        start = time.perf_counter()
        result = await StrikeTracking(SimpleNamespace(strike_war_snapshots=snapshots)).due_selection(GUILD)
        elapsed = time.perf_counter()-start
        assert elapsed < 2
        assert snapshots.find_calls
        for query, fields in snapshots.find_calls:
            assert query['status'] == 'observing'
            assert fields and fields.get('clan_tag') and fields.get('end_time')
            assert fields.get('war') or any(key.startswith('war.') for key in fields)
            assert 'unrelated_large_field' not in fields
        assert set(snapshots.materialized) == {row['_id'] for row in expected}
        assert snapshots.newest_calls
        for query, fields, sort, maximum, length in snapshots.newest_calls:
            assert query['clan_tag'] in CLANS[:2]
            assert fields.get('end_time') and not fields.get('war')
            assert ('end_time', -1) in sort
            assert maximum == length == 1
        for clan in CLANS[:2]:
            assert result[clan]['due']
            pending = [row for row in expected if row['clan_tag'] == clan]
            pending.sort(key=lambda row: (row['war']['end_time'], row['_id']))
            assert [row['_id'] for row in result[clan]['pending']] == [row['_id'] for row in pending]
            assert all('unrelated_large_field' not in row for row in result[clan]['pending'])
        assert result[CLANS[0]]['newest']['end_time'] == newest_end
        assert result[CLANS[0]]['blocked'] is True
        assert result[CLANS[1]]['blocked'] is True
        return elapsed
    elapsed = asyncio.run(run())
    print(f'5000 history / 20 observing projected fixture seconds={elapsed:.6f}')


def test_due_check_between_clans_finalizes_b_while_a_has_backlog(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=20, seconds_per_old=70)
        successful = await strikes.scan_once(fixture.mongo, object(), fixture.client)
        b = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
             if row['clan_tag'] == CLANS[1] and row['status'] == 'finalized']
        assert b and CLANS[1] in successful
        a_old = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
                 if row['clan_tag'] == CLANS[0] and row['status'] == 'finalized']
        assert len(a_old) == 1
    asyncio.run(run())


@pytest.mark.parametrize('inner_error', [None, TimeoutError, RuntimeError])
def test_only_monitor_budget_timeout_shows_catchup_without_a_processing_failure(monkeypatch, inner_error):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=2)
        original = fixture.store.process_war.side_effect
        async def slow_or_failed(guild, final, **kwargs):
            if final['clan_tag'] == CLANS[0] and final['end_time'] < fixture.now-timedelta(minutes=5):
                if inner_error:
                    raise inner_error('secret upstream detail')
                await asyncio.Event().wait()
            return await original(guild, final, **kwargs)
        fixture.store.process_war.side_effect = slow_or_failed
        original_timeout = asyncio.timeout_at
        def short_budget(deadline):
            return original_timeout(asyncio.get_running_loop().time()+0.01)
        monkeypatch.setattr(asyncio, 'timeout_at', short_budget)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        row = fixture.mongo.strike_tracking.rows[fixture.tracking.key(GUILD, CLANS[0])]
        shown = (await fixture.tracking.rows(GUILD, [{'tag': CLANS[0]}]))[0]
        if inner_error is None:
            assert row['error'] != 'War processing failed'
            assert shown['error'] == 'Catching up: 2 older wars'
            assert await fixture.tracking.catching_up(GUILD, CLANS[0]) == 2
        else:
            assert row['error'] == 'War processing failed'
            assert shown['error'] == 'War processing failed'
        assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


@pytest.mark.parametrize('error_type', [TimeoutError, RuntimeError])
def test_due_check_failure_has_one_sanitized_elapsed_log(monkeypatch, caplog, error_type):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        calls = 0
        original = StrikeTracking.due_selection
        async def unavailable(self, guild, clan_tags=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise error_type('credential=do-not-log')
            return await original(self, guild, clan_tags)
        monkeypatch.setattr(StrikeTracking, 'due_selection', unavailable)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    records = [record.getMessage() for record in caplog.records
               if 'due' in record.getMessage().lower() and error_type.__name__ in record.getMessage()]
    assert len(records) == 1
    assert 'seconds=' in records[0]
    assert 'credential' not in records[0]


def test_due_selection_deadline_logs_elapsed_once_and_cancellation_propagates(monkeypatch, caplog):
    async def run():
        original_timeout = asyncio.timeout
        async def blocked(*_):
            await asyncio.Event().wait()
        owner = SimpleNamespace(due_selection=AsyncMock(side_effect=blocked))
        monkeypatch.setattr(asyncio, 'timeout', lambda _: original_timeout(0.01))
        assert await strikes._due_selection(owner) is None
        assert owner.due_selection.await_count == 1
        monkeypatch.setattr(asyncio, 'timeout', original_timeout)
        owner.due_selection = AsyncMock(side_effect=asyncio.CancelledError)
        with pytest.raises(asyncio.CancelledError):
            await strikes._due_selection(owner)
    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    records = [record.getMessage() for record in caplog.records if 'due check failed' in record.getMessage()]
    assert len(records) == 1 and 'TimeoutError' in records[0] and 'seconds=' in records[0]


def test_idle_loop_uses_the_same_timed_due_check_and_logs_failure_once(monkeypatch, caplog):
    async def run():
        calls = 0
        owner = SimpleNamespace(pending=AsyncMock(return_value=[]),
                                consume_retry=AsyncMock())
        async def selection(*_):
            nonlocal calls
            calls += 1
            raise RuntimeError('token=secret')
        owner.due_selection = AsyncMock(side_effect=selection)
        monkeypatch.setattr(strikes, 'StrikeTracking', lambda *_: owner)
        monkeypatch.setattr(strikes, 'scan_once', AsyncMock(return_value=set()))
        sleeps = 0
        async def stop_after_idle(_):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 2:
                raise asyncio.CancelledError
        monkeypatch.setattr(strikes.asyncio, 'sleep', stop_after_idle)
        with pytest.raises(asyncio.CancelledError):
            await strikes.loop(object(), object(), object())
        assert calls == 1
    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    records = [record.getMessage() for record in caplog.records if 'due check failed' in record.getMessage()]
    assert len(records) == 1 and 'RuntimeError' in records[0] and 'seconds=' in records[0]
    assert 'token=' not in records[0]


@pytest.mark.parametrize('from_idle', [False, True])
def test_due_processing_failure_after_selection_has_one_elapsed_log(monkeypatch, caplog, from_idle):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        owner = SimpleNamespace(
            pending=AsyncMock(return_value=[]),
            due_selection=AsyncMock(return_value={
                CLANS[1]: {'due': True, 'pending': [], 'newest': None, 'blocked': False}}),
            consume_retry=AsyncMock(),
        )
        original_scan = strikes.scan_once
        async def scan(*args, **kwargs):
            if kwargs.get('due_only'):
                raise RuntimeError('cookie=secret')
            if from_idle:
                return set()
            return await original_scan(*args, **kwargs)
        monkeypatch.setattr(strikes, 'scan_once', scan)
        if from_idle:
            monkeypatch.setattr(strikes, 'StrikeTracking', lambda *_: owner)
            sleeps = 0
            async def stop_after_idle(_):
                nonlocal sleeps
                sleeps += 1
                if sleeps == 2:
                    raise asyncio.CancelledError
            monkeypatch.setattr(strikes.asyncio, 'sleep', stop_after_idle)
            with pytest.raises(asyncio.CancelledError):
                await strikes.loop(fixture.mongo, object(), fixture.client)
        else:
            attempts = 0
            async def selection(self, *_):
                nonlocal attempts
                attempts += 1
                return await owner.due_selection() if attempts == 1 else {}
            monkeypatch.setattr(StrikeTracking, 'due_selection', selection)
            await strikes.scan_once(fixture.mongo, object(), fixture.client)
    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    records = [record.getMessage() for record in caplog.records if 'due check failed' in record.getMessage()]
    assert len(records) == 1 and 'RuntimeError' in records[0] and 'seconds=' in records[0]
    assert 'cookie=' not in records[0]


def test_catchup_selection_read_budget_timeout_keeps_progress_status(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=2)
        original_pending = StrikeTracking.pending_finals
        waited = 0
        async def slow_once(self, guild, clan):
            nonlocal waited
            if clan == CLANS[0]:
                waited += 1
                await asyncio.Event().wait()
            return await original_pending(self, guild, clan)
        monkeypatch.setattr(StrikeTracking, 'pending_finals', slow_once)
        original_timeout = asyncio.timeout_at
        monkeypatch.setattr(asyncio, 'timeout_at',
                            lambda _: original_timeout(asyncio.get_running_loop().time()+0.01))
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert waited == 1
        assert any(clan == CLANS[1] for clan, _, _ in fixture.calls)
        shown = (await fixture.tracking.rows(GUILD, [{'tag': CLANS[0]}]))[0]
        assert shown['error'] == 'Catching up: 2 older wars'
        assert not any(clan == CLANS[0] for clan, _, _ in fixture.calls)
    asyncio.run(run())


def test_requested_clan_without_observation_retains_newest_finalized_boundary():
    async def run():
        ended = datetime.now(timezone.utc)-timedelta(minutes=3)
        snapshots = ProjectedSnapshots([{
            '_id': 'retained-final', 'guild_id': GUILD, 'clan_tag': CLANS[0],
            'end_time': ended, 'status': 'finalized', 'war': {'members': ['private']*50},
        }])
        result = await StrikeTracking(SimpleNamespace(strike_war_snapshots=snapshots)).due_selection(
            GUILD, {CLANS[0]})
        assert result[CLANS[0]] == {
            'due': False, 'pending': [], 'newest': {'end_time': ended}, 'blocked': False}
        assert snapshots.materialized == []
        assert snapshots.newest_calls[0][1] == {'_id': 0, 'end_time': 1}
    asyncio.run(run())


def test_failed_newest_lookup_cancels_and_awaits_siblings():
    async def run():
        ended = datetime.now(timezone.utc)-timedelta(minutes=3)
        snapshots = ProjectedSnapshots([
            {'_id': str(index), 'guild_id': GUILD, 'clan_tag': clan,
             'end_time': ended, 'status': 'observing', 'seen_active': True,
             'war': {'state': 'warEnded', 'complete': True, 'end_time': ended}}
            for index, clan in enumerate(CLANS[:2])
        ])
        started = asyncio.Event()
        cancelled = []
        original_find = snapshots.find
        def newest(query, projection=None):
            cursor = original_find(query, projection)
            if query.get('status') == 'observing':
                return cursor
            async def read(length=None):
                assert cursor.maximum == length == 1
                assert cursor.order == [('end_time', -1)]
                if query['clan_tag'] == min(CLANS[:2]):
                    await started.wait()
                    raise RuntimeError('fixture read failed')
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.append(query['clan_tag'])
                    raise
            cursor.to_list = read
            return cursor
        snapshots.find = newest
        with pytest.raises(ExceptionGroup):
            await StrikeTracking(SimpleNamespace(strike_war_snapshots=snapshots)).due_selection(GUILD)
        assert len(cancelled) == 1
        assert not [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    asyncio.run(run())


def test_missing_current_pass_selection_after_budget_timeout_is_not_healthy(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=2)
        async def unavailable(*_):
            raise RuntimeError('fixture selection unavailable')
        monkeypatch.setattr(StrikeTracking, 'due_selection', unavailable)
        original_pending = StrikeTracking.pending_finals
        calls = 0
        async def stalled(self, guild, clan):
            nonlocal calls
            if clan == CLANS[0]:
                calls += 1
                await asyncio.Event().wait()
            return await original_pending(self, guild, clan)
        monkeypatch.setattr(StrikeTracking, 'pending_finals', stalled)
        original_timeout = asyncio.timeout_at
        monkeypatch.setattr(asyncio, 'timeout_at',
                            lambda _: original_timeout(asyncio.get_running_loop().time()+0.01))
        successful = await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert calls == 1 and CLANS[0] not in successful
        row = fixture.mongo.strike_tracking.rows[fixture.tracking.key(GUILD, CLANS[0])]
        assert row['last_scan_status'] == 'needs_review'
        assert row['error'] == 'War source unavailable'
        assert row['backlog_hold']
        assert not any(clan == CLANS[0] for clan, _, _ in fixture.calls)
    asyncio.run(run())
