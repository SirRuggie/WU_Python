"""Bounded official clan-role reads for optional roster leader placement."""
import asyncio
import time

from .providers import tag

TTL = 120
WAIT_SECONDS = 4
FAIL_RETRY_SECONDS = 30


def _eligible(clans, pool):
    return [clan for clan in clans if not clan['archived']
            and clan['capacity'] in (15, 30)
            and (pool is None or clan['pool'] == pool)]


def _snapshot(app, clans):
    cache = app.setdefault('roster_leader_cache', {})
    leaders, unavailable = {}, []
    for clan in clans:
        cached = cache.get(clan['tag'])
        if cached is None or time.monotonic() - cached[0] >= TTL:
            unavailable.append(clan['tag'])
            continue
        for player in cached[1]:
            leaders[player] = clan['tag']
    return {'leaders': leaders, 'unavailable': unavailable}


def _start(app, clans):
    cache = app.setdefault('roster_leader_cache', {})
    jobs = app.setdefault('roster_leader_jobs', {})
    failures = app.setdefault('roster_leader_failures', {})

    async def fetch(clan_tag):
        try:
            async with asyncio.timeout(WAIT_SECONDS):
                response = await app['providers'].clan_roster(clan_tag)
            members = response['members']
            if not isinstance(members, list):
                raise ValueError('Invalid clan members')
            leaders = {tag(member['tag']) for member in members
                       if member.get('role') in ('leader', 'coLeader')}
            cache[clan_tag] = (time.monotonic(), leaders)
            failures.pop(clan_tag, None)
        except Exception:
            # A failed role read cannot become a successful empty-clan cache.
            cache.pop(clan_tag, None)
            failures[clan_tag] = time.monotonic()
        finally:
            if jobs.get(clan_tag) is asyncio.current_task():
                jobs.pop(clan_tag, None)

    for clan in clans:
        key = clan['tag']
        old = cache.get(key)
        retry_allowed = key not in failures or time.monotonic() - failures[key] >= FAIL_RETRY_SECONDS
        if (old is None or time.monotonic() - old[0] >= TTL) and key not in jobs and retry_allowed:
            jobs[key] = asyncio.create_task(fetch(key))
    return [jobs[clan['tag']] for clan in clans if clan['tag'] in jobs]


async def resolve(request, clans, pool=None):
    """Wait once for all required clans, with a shared four-second deadline."""
    selected = _eligible(clans, pool)
    tasks = _start(request.app, selected)
    if tasks:
        # The shared fetch owns its deadline. A timed-out waiter must not
        # cancel a task another preview or roster refresh is using.
        await asyncio.wait(tasks, timeout=WAIT_SECONDS)
    return _snapshot(request.app, selected)


def cached_only(request, clans, pool=None):
    """Read memory immediately and schedule one shared bounded read per clan."""
    selected = _eligible(clans, pool)
    result = _snapshot(request.app, selected)
    _start(request.app, selected)
    jobs = request.app['roster_leader_jobs']
    result['pending'] = [clan['tag'] for clan in selected if clan['tag'] in jobs]
    return result


async def lifecycle(app):
    yield
    tasks = set(app.get('roster_leader_jobs', {}).values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
