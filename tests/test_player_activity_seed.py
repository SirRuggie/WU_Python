import asyncio
from datetime import timedelta
from types import SimpleNamespace

from tests.test_player_activity import NOW
from tests.test_player_activity_store import ActivityCollection, PLAYER, CLAN
from utils.player_activity_store import PlayerActivityStore
from utils.player_activity_seed import seed_players


def test_seed_skips_a_paused_clan_and_resumes_when_eligible():
    async def run():
        store = PlayerActivityStore(SimpleNamespace(player_activity=ActivityCollection()))
        await store.record({'tag': PLAYER, 'attackWins': 1}, CLAN, now=NOW)
        called = []

        async def fetch(player):
            called.append(player)
            return NOW - timedelta(days=1)

        async def no_sleep(delay):
            pass

        before = await store.get(PLAYER)
        await seed_players(store, fetch, sleep=no_sleep, paused_clan_tags={CLAN})
        assert not called
        assert await store.get(PLAYER) == before

        result = await seed_players(store, fetch, sleep=no_sleep)
        assert called == [PLAYER]
        assert result['seeded'] == 1

    asyncio.run(run())


def test_background_seed_failures_are_counted_and_rerun_is_safe():
    async def run():
        store = PlayerActivityStore(SimpleNamespace(player_activity=ActivityCollection()))
        for player in (PLAYER, '#8GG8', '#PYY'):
            await store.record({'tag': player, 'attackWins': 1}, CLAN, now=NOW)
        async def fetch(player):
            if player == '#8GG8':
                raise TimeoutError('sensitive upstream detail')
            if player == '#PYY':
                return None
            return NOW-timedelta(days=4)
        async def no_sleep(delay):
            pass
        first = await seed_players(store, fetch, sleep=no_sleep)
        assert first['seeded']==1 and first['timeout']==1 and first['unavailable']==1
        again = await seed_players(store, fetch, sleep=no_sleep)
        assert again['already_attempted']==1 and again['official_or_existing']==1 and again['timeout']==1
        await seed_players(store, fetch, sleep=no_sleep)
        capped = await seed_players(store, fetch, sleep=no_sleep)
        assert capped['already_attempted']==2
        await store.record({'tag': PLAYER, 'attackWins': 2}, CLAN, now=NOW+timedelta(hours=1))
        await seed_players(store, fetch, sleep=no_sleep)
        assert (await store.get(PLAYER))['last_seen_source']=='clash_api'
    asyncio.run(run())


def test_clashperk_seed_reads_once_per_clan_and_keeps_existing(monkeypatch):
    from unittest.mock import AsyncMock
    from utils import clashperk_reads
    from utils.player_activity_seed import seed_from_clashperk
    async def run():
        store = PlayerActivityStore(SimpleNamespace(player_activity=ActivityCollection()))
        for player in (PLAYER, '#8GG8', '#PYY'):
            await store.record({'tag': player, 'attackWins': 1}, CLAN, now=NOW)
        await store.seed('#PYY', NOW-timedelta(days=1), now=NOW)
        lookup = AsyncMock(return_value={'items': [
            {'tag': PLAYER, 'lastSeen': (NOW-timedelta(days=4)).isoformat()},
            {'tag': '#8GG8', 'lastSeen': (NOW-timedelta(days=91)).isoformat()},
            {'tag': '#PYY', 'lastSeen': NOW.isoformat()},
        ]})
        monkeypatch.setattr(clashperk_reads, 'last_seen', lookup)
        result = await seed_from_clashperk(store, now=NOW)
        assert result['seeded'] == 1
        lookup.assert_awaited_once_with(CLAN)
        assert (await store.get(PLAYER))['last_seen_source'] == 'clashperk_seed'
        assert (await store.get('#PYY'))['last_seen_at'] == NOW-timedelta(days=1)
        lookup.reset_mock()
        await seed_from_clashperk(store, now=NOW)
        lookup.assert_not_awaited()
    asyncio.run(run())


def test_seed_concurrency_and_run_deadline_are_bounded():
    async def run():
        store = PlayerActivityStore(SimpleNamespace(player_activity=ActivityCollection()))
        alphabet = '0289PYLQGRJCUV'
        for value in alphabet:
            await store.record({'tag': '#PP'+value, 'attackWins': 1}, CLAN, now=NOW)
        active = maximum = 0
        async def fetch(player):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            try:
                await asyncio.Future()
            finally:
                active -= 1
        async def no_sleep(delay):
            pass
        counts = await seed_players(store, fetch, sleep=no_sleep, timeout=0.01)
        assert maximum==5 and active==0
        assert counts['timeout']==len(alphabet)
    asyncio.run(run())
