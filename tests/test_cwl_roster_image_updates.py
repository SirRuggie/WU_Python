"""Automatic image updates use synthetic publications and injected Discord."""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import web

from cwl_web import roster_image_updates as updates
from utils.cwl_roster_image_store import ImageConflict


def job(**changes):
    return dict(season_id=5, pool='main', target_version=6, actor_id='staff',
                sequence_id='seq', channel_id='123456789012345678',
                owner_token='owner', state='running', step=0, total=1, plan_json=None) | changes


class Storage:
    def __init__(self, steps):
        self.steps = deepcopy(steps)
        self.job = job()
        self.current = True
        self.results = []
        self.store = NS(run_writer=self.write)

    async def write(self, operation):
        return operation()

    def claim_image_update(self, *args):
        return deepcopy(self.job)

    def image_update_current(self, saved):
        return self.current

    def plan_image_update(self, saved, plan):
        self.job.update(plan_json=json.dumps(plan), total=len(plan))
        return deepcopy(self.job)

    def begin_image_update_step(self, saved, request, clan):
        return self.current

    def finish_image_update_step(self, saved, status, error=None):
        self.results.append((status, error))
        if status in ('posted', 'dropped'):
            self.job['step'] += 1

    def finish_image_update(self, saved, status='complete', error=None):
        self.results.append((status, error))

    def image_update(self, *args):
        return deepcopy(self.job)

    def resume_image_update(self, *args):
        self.results.append(('retry', None))


def worker(storage):
    with patch.object(updates, 'RosterImageStore', return_value=storage):
        result = updates.ImageUpdateWorker({'store': object()}, AsyncMock(return_value=True))
    return result


def test_orders_existing_drops_new_and_converts_closing_once():
    current = [
        dict(tag='#A', name='Existing', pool='main', capacity=30, accounts=[]),
        dict(tag='#B', name='New one', pool='main', capacity=15, accounts=[]),
        dict(tag='#C', name='New two', pool='main', capacity=15, accounts=[]),
    ]
    prior = [dict(clan_tag='#A', pool='main', status='posted', message_id='1', posted_version=5),
             dict(clan_tag='#D', pool='main', status='posted', message_id='2', posted_version=5)]
    storage = NS(publication=lambda *args: object(), posts=lambda sid: {'posts': prior},
                 closing_receipt=lambda seq: dict(status='posted', channel_id='123456789012345678'))
    with patch.object(updates, 'groups_for', return_value=({}, {}, {c['tag']: c for c in current})):
        plan = updates.plan_steps(storage, job())
    assert [item['kind'] for item in plan] == ['update', 'drop', 'post', 'post', 'closing']
    assert [item.get('convert_closing', False) for item in plan] == [False, False, True, False, False]
    assert len(set(item['request_id'] for item in plan)) == len(plan)


def test_legacy_destination_has_no_closing_step():
    clan = dict(tag='#B', name='New one', pool='main', capacity=15, accounts=[])
    storage = NS(publication=lambda *args: object(), posts=lambda sid: {'posts': []},
                 closing_receipt=lambda seq: None)
    with patch.object(updates, 'groups_for', return_value=({}, {}, {'#B': clan})):
        plan = updates.plan_steps(storage, job(sequence_id=None))
    assert [item['kind'] for item in plan] == ['post']
    assert 'convert_closing' not in plan[0]


@pytest.mark.parametrize('state', ['sending', 'uncertain'])
def test_uncertain_prior_delivery_prevents_new_plan(state):
    storage = NS(publication=lambda *args: object(),
                 posts=lambda sid: {'posts': [dict(clan_tag='#A', pool='main', status=state)]})
    with patch.object(updates, 'groups_for', return_value=({}, {}, {})), pytest.raises(ImageConflict):
        updates.plan_steps(storage, job())


def test_publisher_rechecked_and_stale_snapshot_refused():
    async def scenario():
        storage = Storage([])
        result = worker(storage)
        await result.guard(job())
        result.authorize.assert_awaited_once()
        storage.current = False
        with pytest.raises(web.HTTPConflict):
            await result.guard(job())
        assert result.authorize.await_count == 1
        storage.current = True
        result.authorize.return_value = False
        with pytest.raises(web.HTTPForbidden):
            await result.guard(job())
    asyncio.run(scenario())


