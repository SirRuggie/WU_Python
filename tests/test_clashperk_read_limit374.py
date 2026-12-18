"""Offline GET retry, pacing and cancellation regressions."""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import AsyncMock

import pytest

from utils import clashperk_links, clashperk_reads


class Response:
    def __init__(self, session, status, headers=None, value=None, duration=0):
        self.session = session
        self.status = status
        self.headers = headers or {}
        self.value = {'fixture': True} if value is None else value
        self.duration = duration

    async def __aenter__(self):
        self.session.active += 1
        self.session.peak = max(self.session.peak, self.session.active)
        return self

    async def __aexit__(self, *_):
        self.session.active -= 1
        self.session.exits += 1

    async def json(self):
        if self.duration:
            await asyncio.sleep(self.duration)
        return self.value


class Session:
    def __init__(self, statuses, *, retry_after=None, duration=0):
        self.statuses = iter(statuses)
        self.retry_after = retry_after
        self.duration = duration
        self.calls = []
        self.starts = []
        self.active = self.peak = self.exits = self.closed = 0

    def get(self, path, **kwargs):
        self.calls.append((path, kwargs))
        self.starts.append(asyncio.get_running_loop().time())
        headers = {'Retry-After': self.retry_after} if self.retry_after is not None else {}
        return Response(self, next(self.statuses), headers, duration=self.duration)

    async def close(self):
        self.closed += 1


@pytest.fixture
def token(monkeypatch):
    value = AsyncMock(return_value='synthetic-token')
    monkeypatch.setattr(clashperk_links, 'get_access_token', value)
    return value


@pytest.mark.parametrize('status', [429, 503])
def test_busy_response_then_success_waits_retry_after_after_closing_response(monkeypatch, token, status):
    async def run():
        session = Session([status, 200], retry_after='7')
        waited = []
        async def sleep(delay):
            assert session.active == 0
            assert clashperk_reads._read_limiter().in_flight._value == 2
            waited.append(delay)
        monkeypatch.setattr(clashperk_reads, 'MIN_START_INTERVAL', 0)
        monkeypatch.setattr(clashperk_reads.asyncio, 'sleep', sleep)
        assert await clashperk_reads.war_page('#P2Y', before=34, session=session) == {'fixture': True}
        assert waited == [7]
        assert len(session.calls) == session.exits == 2
        assert session.calls[0] == session.calls[1]
        assert session.calls[0][1]['params'] == {'limit': 50, 'before': 34}
        assert session.calls[0][1]['allow_redirects'] is False
        assert session.closed == 0
    asyncio.run(run())


@pytest.mark.parametrize('status', [429, 503])
def test_busy_exhaustion_has_exactly_four_backoffs_and_safe_status(monkeypatch, token, status):
    async def run():
        session = Session([status] * 5)
        sleep = AsyncMock()
        monkeypatch.setattr(clashperk_reads, 'MIN_START_INTERVAL', 0)
        monkeypatch.setattr(clashperk_reads.asyncio, 'sleep', sleep)
        with pytest.raises(clashperk_reads.ReadUnavailable, match='^War history unavailable$') as caught:
            await clashperk_reads.last_seen('#P2Y', session=session)
        assert caught.value.status == status
        assert len(session.calls) == session.exits == 5
        assert [call.args[0] for call in sleep.await_args_list] == [2, 4, 8, 16]
    asyncio.run(run())


@pytest.mark.parametrize('value, expected', [
    ('0', 0), ('75', 30), ('1.5', 1.5), ('-1', 4), ('bad', 4),
    ('nan', 4), ('inf', 4), (None, 4),
])
def test_retry_after_caps_and_rejects_invalid_values(value, expected):
    assert clashperk_reads._retry_delay(value, 1) == expected


def test_retry_after_accepts_http_date():
    date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=12), usegmt=True)
    assert 10 <= clashperk_reads._retry_delay(date, 0) <= 12
    old = format_datetime(datetime.now(timezone.utc) - timedelta(seconds=12), usegmt=True)
    assert clashperk_reads._retry_delay(old, 0) == 0


