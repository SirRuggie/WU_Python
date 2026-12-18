"""Import coverage and bounded clan reads with isolated synthetic history."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cwl_web import strikes
from utils import clashperk_reads, strike_wars


CLANS = [
    {'tag': tag, 'name': f'Fixture clan {index}'}
    for index, tag in enumerate(('#P2Y', '#P2Q', '#P2G', '#P2R', '#P2J', '#P2L'))
]
ENDED = datetime(2026, 12, 18, tzinfo=timezone.utc)


@asynccontextmanager
async def fixture_mongo(_request):
    yield object()


async def preview(fetch, clans=CLANS):
    ledger = SimpleNamespace(preview_import=AsyncMock(return_value={
        'preview_id': 'fixture-preview', 'wars': len(clans), 'war_list': [], 'items': [],
        'summary': {}, 'skipped': [], 'deferred_accounts': [],
    }))
    with patch.object(strikes.shared, 'mongo', fixture_mongo), \
            patch.object(strikes, 'service', AsyncMock(return_value=ledger)), \
            patch.object(strikes, 'clan_rows', AsyncMock(return_value=clans)), \
            patch.object(strike_wars, 'fetch_history_report', fetch):
        result = await strikes._preview_work({}, 7, 60)
    return result, ledger


def report():
    return {
        'wars': [{'end_time': ENDED}], 'cwl_wars': [],
        'skipped': [{'ignored': False}, {'ignored': True}], 'source_count': 3,
    }


def test_preview_caps_clans_at_two_and_logs_each_clan_once(caplog):
    async def run():
        active = peak = 0
        seen = []

        async def fetch(clan, *, days):
            nonlocal active, peak
            assert days == 60
            active += 1
            peak = max(peak, active)
            seen.append(clan)
            try:
                await asyncio.sleep(0.002)
                return report()
            finally:
                active -= 1

        result, ledger = await preview(fetch)
        assert peak == 2 and active == 0
        assert seen == [clan['tag'] for clan in CLANS]
        assert all(item['wars'] == 1 and item['skipped'] == 1 for item in result['coverage'])
        assert all('error' not in item for item in result['coverage'])
        assert result['wars_scanned'] == 18
        ledger.preview_import.assert_awaited_once()
        assert len(ledger.preview_import.await_args.args[1]) == 6

    with caplog.at_level(logging.INFO, logger=strikes.__name__):
        asyncio.run(run())
    lines = [item.getMessage() for item in caplog.records
             if item.getMessage().startswith('Strike import clan=')]
    assert len(lines) == len(CLANS)
    for clan, line in zip(CLANS, lines):
        assert f"clan={clan['tag']}" in line
        assert 'wars=1 skipped=1 seconds=' in line
        assert 'http' not in line and 'token' not in line


@pytest.mark.parametrize('status,expected', [
    (429, 'ClashPerk rate limit'),
    (503, 'ClashPerk unavailable'),
    (None, 'ClashPerk unavailable'),
])
def test_exhausted_provider_reads_expose_only_safe_coverage_reason(status, expected, caplog):
    error = clashperk_reads.ReadUnavailable('sensitive-token https://private.invalid')
    error.status = status

    async def fetch(_clan, *, days):
        raise error

    with caplog.at_level(logging.INFO, logger=strikes.__name__):
        result, _ = asyncio.run(preview(fetch, CLANS[:1]))
    assert result['coverage'][0]['error'] == expected
    assert bool(result['coverage'][0]['error']) is True
    assert result['coverage'][0]['wars'] == 0
    assert 'sensitive-token' not in str(result) + caplog.text
    assert 'private.invalid' not in str(result) + caplog.text
    assert sum('Strike import clan=' in item.getMessage() for item in caplog.records) == 1


def test_preview_keeps_other_clan_coverage_after_one_provider_failure():
    async def fetch(clan, *, days):
        if clan == CLANS[0]['tag']:
            raise RuntimeError('upstream body must not escape')
        return report()

    result, ledger = asyncio.run(preview(fetch, CLANS[:2]))
    assert result['coverage'][0]['error'] == 'ClashPerk unavailable'
    assert 'error' not in result['coverage'][1]
    assert result['coverage'][1]['wars'] == 1
    assert result['wars_scanned'] == 3
    assert len(ledger.preview_import.await_args.args[1]) == 1


def test_preview_cancellation_propagates_and_logs_inflight_clans(caplog):
    async def run():
        entered = asyncio.Event()
        calls = 0

        async def fetch(_clan, *, days):
            nonlocal calls
            calls += 1
            if calls == 2:
                entered.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(preview(fetch))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert calls == 2

    with caplog.at_level(logging.INFO, logger=strikes.__name__):
        asyncio.run(run())
    assert sum('Strike import clan=' in item.getMessage() for item in caplog.records) == 2
    assert strikes.JOB_TIMEOUT_SECONDS == 20 * 60


def test_preview_recovers_a_detail_rate_limited_twice(monkeypatch):
    from tests.test_strike_backend import raw_war

    ended = datetime.now(timezone.utc) - timedelta(days=1)
    raw = raw_war(ended)
    summaries = {'items': [{
        'id': 'fixture-war', 'endTime': raw['endTime'], 'state': 'warEnded', 'warType': 1,
    }]}
    detail_statuses = iter((429, 429, 200))
    detail_calls = []

    class Response:
        headers = {'Retry-After': '0'}

        def __init__(self, status, payload):
            self.status = status
            self.payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def json(self):
            return self.payload

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        def get(self, url, **kwargs):
            assert kwargs['allow_redirects'] is False
            if url.endswith('/fixture-war'):
                detail_calls.append(url)
                return Response(next(detail_statuses), raw)
            assert '/wars/' in url
            return Response(200, summaries)

    monkeypatch.setattr(strike_wars.aiohttp, 'ClientSession', lambda **_kwargs: Session())
    monkeypatch.setattr(clashperk_reads.clashperk_links, 'get_access_token',
                        AsyncMock(return_value='fixture-token'))
    result, ledger = asyncio.run(preview(
        strike_wars.fetch_history_report,
        [{'tag': '#2UVGQU9', 'name': 'Recovered fixture clan'}],
    ))
    assert len(detail_calls) == 3
    assert result['coverage'][0]['wars'] == 1
    assert 'error' not in result['coverage'][0]
    assert len(ledger.preview_import.await_args.args[1]) == 1