def test_one_step_at_a_time_stops_at_unknown_and_never_retries():
    async def scenario():
        steps = [dict(kind='update', clan_tag='#A', name='First', request_id='a'*24),
                 dict(kind='update', clan_tag='#B', name='Second', request_id='b'*24)]
        storage = Storage(steps)
        result = worker(storage)
        result.deliver = AsyncMock(return_value={'status': 'uncertain', 'error': 'Check Discord'})
        with patch.object(updates, 'plan_steps', return_value=steps):
            await result.advance(job())
        result.deliver.assert_awaited_once()
        assert storage.results == [('uncertain', 'Check Discord')]
    asyncio.run(scenario())


def test_new_publish_after_confirmed_request_stops_before_next_call():
    async def scenario():
        steps = [dict(kind='update', clan_tag='#A', name='First', request_id='a'*24),
                 dict(kind='update', clan_tag='#B', name='Second', request_id='b'*24)]
        storage = Storage(steps)
        result = worker(storage)
        async def changed(*args):
            storage.current = False
            return {'status': 'posted'}
        result.deliver = AsyncMock(side_effect=changed)
        with patch.object(updates, 'plan_steps', return_value=steps):
            await result.advance(job())
        assert result.deliver.await_count == 1
        assert storage.results[0] == ('posted', None)
        assert storage.results[-1][0] == 'superseded'
    asyncio.run(scenario())


import unittest
import test_cwl_roster_image_posts as image_fixtures
import test_cwl_roster_images as roster_fixtures
from utils.cwl_roster_image_store import RosterImageStore, enqueue_image_updates

CHANNEL = '123456789012345678'
ANNOUNCEMENT = '987654321098765400'
CLOSING = '987654321098765401'
SEQUENCE = 'e' * 24


class AutomaticImageDeliveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = roster_fixtures.RosterImageTests.asyncSetUp
    asyncTearDown = roster_fixtures.RosterImageTests.asyncTearDown
    auth = roster_fixtures.RosterImageTests.auth
    call = roster_fixtures.RosterImageTests.call
    signup = roster_fixtures.RosterImageTests.signup
    revision = roster_fixtures.RosterImageTests.revision
    host = roster_fixtures.RosterImageTests.host
    publish = roster_fixtures.RosterImageTests.publish
    setup_post = image_fixtures.ImagePostTests.setup_post

    async def prepared(self, *, sequence=True):
        await self.setup_post()
        storage = RosterImageStore(self.app['store'])
        with storage.store.tx() as db:
            db.execute("UPDATE manage_campaign_bindings SET cycle='2026-12' WHERE season_id=?", (self.sid,))
            if sequence:
                db.execute("INSERT INTO roster_image_sequences(sequence_id,season_id,pool,cycle,target_version,generation,channel_id,actor_id,plan_json,status,announcement_message_id) VALUES(?,?,'main','2026-12',1,'g',?,'sender','{}','complete',?)",
                           (SEQUENCE, self.sid, CHANNEL, ANNOUNCEMENT))
                db.execute("INSERT INTO roster_image_sequence_closing(sequence_id,request_id,channel_id,payload_json,message_id,status) VALUES(?,?,?,?,?,'posted')",
                           (SEQUENCE, 'f'*24, CHANNEL, json.dumps({'allowed_mentions': {'parse': []}}), CLOSING))
            bridge = {'main': dict(status='sent', cycle='2026-12', pool='main',
                receipt=dict(status='sent', occurrence_id='2026-12|roster|main',
                             channel_id=CHANNEL, message_id=ANNOUNCEMENT))}
            enqueue_image_updates(db, self.sid, 1, 'publisher', bridge)
        return storage

    async def run_job(self, storage, fake=None):
        result = updates.ImageUpdateWorker(self.app, AsyncMock(return_value=True))
        async def normal(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                return {'id': path.rsplit('/', 1)[-1]}
            return await self.fake(request, method, path, **kwargs)
        with patch('cwl_web.roster_image_posts.discord', fake or normal), patch.object(updates, 'discord', fake or normal):
            await result.advance(storage.image_update(self.sid, 'main'))
        return result

    async def test_posts_include_nonempty_per_pool_image_update_status(self):
        storage = await self.prepared()
        response = await self.call('GET', f'/seasons/{self.sid}/roster-image-posts', self.owner)
        self.assertEqual(response.status, 200)
        payload = await response.json()
        self.assertEqual(payload['image_updates'], {
            'main': storage.image_update_status(self.sid, 'main'), 'lazy': None})
        self.assertEqual(payload['image_updates']['main']['state'], 'queued')

    async def test_posts_omit_suppressed_unannounced_completion(self):
        storage = await self.prepared(sequence=False)
        with storage.store.tx() as db:
            db.execute("UPDATE roster_image_update_intents SET state='complete',announcement_message_id=NULL WHERE season_id=?", (self.sid,))
        self.assertIsNone(storage.image_update_status(self.sid, 'main'))
        response = await self.call('GET', f'/seasons/{self.sid}/roster-image-posts', self.owner)
        self.assertEqual(response.status, 200)
        self.assertNotIn('image_updates', await response.json())

    async def test_conversion_keeps_announcement_then_new_clan_then_closing(self):
        storage = await self.prepared()
        await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'POST'])
        self.assertTrue(self.sent[0][1].endswith('/'+CLOSING))
        for _, path, kwargs in self.sent:
            self.assertNotIn(ANNOUNCEMENT, path)
            payload = kwargs.get('json') or json.loads(kwargs['data']._fields[0][2])
            self.assertEqual(payload['allowed_mentions'], {'parse': []})
            self.assertIs(kwargs['allow_redirects'], False)
        self.assertEqual(storage.store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'], 1)
        self.assertEqual(storage.current(self.sid, 'main', '#C2Y')['message_id'], CLOSING)

    async def test_conversion_10008_posts_new_clan_and_new_closing(self):
        storage = await self.prepared()
        from cwl_web.server_management import DiscordItemNotFound
        async def fake(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                raise DiscordItemNotFound(10008)
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, fake)
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'POST', 'POST'])
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')

    async def test_deleted_closing_replacement_rate_limit_resumes_as_post(self):
        storage = await self.prepared()
        from cwl_web.server_management import DiscordItemNotFound
        failed = False
        async def limited(request, method, path, **kwargs):
            nonlocal failed
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                raise DiscordItemNotFound(10008)
            if method == 'POST' and not failed:
                failed = True
                self.sent.append((method, path, kwargs))
                raise web.HTTPTooManyRequests(text=json.dumps({'retry_after': 0.001}))
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, limited)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'queued')
        plan = json.loads(storage.image_update(self.sid, 'main')['plan_json'])
        self.assertFalse(plan[0].get('convert_closing'))
        await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'POST', 'POST', 'POST'])
        self.assertEqual(storage.store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'], 1)

    async def test_conversion_other404_preserves_closing_and_stops(self):
        storage = await self.prepared()
        from cwl_web.server_management import DiscordItemNotFound
        original = storage.closing_receipt(SEQUENCE)
        async def fake(request, method, path, **kwargs):
            if method == 'PATCH':
                raise DiscordItemNotFound(10003)
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, fake)
        self.assertEqual(storage.closing_receipt(SEQUENCE), original)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'stopped')

    async def test_newer_publish_stops_confirmed_original_before_closing(self):
        from cwl_web.roster_sequence_jobs import SequenceJobs
        storage = await self.prepared()
        with storage.store.tx() as db:
            db.execute('DELETE FROM roster_image_update_intents')
            db.execute('DELETE FROM roster_image_sequence_closing')
            db.execute("UPDATE roster_image_sequences SET status='ready',plan_json=?",
                       (json.dumps({'clans': [], 'closing': {'request_id': 'c'*24,
                           'payload': {'content': 'Closing', 'allowed_mentions': {'parse': []}}}}),))
            db.execute("INSERT INTO roster_publications(season_id,version,revision,published_by,published_at,joining_instructions,assigned_count,unassigned_count,clans_json) SELECT season_id,2,revision,'next','now',joining_instructions,assigned_count,unassigned_count,clans_json FROM roster_publications WHERE season_id=? AND version=1",
                       (self.sid,))
            enqueue_image_updates(db, self.sid, 2, 'next-publisher')
        jobs = SequenceJobs(self.app)
        jobs.authorized = AsyncMock(return_value=True)
        with patch('cwl_web.roster_sequence_transport.discord', self.fake):
            await jobs.advance(SEQUENCE)
        self.assertEqual(self.sent, [])
        self.assertEqual(storage.sequence(SEQUENCE)['status'], 'stopped')
        self.assertEqual(storage.pending_image_updates()[0]['target_version'], 2)

    async def test_removed_publish_access_after_lookup_prevents_image_write(self):
        storage = await self.prepared()
        original = storage.closing_receipt(SEQUENCE)
        result = updates.ImageUpdateWorker(self.app, AsyncMock(side_effect=[True, True, True, False]))
        with patch('cwl_web.roster_image_posts.discord', self.fake), patch.object(updates, 'discord', self.fake):
            await result.advance(storage.image_update(self.sid, 'main'))
        self.assertEqual(self.sent, [])
        self.assertEqual(storage.closing_receipt(SEQUENCE), original)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'stopped')
        self.assertIn('Publish permission', storage.image_update(self.sid, 'main')['error'])

    async def test_failed_conversion_retry_edits_the_same_closing_once(self):
        storage = await self.prepared()
        async def refused(request, method, path, **kwargs):
            if method == 'PATCH':
                raise web.HTTPForbidden(text='Fixture refused')
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, refused)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'stopped')
        await storage.store.run_writer(lambda: storage.resume_image_update(self.sid, 'main', 1, 'retry-staff'))
        await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual(self.sent[0][0:2], ('PATCH', f'/channels/{CHANNEL}/messages/{CLOSING}'))
        self.assertEqual(storage.store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'], 1)

    async def test_uncertain_automatic_closing_requires_explicit_duplicate_consent(self):
        storage = await self.prepared()
        async def uncertain(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                return {'id': path.rsplit('/', 1)[-1]}
            if method == 'POST':
                self.sent.append((method, path, kwargs))
                raise TimeoutError('Fixture outcome unknown')
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, uncertain)
        status = storage.image_update_status(self.sid, 'main')
        self.assertEqual(status['state'], 'uncertain')
        self.assertTrue(status['closing_recovery_required'])
        body = {'version': 1, 'recovery_revision': status['recovery_revision'], 'confirm_duplicate': False}
        path = f'/seasons/{self.sid}/roster-image-update/main/recover-closing'
        self.assertEqual((await self.call('POST', path, self.owner, json=body)).status, 400)
        body['confirm_duplicate'] = True
        response = await self.call('POST', path, self.owner, json=body)
        self.assertEqual(response.status, 202)
        self.assertEqual((await self.call('POST', path, self.owner, json=body)).status, 409)
        self.assertEqual(storage.image_update(self.sid, 'main')['actor_id'], 'publisher')
        await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'POST', 'POST'])

    async def test_uncertain_conversion_manual_update_advances_without_repost(self):
        storage = await self.prepared()
        async def unknown(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                raise TimeoutError('Fixture conversion outcome unknown')
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, unknown)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'uncertain')
        async def checked(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                return {'id': CLOSING}
            return await self.fake(request, method, path, **kwargs)
        with patch('cwl_web.roster_image_posts.discord', checked):
            response = await self.call('POST', f'/seasons/{self.sid}/roster-image-posts/%23C2Y/update',
                self.owner, json={'pool': 'main', 'version': 1, 'request_id': 'd'*24})
        self.assertEqual(response.status, 200, await response.text())
        storage.reconcile_image_updates(sid=self.sid)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'queued')
        self.assertIsNone(storage.closing_receipt(SEQUENCE))
        await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'PATCH', 'POST'])

    async def test_conversion_manual_recovery_deleted_message_never_posts(self):
        storage = await self.prepared()
        async def unknown(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                raise TimeoutError('Fixture conversion outcome unknown')
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, unknown)
        from cwl_web.server_management import DiscordItemNotFound
        async def deleted(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                raise DiscordItemNotFound(10008)
            return await self.fake(request, method, path, **kwargs)
        with patch('cwl_web.roster_image_posts.discord', deleted):
            response = await self.call('POST', f'/seasons/{self.sid}/roster-image-posts/%23C2Y/update',
                self.owner, json={'pool': 'main', 'version': 1, 'request_id': 'd'*24})
        self.assertEqual(response.status, 400)
        self.assertEqual(storage.current(self.sid, 'main', '#C2Y')['status'], 'failed')
        self.assertEqual([item[0] for item in self.sent], ['PATCH', 'PATCH'])

    async def test_send_only_staff_retry_preserves_publisher_authorization(self):
        storage = await self.prepared()
        async def refused(request, method, path, **kwargs):
            if method == 'PATCH':
                raise web.HTTPForbidden(text='Fixture refused')
            return await self.fake(request, method, path, **kwargs)
        await self.run_job(storage, refused)
        headers = self.auth('retry-staff')
        scopes = lambda request, user: {'cwl_send'}
        with patch('cwl_web.app.request_scopes', scopes), patch('cwl_web.access_control.request_scopes', scopes):
            response = await self.call('POST', f'/seasons/{self.sid}/roster-image-update/main/retry',
                                       headers, json={'version': 1})
        self.assertEqual(response.status, 200)
        self.assertEqual(storage.image_update(self.sid, 'main')['actor_id'], 'publisher')
        result = updates.ImageUpdateWorker(self.app, AsyncMock(
            side_effect=lambda item: item['actor_id'] == 'publisher'))
        async def normal(request, method, path, **kwargs):
            if method == 'PATCH':
                self.sent.append((method, path, kwargs))
                return {'id': path.rsplit('/', 1)[-1]}
            return await self.fake(request, method, path, **kwargs)
        with patch('cwl_web.roster_image_posts.discord', normal), patch.object(updates, 'discord', normal):
            await result.advance(storage.image_update(self.sid, 'main'))
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')

    async def test_legacy_new_clan_uses_resolved_image_destination(self):
        storage = await self.prepared(sequence=False)
        image_channel = '222222222222222222'
        resolver = AsyncMock(return_value=image_channel)
        with patch('cwl_web.roster_image_destination.new_post_destination', resolver):
            await self.run_job(storage)
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')
        self.assertEqual(self.sent[0][0:2], ('POST', f'/channels/{image_channel}/messages'))
        self.assertEqual(len(self.sent), 1)
        self.assertNotEqual(image_channel, CHANNEL)
        self.assertEqual(resolver.await_count, 2)

    async def test_legacy_pool_posts_no_closing_and_no_announcement(self):
        storage = await self.prepared(sequence=False)
        with patch('cwl_web.roster_image_destination.new_post_destination', AsyncMock(return_value=CHANNEL)):
            await self.run_job(storage)
        self.assertEqual([item[0] for item in self.sent], ['POST'])
        self.assertEqual(storage.image_update(self.sid, 'main')['state'], 'complete')


def test_new_publish_before_plan_settles_original_owned_run():
    async def scenario():
        storage = Storage([])
        result = worker(storage)
        original = storage.claim_image_update
        def supersede(*args):
            claimed = original(*args)
            storage.current = False
            return claimed
        storage.claim_image_update = supersede
        storage.image_update = lambda *args: {**storage.job, 'owner_token': 'newer', 'target_version': 7}
        await result.advance(job())
        assert storage.results[-1][0] == 'superseded'
    asyncio.run(scenario())


def test_plan_failure_stops_owned_job_without_leaving_running():
    async def scenario():
        storage = Storage([])
        result = worker(storage)
        with patch.object(updates, 'plan_steps', side_effect=RuntimeError('temporary fixture failure')):
            await result.advance(job())
        assert storage.results[-1][0] == 'stopped'
    asyncio.run(scenario())


def test_admission_loss_settles_owned_job():
    async def scenario():
        storage = Storage([])
        result = worker(storage)
        storage.begin_image_update_step = lambda *args: False
        result.deliver = AsyncMock()
        steps = [dict(kind='update', clan_tag='#A', name='First', request_id='a'*24)]
        with patch.object(updates, 'plan_steps', return_value=steps):
            await result.advance(job())
        result.deliver.assert_not_awaited()
        assert storage.results[-1][0] == 'stopped'
    asyncio.run(scenario())


@pytest.mark.parametrize('boundary', ['plan', 'admission'])
def test_real_store_new_publish_settles_exact_older_owner(tmp_path, boundary):
    from test_cwl_image_update_store309 import publication, native
    from cwl_web.store import Store
    async def scenario():
        store = Store(str(tmp_path / 'race.sqlite'))
        storage = RosterImageStore(store)
        try:
            with store.tx() as db:
                db.execute("INSERT INTO seasons(id,label) VALUES(1,'December')")
                db.execute("INSERT INTO manage_campaign_bindings VALUES(1,'2026-12')")
                publication(db, 1)
                enqueue_image_updates(db, 1, 1, 'publisher', native())
            result = updates.ImageUpdateWorker({'store': store}, AsyncMock(return_value=True))
            real_guard = result.guard
            checks = 0
            def newer():
                with store.tx() as db:
                    publication(db, 2)
                    enqueue_image_updates(db, 1, 2, 'next-publisher', native())
            async def guarded(saved):
                nonlocal checks
                checks += 1
                if boundary == 'admission' and checks == 2:
                    newer()
                await real_guard(saved)
            result.guard = guarded
            def plan(*args):
                if boundary == 'plan':
                    newer()
                return [dict(kind='post', clan_tag='#P0Y', name='New', request_id='a'*24)]
            with patch.object(updates, 'plan_steps', side_effect=plan):
                await result.advance(storage.image_update(1, 'main'))
            assert storage.image_update(1, 'main', 1)['state'] == 'superseded'
            assert storage.pending_image_updates()[0]['target_version'] == 2
            assert not store.rows('SELECT * FROM roster_image_requests')
        finally:
            store._writer.shutdown(wait=True)
    asyncio.run(scenario())


@pytest.mark.parametrize(('permissions', 'expected'), [(['cwl_publish'], True), (['cwl_send'], False), ([], False)])
def test_automatic_authorization_uses_current_publish_access(permissions, expected):
    from contextlib import asynccontextmanager
    from cwl_web.roster_sequence_jobs import SequenceJobs
    @asynccontextmanager
    async def mongo(request):
        yield NS(bot_config=object())
    async def scenario():
        jobs = SequenceJobs.__new__(SequenceJobs)
        jobs.request = NS(app={})
        document = {'grants': [{'kind': 'user', 'id': 'publisher', 'permissions': permissions}]}
        with patch('cwl_web.roster_sequence_jobs._mongo', mongo), patch(
            'cwl_web.roster_sequence_jobs.discord', AsyncMock(return_value={'roles': []})
        ), patch('cwl_web.roster_sequence_jobs.AccessRepository') as repository:
            repository.return_value.read = AsyncMock(return_value=document)
            assert await jobs.authorized_publish({**job(), 'actor_id': 'publisher'}) is expected
    asyncio.run(scenario())


def test_original_sequence_fences_only_after_confirmed_announcement():
    from cwl_web.roster_sequence_jobs import SequenceJobs
    async def scenario():
        jobs = SequenceJobs.__new__(SequenceJobs)
        jobs.storage = NS(image_update=lambda sid, pool: {'target_version': 6})
        jobs.authorized = AsyncMock(return_value=True)
        original = dict(season_id=5, pool='main', target_version=5,
                        announcement_message_id=ANNOUNCEMENT)
        assert not await jobs.authorized_sequence(original)
        jobs.authorized.assert_not_awaited()
        assert await jobs.authorized_sequence({**original, 'announcement_message_id': None})
        jobs.storage.image_update = lambda sid, pool: None
        assert await jobs.authorized_sequence(original)
    asyncio.run(scenario())


def test_original_transport_checks_newest_before_external_call():
    from cwl_web.roster_sequence_transport import SequenceTransport
    from utils.cwl_roster_sequence import SequenceRejected
    async def scenario():
        transport = SequenceTransport.__new__(SequenceTransport)
        transport.request = NS(app={})
        transport.before_call = AsyncMock(side_effect=SequenceRejected('Newer publication'))
        fake = AsyncMock()
        with patch('cwl_web.roster_sequence_transport.discord', fake):
            with pytest.raises(SequenceRejected):
                await transport._post(CHANNEL, json={'allowed_mentions': {'parse': []}})
        fake.assert_not_awaited()
    asyncio.run(scenario())


def test_failed_conversion_mapping_is_reconverted_and_never_dropped():
    clan = dict(tag='#B', name='New one', pool='main', capacity=15, accounts=[])
    post = dict(clan_tag='#B', pool='main', status='failed', message_id=CLOSING, posted_version=None)
    closing = dict(status='posted', channel_id=CHANNEL, message_id=CLOSING)
    storage = NS(publication=lambda *args: object(), posts=lambda sid: {'posts': [post]},
                 closing_receipt=lambda seq: closing)
    with patch.object(updates, 'groups_for', return_value=({}, {}, {'#B': clan})):
        plan = updates.plan_steps(storage, job(channel_id=CHANNEL))
    assert [item['kind'] for item in plan] == ['post', 'closing']
    assert plan[0]['convert_closing'] is True
    with patch.object(updates, 'groups_for', return_value=({}, {}, {})):
        assert updates.plan_steps(storage, job(channel_id=CHANNEL)) == []
