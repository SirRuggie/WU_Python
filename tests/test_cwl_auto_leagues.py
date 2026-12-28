"""Auto-place league metadata failures remain read-only and bounded."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from cwl_web.providers import LiveProviders, ProviderUnavailable
from cwl_web import app as app_module
import test_cwl_web_roster as fixture


class AutoLeagueTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixture.RosterTests.asyncSetUp
    asyncTearDown = fixture.RosterTests.asyncTearDown
    auth = fixture.RosterTests.auth
    call = fixture.RosterTests.call
    revision = fixture.RosterTests.revision
    signup = fixture.RosterTests.signup
    host = fixture.RosterTests.host

    async def setup_host(self):
        await self.signup('main', '#P2Y')
        await self.host('#C2Y', 'main')
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,manual_weight) VALUES(?,'#P2Y',176000) ON CONFLICT(season_id,tag) DO UPDATE SET manual_weight=176000", (self.sid,))
        return {'revision': await self.revision(), 'pool': 'main'}

    def clear_leagues(self):
        self.app['clan_league_cache'].clear()

    def snapshot(self):
        with self.app['store'].tx() as db:
            return list(db.iterdump())

    async def preview(self, body):
        return await self.call('POST', f'/seasons/{self.sid}/roster/auto-preview', self.owner, json=body)

    async def apply(self, body):
        return await self.call('POST', f'/seasons/{self.sid}/roster/auto-apply', self.owner, json=body)

    async def test_missing_stale_and_failed_leagues_block_preview_and_apply_without_write(self):
        body = await self.setup_host()
        for result in ({}, {'cwl_league': ''}, ProviderUnavailable('fixture unavailable')):
            with self.subTest(result=type(result).__name__):
                self.clear_leagues()
                if isinstance(result, Exception):
                    self.providers.clan = AsyncMock(side_effect=result)
                else:
                    self.providers.clan = AsyncMock(return_value=result)
                before = self.snapshot()
                for response in (await self.preview(body), await self.apply({**body, 'placements': [], 'league_revision': 'old'})):
                    self.assertEqual(response.status, 503)
                    self.assertEqual((await response.json())['error'],
                                     'CWL league check unavailable for Host #C2Y. Refresh, then run Auto-place again.')
                self.assertEqual(self.snapshot(), before)
        self.app['clan_league_cache']['#C2Y'] = {
            'expires': time.monotonic() + 30,
            'data': {'cwl_league': 'Master League II', 'cwl_league_stale': True}}
        self.assertEqual((await self.preview(body)).status, 503)

    async def test_slow_leagues_share_the_leader_wait_and_roster_get_does_not_wait(self):
        body = await self.setup_host()
        self.clear_leagues()
        release = asyncio.Event()
        started = []
        async def slow_clan(tag):
            started.append('league')
            await release.wait()
            return {'cwl_league': 'Unranked'}
        async def slow_leaders(tag):
            started.append('leader')
            await release.wait()
            return {'members': []}
        self.providers.clan = slow_clan
        self.providers.clan_roster = slow_leaders
        self.app['roster_leader_cache'].clear()
        from cwl_web import clan_metadata
        original = clan_metadata.resolve_leagues
        async def fast_deadline(request, clans):
            return await original(request, clans, timeout=.04)
        before = self.snapshot()
        with patch.object(clan_metadata, 'resolve_leagues', fast_deadline), patch.object(app_module.roster_leaders, 'WAIT_SECONDS', .04):
            response = await asyncio.wait_for(self.preview(body), .3)
            self.assertEqual(response.status, 503)
        self.assertEqual(set(started), {'leader', 'league'})
        self.assertEqual(before, self.snapshot())
        response = await asyncio.wait_for(self.call('GET', f'/seasons/{self.sid}/roster?background=1', self.owner), .4)
        self.assertEqual(response.status, 200)
        account = (await response.json())['accounts'][0]
        self.assertNotIn('Unranked', account['auto_placement_note'] or '')
        release.set()

    async def test_apply_checks_fresh_league_identity_even_when_plan_does_not_change(self):
        body = await self.setup_host()
        preview = await (await self.preview(body)).json()
        before = self.snapshot()
        self.app['clan_league_cache']['#C2Y']['data']['cwl_league'] = 'Crystal League I'
        response = await self.apply({**body, 'placements': preview['placements'], 'league_revision': preview['league_revision']})
        self.assertEqual(response.status, 409)
        self.assertEqual(before, self.snapshot())
        response = await self.apply({**body, 'placements': preview['placements']})
        self.assertEqual(response.status, 409)

    async def test_explicit_successful_null_official_league_is_unranked(self):
        body = await self.setup_host()
        self.clear_leagues()
        official = LiveProviders(coc_token='fixture', mongo_uri='', routes={})
        official._coc = AsyncMock(return_value={'tag': '#C2Y', 'name': 'Host #C2Y', 'warLeague': None})
        self.providers.clan = official.clan
        response = await self.preview(body)
        self.assertEqual(response.status, 200)
        preview = await response.json()
        self.assertEqual(preview['unranked'], [{'tag': '#C2Y', 'open': 14}])
        self.assertEqual(preview['placements'], [{'tag': '#P2Y', 'assigned_clan_tag': '#C2Y'}])
        response = await self.apply({**body, 'placements': preview['placements'], 'league_revision': preview['league_revision']})
        self.assertEqual(response.status, 200)
        revision = (await response.json())['revision']
        roster = await (await self.call('GET', f'/seasons/{self.sid}/roster?background=1', self.owner)).json()
        response = await self.call('POST', f'/seasons/{self.sid}/roster/undo', self.owner,
                                   json={'revision': revision, 'undo_id': roster['undo']['id']})
        self.assertEqual(response.status, 200)
        with self.app['store'].tx() as db:
            self.assertIsNone(db.execute('SELECT assigned_clan_tag FROM roster_entries WHERE tag=?', ('#P2Y',)).fetchone()[0])

    async def test_balance_reads_no_leagues_and_returns_no_unranked(self):
        body = await self.setup_host()
        self.providers.clan = AsyncMock(side_effect=AssertionError('Balance must not read leagues'))
        self.clear_leagues()
        body.update(mode='balance', tags=['#P2Y'], clan_tags=['#C2Y'])
        response = await self.preview(body)
        self.assertEqual(response.status, 200)
        preview = await response.json()
        self.assertEqual(preview['unranked'], [])
        self.assertIsNone(preview['league_revision'])
        self.providers.clan.assert_not_awaited()
        response = await self.apply({**body, 'placements': preview['placements']})
        self.assertEqual(response.status, 200)
        self.providers.clan.assert_not_awaited()

    async def test_stale_revision_prevents_metadata_reads(self):
        body = await self.setup_host()
        self.providers.clan = AsyncMock(side_effect=AssertionError('stale request must not read leagues'))
        self.clear_leagues()
        response = await self.preview({**body, 'revision': body['revision'] - 1})
        self.assertEqual(response.status, 409)
        self.providers.clan.assert_not_awaited()

    async def test_other_pool_archived_awaiting_and_unsized_hosts_do_not_need_league(self):
        body = await self.setup_host()
        with self.app['store'].tx() as db:
            for tag, pool, capacity, archived in [('#R2Y', 'lazy', 15, 0), ('#G2Y', 'main', None, 0), ('#J2Y', 'main', 15, 1), ('#Y2Y', 'main', 15, 0)]:
                db.execute('INSERT INTO clans(tag,name,archived) VALUES(?,?,?)', (tag, tag, archived))
                db.execute('INSERT INTO lineup(season_id,tag) VALUES(?,?)', (self.sid, tag))
                db.execute('INSERT INTO lineup_rules(season_id,tag,pool,capacity) VALUES(?,?,?,?)', (self.sid, tag, pool, capacity))
        self.providers.family_clans = AsyncMock(return_value={'clans': [{'tag': '#Y2Y', 'type': 'Awaiting'}]})
        self.clear_leagues()
        async def only_eligible(tag):
            self.assertEqual(tag, '#C2Y')
            return {'cwl_league': 'Unranked'}
        self.providers.clan = AsyncMock(side_effect=only_eligible)
        response = await self.preview(body)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())['unranked'], [{'tag': '#C2Y', 'open': 14}])
        self.providers.clan.assert_awaited_once_with('#C2Y')

    async def test_both_pool_request_ignores_sized_host_without_a_pool(self):
        body = await self.setup_host()
        body.pop('pool')
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO clans(tag,name) VALUES('#G2Y','Unconfigured host')")
            db.execute("INSERT INTO lineup(season_id,tag) VALUES(?,'#G2Y')", (self.sid,))
            db.execute("INSERT INTO lineup_rules(season_id,tag,capacity) VALUES(?,'#G2Y',15)", (self.sid,))
        self.clear_leagues()
        async def read_eligible(tag):
            self.assertEqual(tag, '#C2Y')
            return {'cwl_league': 'Unranked'}
        self.providers.clan = AsyncMock(side_effect=read_eligible)
        response = await self.preview(body)
        self.assertEqual(response.status, 200)
        preview = await response.json()
        self.assertEqual(preview['unranked'], [{'tag': '#C2Y', 'open': 14}])
        response = await self.apply({**body, 'placements': preview['placements'], 'league_revision': preview['league_revision']})
        self.assertEqual(response.status, 200)
        self.providers.clan.assert_awaited_once_with('#C2Y')