def test_ten_parallel_wrappers_share_two_slots_and_spaced_starts(token):
    async def run():
        session = Session([200] * 10, duration=.4)
        operations = [clashperk_reads.war_page('#P2Y', session=session),
                      clashperk_reads.last_seen('#P2Y', session=session)]
        operations.extend(clashperk_reads.war_detail('#P2Y', index, session=session) for index in range(8))
        values = await asyncio.gather(*operations)
        assert values == [{'fixture': True}] * 10
        assert session.peak == 2
        assert session.active == 0
        assert len(session.starts) == 10
        assert all(right - left >= .249 for left, right in zip(session.starts, session.starts[1:]))
    asyncio.run(run())


def test_401_refresh_has_its_own_budget_and_releases_response(monkeypatch):
    async def run():
        session = Session([429, 401, 503, 200], retry_after='0')
        async def auth(_, *, rejected=None):
            assert session.active == 0
            return 'second' if rejected else 'first'
        token = AsyncMock(side_effect=auth)
        monkeypatch.setattr(clashperk_links, 'get_access_token', token)
        monkeypatch.setattr(clashperk_reads, 'MIN_START_INTERVAL', 0)
        assert await clashperk_reads.read('/fixture', session=session) == {'fixture': True}
        assert token.await_count == 2
        assert len(session.calls) == session.exits == 4
        assert session.calls[2][1]['headers'] == {'Authorization': 'Bearer second'}
    asyncio.run(run())


def test_cancellation_during_backoff_closes_owned_session_and_releases_slots(monkeypatch, token):
    async def run():
        session = Session([429], retry_after='30')
        monkeypatch.setattr(clashperk_reads.aiohttp, 'ClientSession', lambda **_: session)
        entered = asyncio.Event()
        async def waiting(delay):
            entered.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(clashperk_reads.asyncio, 'sleep', waiting)
        task = asyncio.create_task(clashperk_reads.read('/fixture'))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.closed == 1 and session.active == 0
        assert clashperk_reads._read_limiter().in_flight._value == 2
    asyncio.run(run())


def test_cancellation_while_waiting_for_start_releases_reserved_slot(token):
    async def run():
        limiter = clashperk_reads._read_limiter()
        limiter.next_start = asyncio.get_running_loop().time() + 20
        session = Session([200])
        task = asyncio.create_task(clashperk_reads.read('/fixture', session=session))
        await asyncio.sleep(.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert limiter.in_flight._value == 2
        assert session.calls == []
    asyncio.run(run())


def test_new_running_loop_gets_fresh_lazy_limiter():
    async def current():
        limiter = clashperk_reads._read_limiter()
        assert clashperk_reads._read_limiter() is limiter
        return limiter
    first = asyncio.run(current())
    second = asyncio.run(current())
    assert first is not second


def test_nonretryable_get_is_attempted_once_and_owned_session_closes(monkeypatch, token):
    async def run():
        session = Session([500])
        monkeypatch.setattr(clashperk_reads.aiohttp, 'ClientSession', lambda **_: session)
        with pytest.raises(clashperk_reads.ReadUnavailable) as caught:
            await clashperk_reads.read('/fixture')
        assert caught.value.status == 500
        assert len(session.calls) == session.exits == session.closed == 1
    asyncio.run(run())


def test_closed_contended_loop_has_no_module_root_that_keeps_it_alive(monkeypatch):
    import gc
    import weakref

    monkeypatch.setattr(clashperk_reads, 'MIN_START_INTERVAL', 0)
    loop = asyncio.new_event_loop()
    async def run():
        limiter = clashperk_reads._read_limiter()
        async def one():
            async with limiter:
                await asyncio.sleep(.01)
        await asyncio.gather(*(one() for _ in range(4)))
    loop.run_until_complete(run())
    saved = weakref.ref(loop)
    loop.close()
    del loop
    gc.collect()
    assert saved() is None
