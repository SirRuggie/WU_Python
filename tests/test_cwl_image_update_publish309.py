"""Real publication routes queue image work without any Discord call."""
from contextlib import asynccontextmanager
import unittest
from unittest.mock import AsyncMock, patch

import test_cwl_web_roster as fixtures
import test_cwl_roster_images as image_fixtures

from cwl_web.app import _bump

CHANNEL = '123456789012345678'
MESSAGE = '987654321098765432'


class PublicationImageIntentTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.RosterTests.asyncSetUp
    asyncTearDown = fixtures.RosterTests.asyncTearDown
    auth = fixtures.RosterTests.auth
    call = fixtures.RosterTests.call
    signup = fixtures.RosterTests.signup
    revision = fixtures.RosterTests.revision
    host = fixtures.RosterTests.host
    publish = image_fixtures.RosterImageTests.publish

    async def prepare_republish(self):
        await self.publish()
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO manage_campaign_bindings VALUES(?,'2026-12')", (self.sid,))
            db.execute("UPDATE signups SET player_name='New fixture name' WHERE season_id=?", (self.sid,))
            _bump(db, self.sid)
        self.body = dict(revision=await self.revision(), acknowledge_unassigned=True, joining_instructions='')

    async def test_confirmed_native_announcement_queues_in_publication_transaction(self):
        await self.prepare_republish()
        bridge = dict(status='sent', receipt=dict(status='sent', occurrence_id='2026-12|roster|main', channel_id=CHANNEL, message_id=MESSAGE))
        @asynccontextmanager
        async def mongo(_request):
            yield object()
        reader = AsyncMock(side_effect=lambda _mongo, _guild, _cycle, pool: bridge if pool == 'main' else None)
        with patch('cwl_web.manage_bridge._mongo', mongo), patch('utils.cwl_web_bridge.get_roster_send_status', reader):
            preview = await (await self.call('GET', f'/seasons/{self.sid}/publication', self.owner)).json()
            self.assertEqual(preview['announced_pools'], ['main'])
            response = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner, json=self.body)
            self.assertEqual(response.status, 201)
            result = await response.json()
            replay = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner, json=self.body)
            self.assertEqual(replay.status, 200)
        self.assertEqual(result['image_update_queued_pools'], ['main'])
        self.assertEqual(result['image_update_confirmation_pending_pools'], [])
        self.assertEqual(self.app['store'].one('SELECT COUNT(*) n FROM roster_image_update_intents')['n'], 1)
        row = self.app['store'].one('SELECT * FROM roster_image_update_intents')
        self.assertEqual(row['target_version'], 2)
        self.assertEqual(row['actor_id'], '505227988229554179')
        self.assertEqual(row['announcement_message_id'], MESSAGE)
        self.assertEqual(self.app['store'].one('SELECT COUNT(*) n FROM roster_image_requests')['n'], 0)

    async def test_native_outage_keeps_publish_available_and_marks_confirmation_pending(self):
        await self.prepare_republish()
        @asynccontextmanager
        async def unavailable(_request):
            raise RuntimeError('fixture unavailable')
            yield
        with patch('cwl_web.manage_bridge._mongo', unavailable):
            response = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner, json=self.body)
        self.assertEqual(response.status, 201)
        result = await response.json()
        self.assertEqual(result['image_update_queued_pools'], [])
        self.assertEqual(result['image_update_confirmation_pending_pools'], ['lazy', 'main'])
        self.assertEqual(self.app['store'].one('SELECT COUNT(*) n FROM roster_image_update_intents WHERE confirmation_pending=1')['n'], 2)
        self.assertEqual(self.app['store'].one('SELECT COUNT(*) n FROM roster_image_requests')['n'], 0)

    async def test_republish_after_withdrawal_still_checks_native_only_announcement(self):
        await self.prepare_republish()
        with self.app['store'].tx() as db:
            db.execute("UPDATE roster_publications SET withdrawn_at='2026-12-01T01:00:00Z' WHERE season_id=?", (self.sid,))
        bridge = dict(status='sent', receipt=dict(status='sent', occurrence_id='2026-12|roster|main', channel_id=CHANNEL, message_id=MESSAGE))
        @asynccontextmanager
        async def mongo(_request):
            yield object()
        reader = AsyncMock(side_effect=lambda _mongo, _guild, _cycle, pool: bridge if pool == 'main' else None)
        with patch('cwl_web.manage_bridge._mongo', mongo), patch('utils.cwl_web_bridge.get_roster_send_status', reader):
            preview = await (await self.call('GET', f'/seasons/{self.sid}/publication', self.owner)).json()
            self.assertEqual(preview['announced_pools'], ['main'])
            response = await self.call('POST', f'/seasons/{self.sid}/publication', self.owner, json=self.body)
        self.assertEqual(response.status, 201)
        result = await response.json()
        self.assertEqual(result['image_update_queued_pools'], ['main'])
        self.assertEqual(result['image_update_confirmation_pending_pools'], [])
        self.assertEqual(self.app['store'].one('SELECT target_version FROM roster_image_update_intents')['target_version'], 2)
        self.assertEqual(self.app['store'].one('SELECT COUNT(*) n FROM roster_image_requests')['n'], 0)
