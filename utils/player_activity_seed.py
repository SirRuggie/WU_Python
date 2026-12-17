"""Bounded one-time seed from ClashPerk clan last-seen observations."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from utils import clashperk_reads

from utils.strike_store import tag, stamp

log = logging.getLogger(__name__)
SEED_VERSION = 2
MAX_SEED_ATTEMPTS = 3


class SeedHTTPError(RuntimeError):
    pass


async def seed_players(store, fetch_last_online, *, sleep=asyncio.sleep, timeout=120, paused_clan_tags=(), rows=None):
    counts = {key: 0 for key in ('seeded', 'official_or_existing', 'unavailable', 'failed',
                                 'non_200', 'timeout', 'already_attempted', 'pending', 'retryable')}
    semaphore = asyncio.Semaphore(5)
    rows = await store.all_players(view='seed') if rows is None else rows

    async def one(row):
        if row.get('last_seen_at'):
            counts['official_or_existing'] += 1
            return
        if (row.get('seed_job_version') == SEED_VERSION
                and (row.get('seed_status') not in ('non_200', 'timeout', 'failed')
                     or int(row.get('seed_attempts', 0)) >= MAX_SEED_ATTEMPTS)):
            counts['already_attempted'] += 1
            return
        status = 'failed'
        try:
            async with semaphore:
                await sleep(1)
                seen = await fetch_last_online(row['_id'])
            if seen is None:
                status = 'unavailable'
            elif await store.seed(row['_id'], seen):
                status = 'seeded'
            else:
                status = 'official_or_existing'
        except asyncio.CancelledError:
            raise
        except SeedHTTPError:
            status = 'non_200'
        except (TimeoutError, asyncio.TimeoutError):
            status = 'timeout'
        except Exception:
            pass  # No upstream error bodies or credential-bearing URLs in logs.
        counts[status] += 1
        if status in ('non_200', 'timeout', 'failed') and (int(row.get('seed_attempts', 0)) if row.get('seed_job_version') == SEED_VERSION else 0)+1 < MAX_SEED_ATTEMPTS:
            counts['retryable'] += 1
        await store.mark_seed_attempt(row['_id'], status, SEED_VERSION)

    tasks = [
        asyncio.create_task(one(row))
        for row in rows
        if row.get('current_clan_tag') not in paused_clan_tags
    ]
    if tasks:
        try:
            done, pending = await asyncio.wait(tasks, timeout=timeout)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        counts['timeout'] += len(pending)
        counts['pending'] = len(pending)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for task in done:
            if not task.cancelled() and task.exception():
                raise RuntimeError('Seed state could not be saved') from None
    log.info('Player activity one-time seed: %s', counts)
    return counts


async def seed_from_clashperk(store, *, paused_clan_tags=(), now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=90)
    rows = await store.all_players(view='seed')
    clans = {row.get('current_clan_tag') for row in rows
             if not row.get('last_seen_at') and row.get('current_clan_tag')
             and row.get('current_clan_tag') not in paused_clan_tags
             and (row.get('seed_job_version') != SEED_VERSION
                  or row.get('seed_status') in ('non_200', 'timeout', 'failed')
                  and int(row.get('seed_attempts', 0)) < MAX_SEED_ATTEMPTS)}
    observations = {}
    locks = {clan: asyncio.Lock() for clan in clans}
    by_player = {row['_id']: row.get('current_clan_tag') for row in rows}

    async def fetch(player):
        clan = by_player.get(player)
        if clan not in locks:
            return None
        async with locks[clan]:
            if clan not in observations:
                try:
                    payload = await clashperk_reads.last_seen(tag(clan))
                    items = [] if payload is None else payload.get('items')
                    if not isinstance(items, list):
                        raise ValueError('Malformed last-seen response')
                    values = {}
                    for row in items:
                        try:
                            seen = stamp(row['lastSeen'])
                            if cutoff <= seen <= now:
                                player_tag = tag(row['tag'])
                                values[player_tag] = max(values.get(player_tag, seen), seen)
                        except (KeyError, TypeError, ValueError, AttributeError):
                            continue
                    observations[clan] = values
                except Exception as error:
                    observations[clan] = error
            value = observations[clan]
            if isinstance(value, Exception):
                raise SeedHTTPError('Last seen unavailable') from None
            return value.get(player)

    return await seed_players(store, fetch, paused_clan_tags=paused_clan_tags,
                              rows=[row for row in rows if row.get('current_clan_tag')])
