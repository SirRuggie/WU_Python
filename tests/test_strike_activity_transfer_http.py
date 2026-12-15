"""Isolated HTTP proof that a strike edit fences cached activity observations."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from cwl_web import strike_activity_cache, strikes
from utils.player_activity_store import PlayerActivityStore


_PLAYER = '#PYY'
_CLAN = '#R2Y'
_STAMP = datetime(2026, 12, 15, 17, 0, tzinfo=timezone.utc)
_ACCOUNTS = strikes.API + '/accounts?activity=true'


class _FixtureLedger:
    """In-memory dependency shared by the real read, manual and revoke handlers."""

    def __init__(self):
        self.records = set()
        self.calls = {'http': 0, 'core': 0, 'overview': 0, 'observations': 0}
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    def prepare_read(self):
        self.entered.clear()
        self.release.clear()

    async def activity_core(self, guild_id):
        assert guild_id == strikes.GUILD_ID
        self.calls['core'] += 1
        count = len(self.records)
        return {
            'profiles': [{'player_tag': _PLAYER, 'player_name': 'Fixture player', 'current_clan_tag': _CLAN}],
            'clans': [{'tag': _CLAN, 'type': 'FWA', 'name': 'Fixture Harbor'}],
            'clan_warning': False,
            'record_totals': {_PLAYER: {'active_strikes': count, 'total_strikes': count}},
            'replacements': [],
            'strike_limit': 4,
        }

    async def overview(self):
        self.calls['overview'] += 1
        return [{
            'tag': _PLAYER, 'current_clan_tag': _CLAN, 'updated_at': _STAMP,
            'recent_wars': [{'war_key': 'fixture-war', 'occurred_at': _STAMP,
                             'attacks_used': 0, 'attacks_available': 2}],
        }]

    async def activity_observations(self, guild_id):
        assert guild_id == strikes.GUILD_ID
        self.calls['observations'] += 1
        snapshot = frozenset(self.records)
        self.entered.set()
        await self.release.wait()
        return [{'player_tag': _PLAYER, 'kind': 'exempt', 'source': 'war', 'war_key': 'fixture-war'}] if snapshot else []

    async def add_manual(self, guild_id, player, reason, actor, **metadata):
        assert (guild_id, player, reason, actor) == (strikes.GUILD_ID, _PLAYER, 'Fixture only', 123)
        self.records.add('fixture-strike')
        return {'_id': 'fixture-strike'}

    async def revoke(self, guild_id, strike_id, actor, reason):
        assert (guild_id, actor, reason) == (strikes.GUILD_ID, 123, 'Restore fixture')
        self.records.remove(strike_id)


async def run_transfer_trace():
    """Return per-step counters for both the original and candidate snapshots."""
    clock = [1000.0]
    app = web.Application()
    ledger = _FixtureLedger()
    cache = strike_activity_cache.snapshots(app)
    cache.clock = lambda: clock[0]
    cache.wall_clock = lambda: _STAMP
    app['providers'] = SimpleNamespace(player=AsyncMock(return_value={
        'tag': _PLAYER, 'name': 'Fixture player', 'current_clan_tag': _CLAN,
    }))
    app['store'] = object()
    app.cleanup_ctx.append(strike_activity_cache.lifecycle)
    app.router.add_get(strikes.API + '/accounts', strikes.accounts)
    app.router.add_post(strikes.API + '/manual', strikes.manual)
    app.router.add_post(strikes.API + '/{strike_id}/remove', strikes.remove)
    trace = []

    @asynccontextmanager
    async def fixture_mongo(request):
        yield SimpleNamespace(player_activity=object())

    async def fixture_scope(request, section, *, write=False):
        assert (section, write) in {
            ('strikes_read', False), ('strikes_add', True), ('strikes_remove', True),
        }

    async def fixture_overview(owner):
        return await ledger.overview()

    def record(step, prior, **fields):
        trace.append({
            'step': step, **fields,
            **{name: ledger.calls[name]-prior[name] for name in ledger.calls},
        })

    before = {'active_fixture_strikes': len(ledger.records)}
    with (
        patch.object(strikes.shared, 'mongo', fixture_mongo),
        patch.object(strikes.shared, 'require_manage', fixture_scope),
        patch.object(strikes, 'service', AsyncMock(return_value=ledger)),
        patch.object(strikes.recruit_links, 'resolve_players', AsyncMock(return_value=SimpleNamespace(
            unavailable=False, conflicts=set(), owners={_PLAYER: 123}))),
        patch('cwl_web.app._session', return_value={'user_id': '123'}),
        patch('utils.town_halls.load', AsyncMock(return_value=None)),
        patch.object(PlayerActivityStore, 'overview', fixture_overview),
        patch.object(PlayerActivityStore, 'history_report', AsyncMock(return_value=[])),
        patch('cwl_web.strike_activity_identity.account_identities', AsyncMock(return_value=({}, False))),
        patch('cwl_web.strike_activity_identity.identity_updating', return_value=False),
        patch('utils.clan_weights.source_weights', AsyncMock(return_value={})),
        patch('utils.clan_weights.overlay_accounts', side_effect=lambda _store, payload: payload),
    ):
        async with TestClient(TestServer(app)) as client:
            async def read(step, *, finish=True):
                prior = ledger.calls.copy()
                ledger.prepare_read()
                ledger.calls['http'] += 1
                async with client.get(_ACCOUNTS) as response:
                    assert response.status == 200, await response.text()
                    result = await response.json()
                if result['activity_updating']:
                    await asyncio.wait_for(ledger.entered.wait(), timeout=2)
                record(step, prior, as_of=bool(result['activity_as_of']),
                       refreshing=result['activity_updating'],
                       active_strikes=result['accounts'][0]['active_strikes'])
                if finish and result['activity_updating']:
                    current_task = cache.entries[strikes.GUILD_ID].task
                    ledger.release.set()
                    await asyncio.wait_for(asyncio.shield(current_task), timeout=2)
                return result

            await read('First load')
            clock[0] += 60
            await read('Reload at 1 minute')
            clock[0] += 180
            await read('Reload at 4 minutes')
            clock[0] += 120
            await read('Reload at 6 minutes', finish=False)
            prior = ledger.calls.copy()
            ledger.calls['http'] += 1
            async with client.post(strikes.API + '/manual', json={
                'player_tag': _PLAYER, 'reason': 'Fixture only',
                'request_id': 'fixture-strike-add-01234',
            }) as response:
                assert response.status == 201, await response.text()
                assert (await response.json())['id'] == 'fixture-strike'
            record('Add strike', prior, active_strikes=len(ledger.records))
            assert cache.entries[strikes.GUILD_ID].observations is None
            canceled = cache.entries[strikes.GUILD_ID].task
            if canceled is not None:
                await asyncio.gather(canceled, return_exceptions=True)
            changed = await read('Reload after add')
            assert changed['activity_as_of'] is None
            assert changed['accounts'][0]['active_strikes'] == 1
            assert cache.entries[strikes.GUILD_ID].observations[0]['war_key'] == 'fixture-war'
            verified = await read('Read after refresh')
            assert verified['activity_as_of'] and not verified['activity_updating']
            async with client.post(strikes.API + '/fixture-strike/remove', json={'reason': 'Restore fixture'}) as response:
                assert response.status == 200, await response.text()
            rolled_back = await read('Read after removing fixture strike')
            assert rolled_back['accounts'][0]['active_strikes'] == 0 and rolled_back['activity_as_of'] is None
    after = {'active_fixture_strikes': len(ledger.records)}
    assert before == after
    return {'before': before, 'after': after, 'steps': trace}


def test_activity_refresh_transfer_and_strike_edit_over_http():
    result = asyncio.run(run_transfer_trace())
    first, one, four, six, add, reload, *_ = result['steps']
    assert [row['observations'] for row in (first, one, four,six,add,reload)] == [1, 0, 0, 1, 0, 1]
    assert [row['overview'] for row in (first, one, four,six,add,reload)] == [1, 0, 0, 1, 0, 1]
    assert all(row['core']==1 for row in (first, one, four, six, reload))
    assert one['as_of'] and four['as_of'] and not one['refreshing'] and not four['refreshing']
    assert six['as_of'] and six['refreshing']
    assert add['active_strikes']==reload['active_strikes']==1
