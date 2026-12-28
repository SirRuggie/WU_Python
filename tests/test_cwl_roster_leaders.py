"""Leader planning and bounded official-role reads use isolated fixtures."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cwl_web.app import _auto_plan
from cwl_web import roster_leaders
from cwl_web.providers import FixtureProviders, LiveProviders
from test_cwl_auto_place_groups import roster, account


def test_leader_ignores_weight_rule_and_anchors_group(roster):
    with roster.tx() as db:
        db.execute("UPDATE lineup_rules SET min_weight=200 WHERE tag='#B'")
        account(db, '#leader', owner='member', weight=100)
        account(db, '#other', owner='member', weight=250)
        placements, skipped, _, notes = _auto_plan(db, 1, leaders={'#leader': '#B'})
        assert placements == [{'tag': '#leader', 'assigned_clan_tag': '#B', 'leader': True},
                              {'tag': '#other', 'assigned_clan_tag': '#B'}]
        assert skipped == notes == []


def test_other_member_account_keeps_weight_split_reason(roster):
    with roster.tx() as db:
        db.execute("UPDATE lineup_rules SET min_weight=200 WHERE tag='#B'")
        account(db, '#leader', owner='member', weight=100)
        account(db, '#other', owner='member', weight=150)
        placements, skipped, split, _ = _auto_plan(db, 1, leaders={'#leader': '#B'})
        assert placements == [{'tag': '#leader', 'assigned_clan_tag': '#B', 'leader': True},
                              {'tag': '#other', 'assigned_clan_tag': '#A'}]
        assert skipped == []
        assert split == [{'tag': '#other', 'reason': 'weight_rule'}]


def test_full_leader_clan_never_falls_back(roster):
    with roster.tx() as db:
        for i in range(15):
            account(db, f'#old{i}', owner=str(i), clan='#B')
        account(db, '#leader')
        placements, skipped, _, _ = _auto_plan(db, 1, leaders={'#leader': '#B'})
        assert placements == []
        assert skipped == [{'tag': '#leader', 'reason': 'leader_clan_full'}]


def test_missing_weight_leader_placed_without_mutating_weights(roster):
    with roster.tx() as db:
        account(db, '#leader', weight=None)
        db.execute("UPDATE roster_entries SET source_status='unavailable' WHERE tag='#leader'")
        placements, skipped, _, _ = _auto_plan(db, 1, leaders={'#leader': '#B'})
        assert placements == [{'tag': '#leader', 'assigned_clan_tag': '#B', 'leader': True}]
        assert skipped == []
        assert db.execute("SELECT manual_weight FROM roster_entries WHERE tag='#leader'").fetchone()[0] is None


def test_existing_and_held_leaders_only_have_notes(roster):
    with roster.tx() as db:
        account(db, '#assigned', clan='#A')
        account(db, '#held', kept=1)
        placements, skipped, _, notes = _auto_plan(db, 1, leaders={'#assigned': '#B', '#held': '#B'})
        assert placements == []
        assert skipped == [{'tag': '#held', 'reason': 'kept'}]
        assert notes == [{'tag': '#assigned', 'leader_clan_tag': '#B', 'assigned_clan_tag': '#A'},
                         {'tag': '#held', 'leader_clan_tag': '#B', 'assigned_clan_tag': None}]


def test_pool_mismatch_does_not_get_leader_rule(roster):
    with roster.tx() as db:
        account(db, '#leader', pool='main')
        placements, _, _, notes = _auto_plan(db, 1, leaders={'#leader': '#L'})
        assert placements[0]['assigned_clan_tag'] == '#A' and 'leader' not in placements[0]
        assert notes == []


def clan(value):
    return {'tag': value, 'archived': False, 'capacity': 15, 'pool': 'main'}


def test_parallel_timeout_failure_cache_and_cleanup(monkeypatch):
    async def scenario():
        started, cancelled = [], []
        async def read(value):
            started.append(value)
            if value == '#B':
                raise RuntimeError('fixture failure')
            if value == '#C':
                try:
                    await asyncio.sleep(20)
                finally:
                    cancelled.append(value)
            return {'members': [{'tag': '#P2Y', 'role': 'coLeader'}, {'tag': '#Q2Y', 'role': 'admin'}]}
        provider = SimpleNamespace(clan_roster=AsyncMock(side_effect=read))
        request = SimpleNamespace(app={'providers': provider})
        assert roster_leaders.WAIT_SECONDS == 4
        monkeypatch.setattr(roster_leaders, 'WAIT_SECONDS', .04)
        clock = asyncio.get_running_loop().time
        before = clock()
        result = await roster_leaders.resolve(request, list(map(clan, ['#A', '#B', '#C'])))
        assert clock() - before < .2
        assert set(started) == {'#A', '#B', '#C'}
        assert result == {'leaders': {'#P2Y': '#A'}, 'unavailable': ['#B', '#C']}
        await asyncio.sleep(0)
        assert cancelled == ['#C']
        assert set(request.app['roster_leader_cache']) == {'#A'}
        result = await roster_leaders.resolve(request, [clan('#A')])
        assert result['leaders'] == {'#P2Y': '#A'}
        assert started.count('#A') == 1
    asyncio.run(scenario())


def test_cached_only_returns_before_provider_runs_and_shares_job():
    async def scenario():
        provider = SimpleNamespace(clan_roster=AsyncMock(return_value={'members': []}))
        request = SimpleNamespace(app={'providers': provider})
        assert roster_leaders.cached_only(request, [clan('#A')])['unavailable'] == ['#A']
        roster_leaders.cached_only(request, [clan('#A')])
        provider.clan_roster.assert_not_called()
        jobs = list(request.app['roster_leader_jobs'].values())
        assert len(jobs) == 1
        await asyncio.gather(*jobs)
        provider.clan_roster.assert_awaited_once_with('#A')
    asyncio.run(scenario())


def test_provider_role_values_are_allowlisted():
    async def scenario():
        p = LiveProviders(coc_token='fixture', mongo_uri='', routes={})
        roles = ['leader', 'coLeader', 'admin', 'member', 'other', None]
        p._coc = AsyncMock(return_value={'name': 'Fixture', 'members': len(roles), 'memberList': [
            {'tag': '#P2Y' + '0289PY'[i], 'name': 'Sample', 'role': role} for i, role in enumerate(roles)]})
        result = await p.clan_roster('#R2Y')
        assert [m['role'] for m in result['members']] == roles[:4] + [None, None]
        f = FixtureProviders('1')
        result = await f.clan_roster('#R2Y')
        assert result['members'][0]['role'] == 'coLeader'
    asyncio.run(scenario())


import unittest
import test_cwl_web_roster as http_fixture


class LeaderEndpointTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = http_fixture.RosterTests.asyncSetUp
    asyncTearDown = http_fixture.RosterTests.asyncTearDown
    auth = http_fixture.RosterTests.auth
    call = http_fixture.RosterTests.call
    revision = http_fixture.RosterTests.revision
    signup = http_fixture.RosterTests.signup
    host = http_fixture.RosterTests.host

    async def test_preview_apply_uses_cache_and_role_change_conflicts(self):
        await self.signup('main', '#P2Y')
        await self.host('#C2Y', 'main')
        self.providers.clan_roster = AsyncMock(return_value={'members': [{'tag': '#P2Y', 'role': 'coLeader'}]})
        self.app['roster_leader_cache'].clear()
        revision = await self.revision()
        body = {'revision': revision, 'pool': 'main'}
        response = await self.call('POST', f'/seasons/{self.sid}/roster/auto-preview', self.owner, json=body)
        self.assertEqual(response.status, 200)
        preview = await response.json()
        self.assertEqual(preview['placements'], [{'tag': '#P2Y', 'assigned_clan_tag': '#C2Y', 'leader': True}])
        self.assertEqual(preview['leader_unavailable'], [])
        response = await self.call('POST', f'/seasons/{self.sid}/roster/auto-apply', self.owner,
                                   json={**body, 'placements': preview['placements'], 'league_revision': preview['league_revision']})
        self.assertEqual(response.status, 200)
        self.providers.clan_roster.assert_awaited_once()
        # A separately generated preview must be rejected if the cached role changes.
        with self.app['store'].tx() as db:
            db.execute("DELETE FROM roster_entries WHERE tag='#P2Y'")
        body['revision'] = await self.revision()
        response = await self.call('POST', f'/seasons/{self.sid}/roster/auto-preview', self.owner, json=body)
        old = await response.json()
        self.app['roster_leader_cache']['#C2Y'] = (0, set())
        self.providers.clan_roster.return_value = {'members': []}
        response = await self.call('POST', f'/seasons/{self.sid}/roster/auto-apply', self.owner,
                                   json={**body, 'placements': old['placements'], 'league_revision': old['league_revision']})
        self.assertEqual(response.status, 409)
        self.assertIsNone(self.app['store'].one("SELECT * FROM roster_entries WHERE tag='#P2Y'"))


    async def test_cold_get_refreshes_missing_weight_leader_hint_without_waiting(self):
        await self.signup('main', '#P2Y')
        await self.host('#C2Y', 'main')
        existing = list(self.app.get('roster_leader_jobs', {}).values())
        if existing:
            await asyncio.gather(*existing)
        self.app['roster_leader_cache'].clear()
        self.app['roster_leader_failures'].clear()
        release = asyncio.Event()
        async def slow_roles(_):
            await release.wait()
            return {'members': [{'tag': '#P2Y', 'role': 'coLeader'}]}
        self.providers.clan_roster = AsyncMock(side_effect=slow_roles)
        path = f'/seasons/{self.sid}/roster?background=1'
        started = asyncio.get_running_loop().time()
        response = await asyncio.wait_for(self.call('GET', path, self.owner), .8)
        initial = await response.json()
        self.assertLess(asyncio.get_running_loop().time() - started, .8)
        self.assertEqual(initial['accounts'][0]['auto_placement_reason'], 'leader_check_pending')
        self.assertEqual(initial['accounts'][0]['auto_placement_note'], 'Checking clan leadership…')
        self.assertTrue(initial['metadata_updating'])
        await self.call('GET', path, self.owner)
        self.providers.clan_roster.assert_awaited_once()
        release.set()
        await asyncio.gather(*list(self.app['roster_leader_jobs'].values()))
        final = await (await self.call('GET', path, self.owner)).json()
        self.assertEqual(final['revision'], initial['revision'])
        self.assertEqual(final['accounts'][0]['auto_placement_reason'], 'ready')
        self.assertIn('Ready for auto-placement', final['accounts'][0]['auto_placement_note'])
        self.assertFalse(final['metadata_updating'])
        self.providers.clan_roster.assert_awaited_once()
        self.assertIsNone(self.app['store'].one("SELECT * FROM roster_entries WHERE tag='#P2Y'"))



def test_cancelled_waiter_does_not_cancel_shared_role_read():
    async def scenario():
        release = asyncio.Event()
        async def read(_):
            await release.wait()
            return {'members': [{'tag': '#P2Y', 'role': 'leader'}]}
        provider = SimpleNamespace(clan_roster=AsyncMock(side_effect=read))
        request = SimpleNamespace(app={'providers': provider})
        first = asyncio.create_task(roster_leaders.resolve(request, [clan('#A')]))
        second = asyncio.create_task(roster_leaders.resolve(request, [clan('#A')]))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert not request.app['roster_leader_jobs']['#A'].cancelled()
        release.set()
        assert (await second)['leaders'] == {'#P2Y': '#A'}
        provider.clan_roster.assert_awaited_once()
    asyncio.run(scenario())


def test_failed_background_check_clears_pending_and_observes_retry_cooldown(monkeypatch):
    async def scenario():
        provider = SimpleNamespace(clan_roster=AsyncMock(side_effect=RuntimeError('unavailable')))
        request = SimpleNamespace(app={'providers': provider})
        first = roster_leaders.cached_only(request, [clan('#A')])
        assert first['pending'] == ['#A']
        await asyncio.gather(*request.app['roster_leader_jobs'].values())
        for _ in range(4):
            snapshot = roster_leaders.cached_only(request, [clan('#A')])
            assert snapshot['pending'] == [] and snapshot['unavailable'] == ['#A']
        provider.clan_roster.assert_awaited_once()
        request.app['roster_leader_failures']['#A'] -= roster_leaders.FAIL_RETRY_SECONDS + 1
        provider.clan_roster.side_effect = None
        provider.clan_roster.return_value = {'members': []}
        assert roster_leaders.cached_only(request, [clan('#A')])['pending'] == ['#A']
        await asyncio.gather(*request.app['roster_leader_jobs'].values())
        assert roster_leaders.cached_only(request, [clan('#A')]) == {'leaders': {}, 'unavailable': [], 'pending': []}
        assert provider.clan_roster.await_count == 2
    asyncio.run(scenario())
