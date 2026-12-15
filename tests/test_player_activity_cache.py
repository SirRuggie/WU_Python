"""Optional snapshots never turn missing activity into fresh or healthy data."""
import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from utils.player_activity_cache import ActivityPayload, ActivitySnapshots


def test_cold_concurrent_warm_stale_and_expired_snapshots():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0])
        release = asyncio.Event()
        async def load():
            await release.wait()
            return [{'tag': 'fixture', 'recent_wars': []}]
        loader = AsyncMock(side_effect=load)
        cold = await asyncio.gather(*(cache.get(123, loader) for _ in range(20)))
        assert all(row.rows is None and row.refreshing for row in cold)
        await asyncio.sleep(0)
        assert loader.await_count == 1
        release.set()
        await cache.entries[123].task
        warm = await cache.get(123, loader)
        assert warm.rows == [{'tag': 'fixture', 'recent_wars': []}]
        assert not warm.stale and not warm.refreshing
        warm.rows[0]['tag'] = 'caller mutation'
        assert (await cache.get(123, loader)).rows[0]['tag'] == 'fixture'
        now[0] += 30
        assert not (await cache.get(123, loader)).stale
        release.clear()
        now[0] += .01
        stale = await cache.get(123, loader)
        assert stale.rows and stale.stale and stale.checked_at and stale.refreshing
        now[0] += 570
        expired = await cache.get(123, loader)
        assert expired.rows is None and expired.checked_at is None
        await cache.close()
        assert not cache.entries
    asyncio.run(run())


def test_failure_retains_good_snapshot_and_logs_once_until_recovery():
    async def run():
        now = [1000.0]
        logger = Mock()
        cache = ActivitySnapshots(clock=lambda: now[0], logger=logger)
        good = AsyncMock(return_value=[{'tag': 'fixture'}])
        await cache.get(123, good, wait=.1)
        bad = AsyncMock(side_effect=TimeoutError('fixture'))
        now[0] += 31
        await cache.get(123, bad)
        await cache.entries[123].task
        for _ in range(5):
            assert (await cache.get(123, bad)).rows == [{'tag': 'fixture'}]
        assert bad.await_count == 1 and logger.warning.call_count == 1
        now[0] += 31
        await cache.get(123, bad)
        await cache.entries[123].task
        assert bad.await_count == 2 and logger.warning.call_count == 1
        now[0] += 540
        assert (await cache.get(123, bad)).rows is None
        await cache.close()
    asyncio.run(run())


def test_refresh_timeout_and_cleanup_drain_children_without_request_ownership():
    async def run():
        cancelled = asyncio.Event()
        started = asyncio.Event()
        async def load():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        cache = ActivitySnapshots(timeout=.01, logger=Mock())
        await cache.get(123, load)
        await cache.entries[123].task
        assert cancelled.is_set() and cache.entries[123].rows is None
        cancelled.clear()
        started.clear()
        cache = ActivitySnapshots(timeout=10)
        request = asyncio.create_task(cache.get(123, load, wait=10))
        await started.wait()
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        await cache.close()
        assert cancelled.is_set()
        with pytest.raises(RuntimeError):
            await cache.get(123, load)
        assert not [task for task in asyncio.all_tasks() if task is not asyncio.current_task() and not task.done()]
    asyncio.run(run())



def test_observation_reads_reuse_one_load_for_four_minutes_then_refresh_once():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0])
        payload = ActivityPayload([{'tag': 'fixture'}], [{'kind': 'exempt'}])
        release = asyncio.Event()

        async def load():
            await release.wait()
            return payload

        loader = AsyncMock(side_effect=load)
        release.set()
        await cache.get(123, loader, wait=.1, require_observations=True)
        for elapsed in range(24, 241, 24):
            now[0] = 1000 + elapsed
            result = await cache.get(123, loader, require_observations=True)
            assert result.rows == payload.rows
            assert result.observations == payload.observations
            assert not result.refreshing
        assert loader.await_count == 1

        release.clear()
        now[0] = 1301
        stale = await cache.get(123, loader, wait=10, require_observations=True)
        task = cache.entries[123].task
        assert stale.rows == payload.rows and stale.observations == payload.observations
        assert stale.refreshing
        again = await cache.get(123, loader, require_observations=True)
        assert again.refreshing and cache.entries[123].task is task
        await asyncio.sleep(0)
        assert loader.await_count == 2
        stale.observations[0]['kind'] = 'caller mutation'
        assert (await cache.get(123, loader, require_observations=True)).observations == payload.observations

        now[0] = 1601
        expired = await cache.get(123, loader, require_observations=True)
        assert expired.rows is None and expired.observations is None
        assert expired.checked_at is None and expired.observations_checked_at is None
        assert expired.refreshing and cache.entries[123].task is task
        await cache.close()
    asyncio.run(run())


