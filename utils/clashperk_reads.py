"""Bounded read-only ClashPerk war and activity requests."""
import asyncio
from urllib.parse import quote

import aiohttp

from utils import clashperk_links

TIMEOUT = aiohttp.ClientTimeout(total=25)
DETAIL_LIMIT = asyncio.Semaphore(4)


class ReadUnavailable(RuntimeError):
    pass


async def read(path, *, params=None, session=None):
    """Read once, refreshing the shared token once after a rejected token."""
    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession(timeout=TIMEOUT)
    try:
        token = await clashperk_links.get_access_token(session)
        if not token:
            raise ReadUnavailable('War history unavailable')
        for attempt in range(2):
            async with session.get(clashperk_links.BASE_URL + path, params=params,
                                   headers={'Authorization': 'Bearer ' + token},
                                   timeout=TIMEOUT, allow_redirects=False) as response:
                if response.status == 401 and attempt == 0:
                    token = await clashperk_links.get_access_token(session, rejected=token)
                    if not token:
                        raise ReadUnavailable('War history unavailable')
                    continue
                if response.status == 404:
                    return None
                if response.status != 200:
                    raise ReadUnavailable('War history unavailable')
                value = await response.json()
                if not isinstance(value, dict):
                    raise ReadUnavailable('War history unavailable')
                return value
        raise ReadUnavailable('War history unavailable')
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
    async with DETAIL_LIMIT:
        return await read('/wars/' + clan_path(clan) + '/' + quote(str(identifier), safe=''),
                          session=session)


async def last_seen(clan, *, session=None):
    return await read('/clans/' + clan_path(clan) + '/lastseen', session=session)
