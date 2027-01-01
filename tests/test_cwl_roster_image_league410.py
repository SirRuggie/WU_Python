"""League enrichment and fallback through the real automatic image worker."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from cwl_web import roster_image_updates
from cwl_web.providers import ProviderUnavailable
from utils.cwl_roster_image_store import RosterImageStore
import test_cwl_roster_image_updates as automatic
import test_cwl_roster_images as roster_fixtures


class LeagueUpdateTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = roster_fixtures.RosterImageTests.asyncSetUp
    asyncTearDown = roster_fixtures.RosterImageTests.asyncTearDown
    auth = roster_fixtures.RosterImageTests.auth
    call = roster_fixtures.RosterImageTests.call
    signup = roster_fixtures.RosterImageTests.signup
    revision = roster_fixtures.RosterImageTests.revision
    host = roster_fixtures.RosterImageTests.host
    publish = roster_fixtures.RosterImageTests.publish
    setup_post = automatic.AutomaticImageDeliveryTests.setup_post
    prepared = automatic.AutomaticImageDeliveryTests.prepared
    run_job = automatic.AutomaticImageDeliveryTests.run_job

    async def prepare(self, *, update=False, old_league='Master League III'):
        storage = await self.prepared(sequence=True)
        self.rendered = []
        if update:
            receipt, acquired = storage.claim(
                self.sid, 'main', '#C2Y', 1, '1' * 24, 'post', automatic.CHANNEL, None,
                {'payload': {'allowed_mentions': {'parse': []}}, 'season_label': 'Fixture',
                 'name': 'Fixture clan', 'league': old_league}, 'sender',
                announcement_channel=automatic.CHANNEL,
            )
            self.assertTrue(acquired)
            storage.finish(receipt, 'posted', '987654321098765432')
            await self.republish_unchanged()
        self.app.get('clan_league_cache', {}).clear()
        return storage

    async def republish_unchanged(self):
        response = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner,
                                   json={'revision': await self.revision(), 'acknowledge_unassigned': True,
                                         'joining_instructions': ''})
        self.assertEqual(response.status, 201)

    def render_group(self, season, publication, group, page):
        self.rendered.append(deepcopy(group))
        return b'fixture-png'

    async def run_league_job(self, storage, league=None, *, unavailable=False):
        lookup = AsyncMock(side_effect=ProviderUnavailable('Fixture unavailable') if unavailable else None,
                           return_value={'tag': '#C2Y', 'name': 'Fixture clan', 'cwl_league': league})
        self.app['providers'].clan = lookup
        with patch('cwl_web.roster_images.render', self.render_group):
            await self.run_job(storage)
        state = storage.image_update(self.sid, 'main')
        self.assertEqual(state['state'], 'complete', state)
        return lookup

    def frozen(self, storage):
        current = storage.current(self.sid, 'main', '#C2Y')
        return json.loads(storage.receipt(current['request_id'])['payload_json'])

    def history(self, storage, league, *, version=2, pool='main', clan='#C2Y', season=None, status='posted'):
        with storage.store.tx() as db:
            count = db.execute('SELECT COUNT(*) FROM roster_image_requests').fetchone()[0]
            db.execute('INSERT INTO roster_image_requests '
                       '(request_id,operation,season_id,pool,clan_tag,target_version,channel_id,message_id,payload_json,status,actor_id) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (f'{count + 100:024x}', 'update', self.sid if season is None else season,
                        pool, clan, version, automatic.CHANNEL, '987654321098765499',
                        json.dumps({'league': league}), status, 'fixture'))

    async def test_automatic_update_freezes_and_renders_live_league(self):
        storage = await self.prepare(update=True)
        lookup = await self.run_league_job(storage, 'Master League II')
        lookup.assert_awaited_once_with('#C2Y')
        self.assertEqual(self.frozen(storage)['league'], 'Master League II')
        self.assertEqual(self.rendered[-1]['league'], 'Master League II')
        self.assertEqual(storage.current(self.sid, 'main', '#C2Y')['status'], 'posted')
        self.assertEqual(self.sent[-1][0], 'PATCH')

    async def test_automatic_new_post_freezes_and_renders_live_league(self):
        storage = await self.prepare()
        lookup = await self.run_league_job(storage, 'Master League II')
        lookup.assert_awaited_once_with('#C2Y')
        self.assertEqual(self.frozen(storage)['league'], 'Master League II')
        self.assertEqual(self.rendered[-1]['league'], 'Master League II')
        self.assertEqual(self.sent[-1][0], 'POST')

    async def test_automatic_unranked_is_a_real_league(self):
        storage = await self.prepare()
        await self.run_league_job(storage, 'Unranked')
        self.assertEqual(self.frozen(storage)['league'], 'Unranked')
        self.assertEqual(self.rendered[-1]['league'], 'Unranked')

    async def test_automatic_lookup_failure_uses_last_posted_league(self):
        storage = await self.prepare(update=True, old_league='Master League III')
        await self.run_league_job(storage, unavailable=True)
        self.assertEqual(self.frozen(storage)['league'], 'Master League III')
        self.assertEqual(self.rendered[-1]['league'], 'Master League III')

    async def test_automatic_newest_unavailable_record_does_not_hide_real_league(self):
        storage = await self.prepare(update=True, old_league='Master League III')
        self.history(storage, 'League unavailable', version=2)
        self.history(storage, '', version=3)
        await self.run_league_job(storage, unavailable=True)
        self.assertEqual(self.frozen(storage)['league'], 'Master League III')
        self.assertEqual(self.rendered[-1]['league'], 'Master League III')

    async def test_automatic_lookup_timeout_uses_last_posted_league(self):
        storage = await self.prepare(update=True, old_league='Crystal League I')
        self.app['providers'].clan = AsyncMock(side_effect=TimeoutError('Fixture timeout'))
        with patch('cwl_web.roster_images.render', self.render_group):
            await self.run_job(storage)
        self.assertEqual(self.frozen(storage)['league'], 'Crystal League I')
        self.assertEqual(self.rendered[-1]['league'], 'Crystal League I')

    async def test_manual_lookup_failure_uses_saved_league(self):
        from cwl_web.roster_image_posts import execute_delivery
        storage = await self.prepare(update=True, old_league='Crystal League I')
        self.app['providers'].clan = AsyncMock(side_effect=ProviderUnavailable('Fixture unavailable'))
        with patch('cwl_web.roster_images.render', self.render_group), \
             patch('cwl_web.roster_image_posts.discord', self.fake):
            response = await execute_delivery(SimpleNamespace(app=self.app), actor={'user_id':'fixture'},
                sid=self.sid, pool='main', clan='#C2Y', version=2, nonce='d'*24, operation='update')
        self.assertEqual(response.status,200)
        self.assertEqual(self.frozen(storage)['league'],'Crystal League I')
        self.assertEqual(self.rendered[-1]['league'],'Crystal League I')

    async def test_no_usable_league_still_delivers(self):
        storage = await self.prepare()
        await self.run_league_job(storage, unavailable=True)
        self.assertEqual(self.frozen(storage)['league'], 'League unavailable')
        self.assertEqual(storage.current(self.sid, 'main', '#C2Y')['status'], 'posted')

    async def test_newest_real_league_ignores_other_scopes_and_nonposted_rows(self):
        storage = await self.prepare(update=True, old_league='Crystal League I')
        self.history(storage, 'Master League II', version=2)
        self.history(storage, 'Wrong pool', version=99, pool='lazy')
        self.history(storage, 'Wrong clan', version=100, clan='#Q2Y')
        self.history(storage, 'Not posted', version=101, status='failed')
        with storage.store.tx() as db:
            db.execute("INSERT INTO seasons(id,label,status,signup_open) VALUES(?, 'Other season','draft',0)", (self.sid + 100,))
        self.history(storage, 'Wrong season', version=102, season=self.sid + 100)
        await self.run_league_job(storage, unavailable=True)
        self.assertEqual(self.frozen(storage)['league'], 'Master League II')

    async def retry_frozen(self, status):
        from cwl_web.roster_image_posts import execute_delivery
        storage = await self.prepare(update=True)
        self.history(storage, 'Frozen League', version=2, status=status)
        with storage.store.tx() as db:
            row = db.execute('SELECT request_id FROM roster_image_requests WHERE status=?', (status,)).fetchone()
            db.execute("UPDATE roster_image_requests SET operation='update',payload_json=? WHERE request_id=?",
                       (json.dumps({'payload': {'allowed_mentions': {'parse': []}}, 'season_label': 'Fixture',
                                    'name': 'Frozen clan', 'league': 'Frozen League'}), row['request_id']))
            db.execute('UPDATE roster_image_posts SET status=?,request_id=? WHERE season_id=?',
                       (status,row['request_id'],self.sid))
        with patch('cwl_web.roster_images.metadata', AsyncMock(side_effect=AssertionError('Frozen retry looked up metadata'))), \
             patch('cwl_web.roster_images.render', self.render_group), \
             patch('cwl_web.roster_image_posts.discord', self.fake):
            response = await execute_delivery(SimpleNamespace(app=self.app),actor={'user_id':'fixture'},sid=self.sid,
                pool='main',clan='#C2Y',version=2,nonce=('a' if status=='failed' else 'b')*24,
                operation='update',before_call=AsyncMock())
        self.assertEqual(response.status,200)
        self.assertEqual(self.rendered[-1]['league'],'Frozen League')

    async def test_same_version_failed_retry_uses_frozen_text(self):
        await self.retry_frozen('failed')

    async def test_same_version_uncertain_retry_uses_frozen_text(self):
        await self.retry_frozen('uncertain')

    async def manual_post_retry(self, mode):
        from cwl_web.roster_image_posts import execute_delivery
        await self.setup_post()
        self.rendered = []
        self.app.get('clan_league_cache', {}).clear()
        lookup = AsyncMock(return_value={'tag':'#C2Y','cwl_league':'Master League II'})
        self.app['providers'].clan = lookup
        async def deliver(nonce, confirm=False):
            return await execute_delivery(SimpleNamespace(app=self.app), actor={'user_id':'fixture'},
                sid=self.sid,pool='main',clan='#C2Y',version=1,nonce=nonce*24,
                operation='post',confirm_duplicate=confirm)
        with patch('cwl_web.roster_images.render',self.render_group), \
             patch('cwl_web.roster_image_posts.discord',self.fake):
            self.mode = mode
            first = await deliver('a')
            self.assertEqual(first.status,429 if mode=='429' else 503)
            self.mode = None
            self.app.get('clan_league_cache', {}).clear()
            lookup.return_value = {'tag':'#C2Y','cwl_league':'Master League III'}
            if mode=='timeout':
                with self.assertRaises(Exception) as refused:
                    await deliver('b')
                self.assertEqual(refused.exception.status,409)
                self.assertEqual(len(self.sent),1)
            second = await deliver('c', mode=='timeout')
            self.assertEqual(second.status,200)
        lookup.assert_awaited_once_with('#C2Y')
        self.assertEqual([group['league'] for group in self.rendered],['Master League II','Master League II'])
        storage = RosterImageStore(self.app['store'])
        self.assertEqual(self.frozen(storage)['league'],'Master League II')

    async def test_manual_post_rate_limit_retry_keeps_frozen_league(self):
        await self.manual_post_retry('429')

    async def test_manual_uncertain_post_retry_requires_consent_and_keeps_frozen_league(self):
        await self.manual_post_retry('timeout')

    async def test_last_posted_league_uses_chronology_before_version(self):
        storage = await self.prepare(update=True,old_league='Crystal League I')
        self.history(storage,'Master League I',version=5)
        with storage.store.tx() as db:
            db.execute("UPDATE roster_image_requests SET updated_at='2027-01-01 00:00:00'")
        self.history(storage,'Master League III',version=1)
        await self.run_league_job(storage,unavailable=True)
        self.assertEqual(self.frozen(storage)['league'],'Master League III')

    async def test_publication_change_during_lookup_prevents_discord_write(self):
        storage = await self.prepare(update=True)
        async def changed(tag):
            with storage.store.tx() as db:
                db.execute("UPDATE roster_publications SET withdrawn_at='fixture change' WHERE season_id=? AND version=2",(self.sid,))
            return {'tag':tag,'name':'Fixture','cwl_league':'Master League II'}
        self.app['providers'].clan = changed
        with patch('cwl_web.roster_images.render',self.render_group):
            await self.run_job(storage)
        self.assertEqual(self.sent,[])

    async def test_unchanged_republish_edits_same_image_id_without_new_post(self):
        storage = await self.prepare(update=True)
        before = storage.current(self.sid,'main','#C2Y')['message_id']
        await self.run_league_job(storage,'Master League II')
        self.assertEqual(storage.current(self.sid,'main','#C2Y')['message_id'],before)
        self.assertEqual([method for method,_,_ in self.sent],['PATCH'])
        payload=json.loads(self.sent[0][2]['data']._fields[0][2])
        self.assertEqual(payload['allowed_mentions'],{'parse':[]})