def test_observation_lifetime_starts_when_read_starts_and_rows_keep_their_own_limit():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0])

        async def initial():
            now[0] = 1020
            return ActivityPayload([{'tag': 'fixture'}], [{'kind': 'exempt'}])

        await cache.get(123, initial, wait=.1, require_observations=True)
        release = asyncio.Event()

        async def refresh():
            await release.wait()
            return ActivityPayload([], [])

        now[0] = 1300
        boundary = await cache.get(123, refresh, require_observations=True)
        assert boundary.observations and not boundary.refreshing
        now[0] = 1300.01
        stale = await cache.get(123, refresh, require_observations=True)
        assert stale.observations and stale.refreshing
        now[0] = 1600
        assert (await cache.get(123, refresh, require_observations=True)).observations
        now[0] = 1600.01
        expired = await cache.get(123, refresh, require_observations=True)
        assert expired.observations is None
        assert expired.rows == [{'tag': 'fixture'}]
        now[0] = 1620.01
        assert (await cache.get(123, refresh, require_observations=True)).rows is None
        await cache.close()
    asyncio.run(run())


def test_missing_observations_start_refresh_even_when_rows_are_fresh():
    async def run():
        cache = ActivitySnapshots()
        await cache.get(123, AsyncMock(return_value=[{'tag': 'fixture'}]), wait=.1)
        release = asyncio.Event()

        async def load():
            await release.wait()
            return ActivityPayload([{'tag': 'fixture'}], [{'kind': 'exempt'}])

        loader = AsyncMock(side_effect=load)
        result = await cache.get(123, loader, require_observations=True)
        assert result.rows and result.observations is None and result.refreshing
        task = cache.entries[123].task
        second = await cache.get(123, loader, require_observations=True)
        assert second.refreshing and cache.entries[123].task is task
        await asyncio.sleep(0)
        assert loader.await_count == 1
        release.set()
        await task
        assert (await cache.get(123, loader, require_observations=True)).observations == [{'kind': 'exempt'}]
        await cache.close()
    asyncio.run(run())


def test_missing_rows_refresh_even_when_observations_are_still_usable():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0])
        await cache.get(123, AsyncMock(return_value=ActivityPayload([], [])),
                        wait=.1, require_observations=True)
        cache.entries[123].rows = None
        release = asyncio.Event()

        async def load():
            await release.wait()
            return ActivityPayload([], [])

        loader = AsyncMock(side_effect=load)
        result = await cache.get(123, loader, require_observations=True)
        assert result.rows is None and result.observations == [] and result.refreshing
        await asyncio.sleep(0)
        assert loader.await_count == 1
        await cache.close()
    asyncio.run(run())


def test_failed_observation_refresh_preserves_data_and_respects_cooldown_until_expiry():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0], logger=Mock())
        payload = ActivityPayload([{'tag': 'fixture'}], [{'kind': 'exempt'}])
        await cache.get(123, AsyncMock(return_value=payload), wait=.1, require_observations=True)
        bad = AsyncMock(side_effect=TimeoutError('fixture'))
        now[0] = 1301
        stale = await cache.get(123, bad, require_observations=True)
        assert stale.rows and stale.observations and stale.refreshing
        await cache.entries[123].task
        for elapsed in (0, 10, 29.99):
            now[0] = 1301 + elapsed
            result = await cache.get(123, bad, require_observations=True)
            assert result.rows and result.observations
            assert not result.refreshing
        assert bad.await_count == 1
        now[0] = 1331
        await cache.get(123, bad, require_observations=True)
        await cache.entries[123].task
        assert bad.await_count == 2
        now[0] = 1600
        assert (await cache.get(123, bad, require_observations=True)).observations
        await cache.entries[123].task
        now[0] = 1600.01
        result = await cache.get(123, bad, require_observations=True)
        assert result.observations is None and not result.refreshing
        assert bad.await_count == 3
        await cache.close()
    asyncio.run(run())


def test_write_invalidation_fences_a_refresh_that_finishes_after_cancellation():
    async def run():
        now = [1000.0]
        cache = ActivitySnapshots(clock=lambda: now[0])
        old = ActivityPayload([{'tag': 'fixture'}], [{'kind': 'old'}])
        await cache.get(123, AsyncMock(return_value=old), wait=.1, require_observations=True)
        entered, ignored, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def stubborn():
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                ignored.set()
                await finish.wait()
                return old

        now[0] = 1301
        await cache.get(123, stubborn, require_observations=True)
        task = cache.entries[123].task
        await entered.wait()
        cache.invalidate_observations(123)
        await ignored.wait()
        pending = await cache.get(123, stubborn, require_observations=True)
        assert pending.observations is None and pending.observations_checked_at is None
        assert pending.refreshing and cache.entries[123].task is task
        finish.set()
        await task
        assert cache.entries[123].observations is None
        current = AsyncMock(return_value=ActivityPayload([{'tag': 'fixture'}], [{'kind': 'current'}]))
        refreshing = await cache.get(123, current, require_observations=True)
        assert refreshing.observations is None and refreshing.refreshing
        await cache.entries[123].task
        assert (await cache.get(123, current, require_observations=True)).observations == [{'kind': 'current'}]
        await cache.close()
    asyncio.run(run())
