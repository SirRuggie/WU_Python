"""Bounded read-only ClashPerk war and activity requests."""
import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
from urllib.parse import quote

import aiohttp

from utils import clashperk_links

TIMEOUT = aiohttp.ClientTimeout(total=25)
MIN_START_INTERVAL = 0.25
RETRY_DELAYS = (2, 4, 8, 16)


class _ReadLimiter:
    def __init__(self):
        self.in_flight = asyncio.Semaphore(2)
        self.starts = asyncio.Lock()
        self.next_start = 0.0

    async def __aenter__(self):
        await self.in_flight.acquire()
        try:
            async with self.starts:
                delay = self.next_start - asyncio.get_running_loop().time()
                if delay > 0:
                    await asyncio.sleep(delay)
                self.next_start = asyncio.get_running_loop().time() + MIN_START_INTERVAL
        except BaseException:
            self.in_flight.release()
            raise
        return self

    async def __aexit__(self, *_):
        self.in_flight.release()


def _read_limiter():
    loop = asyncio.get_running_loop()
    limiter = getattr(loop, '_wu_clashperk_read_limiter', None)
    if limiter is None:
        limiter = _ReadLimiter()
        loop._wu_clashperk_read_limiter = limiter
    return limiter


def _retry_delay(value, retry):
    if isinstance(value, str):
        try:
            delay = float(value)
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                delay = max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                delay = None
        if delay is not None and math.isfinite(delay) and delay >= 0:
            return min(30.0, delay)
    return RETRY_DELAYS[retry]


class ReadUnavailable(RuntimeError):
    def __init__(self, message='War history unavailable', *, status=None):
        super().__init__(message)
        self.status = status


async def read(path, *, params=None, session=None):
    """Read a GET with bounded busy retries and one rejected-token refresh."""
    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession(timeout=TIMEOUT)
    try:
        token = await clashperk_links.get_access_token(session)
        if not token:
            raise ReadUnavailable()
        refreshed = False
        retries = 0
        while True:
            async with _read_limiter():
                async with session.get(clashperk_links.BASE_URL + path, params=params,
                                       headers={'Authorization': 'Bearer ' + token},
                                       timeout=TIMEOUT, allow_redirects=False) as response:
                    status = response.status
                    retry_after = getattr(response, 'headers', {}).get('Retry-After')
                    if status == 404:
                        return None
                    if status == 200:
                        value = await response.json()
                        if not isinstance(value, dict):
                            raise ReadUnavailable()
                        return value
            # Close the response and release its slot before authentication or backoff.
            if status == 401 and not refreshed:
                refreshed = True
                token = await clashperk_links.get_access_token(session, rejected=token)
                if not token:
                    raise ReadUnavailable(status=status)
                continue
            if status in (429, 503) and retries < len(RETRY_DELAYS):
                delay = _retry_delay(retry_after, retries)
                retries += 1
                await asyncio.sleep(delay)
                continue
            raise ReadUnavailable(status=status)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError):
        raise ReadUnavailable('War history unavailable') from None
    finally:
        if own_session:
            await session.close()


def clan_path(clan):
    return quote(clan, safe='')


async def war_page(clan, *, before=None, session=None):
    params = {'limit': 50}
    if before is not None:
        params['before'] = before
    return await read('/wars/' + clan_path(clan), params=params, session=session)


async def war_detail(clan, identifier, *, session=None):
    return await read('/wars/' + clan_path(clan) + '/' + quote(str(identifier), safe=''),
                      session=session)


async def last_seen(clan, *, session=None):
    return await read('/clans/' + clan_path(clan) + '/lastseen', session=session)
