from test_cwl_web_roster import RosterTests
from cwl_web.providers import ProviderUnavailable
from unittest.mock import AsyncMock, patch
import unittest

class DeclarationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=RosterTests.asyncSetUp
    asyncTearDown=RosterTests.asyncTearDown
    auth=RosterTests.auth
    call=RosterTests.call
    signup=RosterTests.signup
    revision=RosterTests.revision

    async def test_location_refresh_and_staff_only(self):
        await self.signup('main','#P2Y')
        url=f'/seasons/{self.sid}/arrival-check'
        self.assertEqual((await self.call('GET',url,self.member)).status,403)
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#P2Y','#R2Y')",(self.sid,))
        data=await (await self.call('GET',url,self.owner)).json()
        self.assertEqual(data['source'],'draft')
        self.assertEqual(data['accounts'][0]['arrival_status'],'arrived')
        self.app['providers'].players['#P2Y']['current_clan_tag']='#J2Y'
        data=await (await self.call('GET',url+'?refresh=1',self.owner)).json()
        self.assertEqual(data['accounts'][0]['arrival_status'],'missing')
        self.assertTrue(data['accounts'][0]['outside_family'])
        self.app['providers'].player=AsyncMock(side_effect=ProviderUnavailable('offline'))
        data=await (await self.call('GET',url+'?refresh=1',self.owner)).json()
        self.assertEqual(data['accounts'][0]['arrival_status'],'unknown')
        self.assertEqual(data['accounts'][0]['current_clan_status'],'stale')

    async def publish(self):
        response = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner, json={
            'revision': await self.revision(), 'acknowledge_unassigned': True, 'joining_instructions': 'Test snapshot'})
        self.assertEqual(response.status, 201)

    async def test_current_signups_default_and_outdated_snapshot_counts(self):
        await self.signup('lazy', '#P2Y')
        await self.publish()
        url = f'/seasons/{self.sid}/arrival-check'
        same = await (await self.call('GET', url+'?source=published', self.owner)).json()
        self.assertFalse(same['publication_outdated'])
        self.assertTrue(same['publication_available'])
        await self.call('DELETE', f'/seasons/{self.sid}/signups/%23P2Y', self.member)
        await self.signup('main', '#Q2Y')
        current = await (await self.call('GET', url, self.owner)).json()
        self.assertEqual(current['source'], 'draft')
        self.assertEqual([a['tag'] for a in current['accounts']], ['#Q2Y'])
        snapshot = await (await self.call('GET', url+'?source=published&refresh=1', self.owner)).json()
        self.assertEqual([a['tag'] for a in snapshot['accounts']], ['#P2Y'])
        self.assertTrue(snapshot['publication_outdated'])
        self.assertEqual(snapshot['removed_since_publication'], 1)
        self.assertEqual(snapshot['added_since_publication'], 1)
        self.assertIsNotNone(snapshot['published_at'])

    async def test_pool_change_marks_snapshot_outdated_without_added_or_removed_accounts(self):
        await self.signup('main', '#P2Y')
        await self.publish()
        response = await self.call('POST', f'/seasons/{self.sid}/signups', self.member, json={
            'pool': 'lazy', 'accounts': [{'tag': '#P2Y', 'prefer_crystal_1_or_lower': False, 'move_from_pool': 'main'}]})
        self.assertEqual(response.status, 200)
        data = await (await self.call('GET', f'/seasons/{self.sid}/arrival-check?source=published', self.owner)).json()
        self.assertTrue(data['publication_outdated'])
        self.assertEqual((data['removed_since_publication'], data['added_since_publication']), (0, 0))

    async def test_missing_publication_and_invalid_source(self):
        url = f'/seasons/{self.sid}/arrival-check'
        data = await (await self.call('GET', url+'?source=published', self.owner)).json()
        self.assertEqual(data['source'], 'draft')
        self.assertFalse(data['publication_available'])
        self.assertFalse(data['publication_outdated'])
        self.assertEqual((await self.call('GET', url+'?source=invalid', self.owner)).status, 400)

    def saved_cwl_group(self, clan_tag, state, *, season_id=None, cycle='2026-12'):
        with self.app['store'].tx() as db:
            db.execute(
                'INSERT INTO participation_group_observations('
                'season_id,cycle,clan_tag,season,state,war_tags_json,members_json,observed_at) '
                "VALUES (?,?,?,?,?,'[]','[]','2026-12-01T15:00:00Z')",
                (season_id or self.sid, cycle, clan_tag, cycle, state))

    def cwl_hosts(self, *clan_tags):
        with self.app['store'].tx() as db:
            for clan_tag in clan_tags:
                db.execute('INSERT INTO clans(tag,name) VALUES (?,?)', (clan_tag, clan_tag))
                db.execute('INSERT INTO lineup(season_id,tag) VALUES (?,?)', (self.sid, clan_tag))

    async def cwl_arrival(self):
        response = await self.call('GET', f'/seasons/{self.sid}/arrival-check', self.owner)
        self.assertEqual(response.status, 200)
        return await response.json()

    async def test_saved_cwl_groups_require_a_resolved_month(self):
        self.cwl_hosts('#R2Y')
        self.saved_cwl_group('#R2Y', 'WAR')
        self.assertEqual((await self.cwl_arrival())['cwl_clans'], [])

    async def test_saved_cwl_groups_without_observations_are_empty(self):
        self.cwl_hosts('#R2Y')
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO manage_campaign_bindings VALUES (?,?)', (self.sid, '2026-12'))
        self.assertEqual((await self.cwl_arrival())['cwl_clans'], [])

    async def test_saved_cwl_groups_preserve_all_states_and_observation_times(self):
        states = dict(zip(('#R2Y', '#J2Y', '#C2Y', '#V2Y'),
                          ('PREPARATION', 'INWAR', 'WAR', 'ENDED')))
        self.cwl_hosts(*states)
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO manage_campaign_bindings VALUES (?,?)', (self.sid, '2026-12'))
        for clan_tag, state in states.items():
            self.saved_cwl_group(clan_tag, state)
        data = await self.cwl_arrival()
        self.assertEqual(data['cwl_clans'], [
            {'clan_tag': clan_tag, 'state': states[clan_tag], 'observed_at': '2026-12-01T15:00:00Z'}
            for clan_tag in sorted(states)])

    async def test_saved_cwl_groups_exclude_other_cycles_seasons_and_unhosted_clans(self):
        self.cwl_hosts('#R2Y', '#J2Y')
        with self.app['store'].tx() as db:
            other_sid = db.execute("INSERT INTO seasons(label) VALUES ('Other season')").lastrowid
            db.execute('INSERT INTO manage_campaign_bindings VALUES (?,?)', (self.sid, '2026-11'))
            db.execute(
                'INSERT INTO participation_sync_settings(season_id,cycle,enabled,updated_by,updated_at) '
                "VALUES (?,? ,1,'fixture','2026-12-01T15:00:00Z')", (self.sid, '2026-12'))
        self.saved_cwl_group('#R2Y', 'WAR')
        self.saved_cwl_group('#J2Y', 'ENDED', cycle='2026-11')
        self.saved_cwl_group('#R2Y', 'PREPARATION', season_id=other_sid)
        self.saved_cwl_group('#C2Y', 'INWAR')
        data = await self.cwl_arrival()
        self.assertEqual(data['cwl_clans'], [
            {'clan_tag': '#R2Y', 'state': 'WAR', 'observed_at': '2026-12-01T15:00:00Z'}])

    async def test_saved_cwl_groups_read_no_provider_and_change_no_saved_rows(self):
        self.cwl_hosts('#R2Y')
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO manage_campaign_bindings VALUES (?,?)', (self.sid, '2026-12'))
        self.saved_cwl_group('#R2Y', 'WAR')
        with self.app['store'].read() as db:
            before = list(db.iterdump())
        provider = self.app['providers']
        provider.player = AsyncMock(side_effect=AssertionError('Unexpected player read'))
        provider.clan = AsyncMock(side_effect=AssertionError('Unexpected clan read'))
        provider.family_clans = AsyncMock(side_effect=AssertionError('Unexpected family read'))
        with patch('cwl_web.roster_locations.enrich', new=AsyncMock()), patch(
                'cwl_web.app._family_tags', new=AsyncMock(return_value=set())):
            data = await self.cwl_arrival()
        self.assertEqual(data['cwl_clans'][0]['state'], 'WAR')
        provider.player.assert_not_awaited()
        provider.clan.assert_not_awaited()
        provider.family_clans.assert_not_awaited()
        with self.app['store'].read() as db:
            self.assertEqual(list(db.iterdump()), before)
