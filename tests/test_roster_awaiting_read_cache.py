"""A slow optional directory read preserves placements; write guards stay fresh."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cwl_web import app as api
from cwl_web.providers import ProviderUnavailable


def request(provider):
    return SimpleNamespace(app={'providers': SimpleNamespace(family_clans=provider)})


def test_cold_slow_directory_does_not_exclude_every_host_and_completes_in_background():
    async def scenario():
        release = asyncio.Event()
        async def slow():
            await release.wait()
            return {'clans': [{'tag': '#P2Y', 'type': 'Awaiting'}, {'tag': '#Q2Y', 'type': 'FWA'}]}
        provider = AsyncMock(side_effect=slow)
        req = request(provider)
        tags, stale = await asyncio.wait_for(api._roster_awaiting_hosts(req), .75)
        assert tags == set() and stale
        job = req.app['roster_awaiting_job']
        assert not job.done() and not job.cancelled()
        # The soft first-load budget never cancels the longer provider read.
        release.set()
        await job
        assert await api._roster_awaiting_hosts(req) == ({'#P2Y'}, False)
        provider.assert_awaited_once()
    asyncio.run(scenario())


def test_cached_active_hosts_remain_available_and_known_awaiting_host_stays_excluded_on_failure():
    async def scenario():
        provider = AsyncMock(side_effect=ProviderUnavailable('fixture outage'))
        req = request(provider)
        req.app['roster_awaiting_snapshot'] = (0, frozenset({'#P2Y'}))
        assert await api._roster_awaiting_hosts(req) == ({'#P2Y'}, True)
        # Retry backoff deduplicates failed reads, preserving the last good set.
        assert await api._roster_awaiting_hosts(req) == ({'#P2Y'}, True)
        provider.assert_awaited_once()
        assert req.app['roster_awaiting_snapshot'][1] == frozenset({'#P2Y'})
        assert '#Q2Y' not in req.app['roster_awaiting_snapshot'][1]
    asyncio.run(scenario())


def test_slow_refresh_preserves_known_exclusions_then_observes_return_to_active():
    async def scenario():
        release = asyncio.Event()
        async def slow():
            await release.wait()
            return {'clans': [{'tag': '#P2Y', 'type': 'FWA'}]}
        req = request(AsyncMock(side_effect=slow))
        req.app['roster_awaiting_snapshot'] = (0, frozenset({'#P2Y'}))
        assert await api._roster_awaiting_hosts(req) == ({'#P2Y'}, True)
        job = req.app['roster_awaiting_job']
        release.set()
        await job
        assert await api._roster_awaiting_hosts(req) == (set(), False)
    asyncio.run(scenario())


def test_fresh_write_guard_never_uses_cached_display_eligibility_or_outage_fallback():
    async def scenario():
        provider = AsyncMock(return_value={'clans': [{'tag': '#P2Y', 'type': 'Awaiting'}]})
        req = request(provider)
        req.app['roster_awaiting_snapshot'] = (float('inf'), frozenset())
        assert await api._roster_awaiting_hosts(req) == (set(), False)
        provider.assert_not_awaited()
        assert await api._awaiting_destination(req, '#P2Y')
        provider.assert_awaited_once()
        provider.side_effect = ProviderUnavailable('fixture outage')
        with pytest.raises(ProviderUnavailable):
            await api._awaiting_destination(req, '#Q2Y')
    asyncio.run(scenario())


def test_roster_cache_job_has_owned_cleanup():
    async def scenario():
        release = asyncio.Event()
        async def slow():
            await release.wait()
            return {'clans': []}
        req = request(AsyncMock(side_effect=slow))
        lifecycle = api._roster_awaiting_lifecycle(req.app)
        await anext(lifecycle)
        await api._roster_awaiting_hosts(req)
        job = req.app['roster_awaiting_job']
        with pytest.raises(StopAsyncIteration):
            await anext(lifecycle)
        assert job.done() and job.cancelled()
        assert req.app['roster_awaiting_job'] is None
    asyncio.run(scenario())


def test_old_slow_display_refresh_cannot_overwrite_newer_authoritative_write_read():
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        calls = 0
        async def family():
            nonlocal calls
            calls += 1
            if calls == 1:
                started.set()
                await release.wait()
                return {'clans': []}
            return {'clans': [{'tag': '#P2Y', 'type': 'Awaiting'}]}
        req = request(AsyncMock(side_effect=family))
        older = asyncio.create_task(api._awaiting_hosts(req))
        await started.wait()
        assert await api._awaiting_destination(req, '#P2Y')
        release.set()
        assert await older == set()
        assert await api._roster_awaiting_hosts(req) == ({'#P2Y'}, False)
    asyncio.run(scenario())
