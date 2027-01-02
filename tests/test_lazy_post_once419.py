"""Lazy post reservation and uncertain outcomes use local SQLite and fake Discord."""
import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer

from cwl_web import bonus_announcement, create_app
from extensions.cwl_discord_transport import AnnouncementRejected, AnnouncementUnavailable, AnnouncementUncertain
import test_cwl_lazy_bonus_announcement as fixtures
from test_cwl_web_announcements import MAIN_CHANNEL


class LazyPostOnceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.LazyAnnouncementTests.asyncSetUp
    asyncTearDown = fixtures.LazyAnnouncementTests.asyncTearDown
    auth = fixtures.LazyAnnouncementTests.auth
    call = fixtures.LazyAnnouncementTests.call
    revision = fixtures.LazyAnnouncementTests.revision
    signup = fixtures.LazyAnnouncementTests.signup
    setup_published = fixtures.LazyAnnouncementTests.setup_published
    ready = fixtures.LazyAnnouncementTests.ready
    get_state = fixtures.LazyAnnouncementTests.get_state
    base = fixtures.LazyAnnouncementTests.base
    ready_lazy = fixtures.LazyAnnouncementTests.ready_lazy
    add_rep = fixtures.LazyAnnouncementTests.add_rep
    review_preview = fixtures.LazyAnnouncementTests.review_preview
    saved_lazy_draw = fixtures.LazyAnnouncementTests.saved_lazy_draw
    approve = fixtures.LazyAnnouncementTests.approve
    approved_lazy = fixtures.LazyAnnouncementTests.approved_lazy
    preview = fixtures.LazyAnnouncementTests.preview
    audit = fixtures.LazyAnnouncementTests.audit
    url = fixtures.LazyAnnouncementTests.url

    def body(self, preview, request_id, *, repost=False):
        result = {
            'scope': preview['scope'], 'clan_tag': preview['clan_tag'],
            'ping': preview['ping'], 'channel_id': MAIN_CHANNEL,
            'request_id': request_id, 'fingerprint': preview['fingerprint'],
        }
        if repost:
            result['repost'] = True
        return result

    async def post(self, preview, request_id, *, repost=False, actor=None):
        return await self.call('POST', self.url, actor or self.owner,
                               json=self.body(preview, request_id, repost=repost))

    def direct_request(self, preview, request_id):
        return SimpleNamespace(
            app=self.app, method='POST', headers=self.owner,
            cookies={'cwl_session': self.owner['Cookie'].split('=', 1)[1]},
            match_info={'season_id': str(self.sid)},
            json=AsyncMock(return_value=self.body(preview, request_id)),
        )

    def seed_record(self, status, *, clans=None, cycle='2026-10', season_id=None):
        record = {
            'request_id': 'f' * 24, 'scope': 'all', 'clan_tag': None,
            'ping': False, 'channel_id': MAIN_CHANNEL, 'cycle': cycle,
            'clans': ['#C2Y'] if clans is None else clans,
            'pages': 1, 'status': status, 'message_ids': ['900000000000000001'],
            'urls': ['https://discord.com/channels/644963518025826315/'
                     + MAIN_CHANNEL + '/900000000000000001'],
            'failure': 'Check Discord first.' if status == 'uncertain' else None,
        }
        with self.app['store'].tx() as db:
            bonus_announcement._audit(db, self.sid if season_id is None else season_id,
                                      'synthetic-staff', record)
        return record

    def prior_records_in(self, response):
        """Find structured previous-post records without prescribing the DTO key."""
        records = []
        if isinstance(response, dict):
            if response.get('status') in {'sent', 'uncertain', 'sending', 'failed'}:
                records.append(response)
            for value in response.values():
                records.extend(self.prior_records_in(value))
        elif isinstance(response, list):
            for value in response:
                records.extend(self.prior_records_in(value))
        return records

    async def test_pre_reservation_channel_failure_has_machine_code_and_no_claim(self):
        await self.approved_lazy()
        preview = await self.preview()
        original = self.transport.get_channel
        before = self.audit()
        for index, failure in enumerate((
                AnnouncementRejected('fixture rejected'),
                AnnouncementUnavailable('fixture unavailable'),
                ValueError('fixture invalid'))):
            with self.subTest(error=type(failure).__name__):
                self.transport.get_channel = AsyncMock(side_effect=failure)
                response = await self.post(preview, str(index) * 24)
                self.assertEqual(response.status, 503, await response.text())
                payload = await response.json()
                self.assertEqual({key: payload[key] for key in ('error', 'code')}, {
                    'error': 'Channel unavailable or outside this server. Select a usable server channel.',
                    'code': 'channel_unavailable',
                })
                self.assertEqual(self.audit(), before)
                self.assertEqual(self.transport.calls, [])
        self.transport.get_channel = AsyncMock(return_value={'id': '999999999999999999'})
        response = await self.post(preview, 'e' * 24)
        self.assertEqual(response.status, 503, await response.text())
        payload = await response.json()
        self.assertEqual({key: payload[key] for key in ('error', 'code')}, {
            'error': 'Discord channel lookup did not match',
            'code': 'channel_unavailable',
        })
        self.assertEqual(self.audit(), before)
        self.assertEqual(self.transport.calls, [])
        self.transport.get_channel = original
        response = await self.post(preview, '0' * 24)
        self.assertEqual(response.status, 200, await response.text())
        self.assertTrue(self.transport.calls)

    async def test_status_reuses_the_request_draw_snapshot_for_coverage(self):
        from cwl_web import bonus_raffle
        from utils.cwl_bonus_raffle_store import RaffleStore
        await self.approved_lazy()
        self.seed_record('sent')
        with self.app['store'].read() as db:
            view = bonus_raffle._state(db, self.sid)
            owner = RaffleStore(db, self.sid)
            tags = sorted({account['assigned_clan_tag'] for account in view['accounts']
                           if account['pool'] == 'lazy'})
            for tag in tags:
                self.assertEqual(owner.lazy_post_coverage(view['cycle'], [tag]),
                                 owner.lazy_post_coverage(view['cycle'], [tag], draws=view['draws']))
            with patch.object(bonus_raffle, '_state', return_value=view), \
                 patch.object(RaffleStore, 'draws', side_effect=AssertionError('Unexpected repeated draw read')):
                result = bonus_raffle._bonus_status(db, self.sid)
        self.assertTrue(result['pools']['lazy'])

    async def test_distinct_users_and_request_ids_reserve_overlap_once(self):
        await self.approved_lazy()
        preview = await self.preview()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.transport.send_components

        async def held_send(*args, **kwargs):
            entered.set()
            await release.wait()
            return await original(*args, **kwargs)

        self.transport.send_components = held_send
        first = asyncio.create_task(self.post(preview, 'a' * 24))
        second = None
        try:
            await asyncio.wait_for(entered.wait(), 3)
            second = asyncio.create_task(self.post(
                preview, 'b' * 24, actor=self.auth('644005027052126208')))
            await asyncio.sleep(0)
            # A competing reservation must finish before the accepted send is released.
            second_done, _ = await asyncio.wait({second}, timeout=1)
        finally:
            release.set()
            responses = await asyncio.gather(first, *([second] if second else []))
        self.assertCountEqual([response.status for response in responses], [200, 409])
        self.assertEqual(len(second_done), 1, 'Overlapping request waited for another send')
        conflict = next(response for response in responses if response.status == 409)
        self.assertIn('Another post is being sent. Check Discord.', await conflict.text())
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual(sum(row['status'] == 'sending' for row in self.audit()), 1)

    async def test_active_send_preview_and_confirmed_repost_never_interrupt_claim(self):
        await self.approved_lazy()
        preview = await self.preview()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.transport.send_components
        async def held(*args, **kwargs):
            entered.set()
            await release.wait()
            return await original(*args, **kwargs)
        self.transport.send_components = held
        task = asyncio.create_task(self.post(preview, 'a' * 24))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            latest = await self.preview()
            self.assertEqual([row['status'] for row in latest['previous_posts']], ['sending'])
            blocked = await self.post(latest, 'b' * 24, repost=True)
            self.assertEqual(blocked.status, 409, await blocked.text())
            self.assertEqual((await blocked.json())['error'], 'Another post is being sent. Check Discord.')
            self.assertEqual([row['status'] for row in self.audit()], ['sending'])
        finally:
            release.set()
            result = await task
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual([row['status'] for row in (await self.preview())['previous_posts']], ['sent'])

    async def test_sent_all_clan_status_and_later_approval_coverage(self):
        await self.approved_lazy()
        preview = await self.preview(scope='all', clan=None)
        first = await self.post(preview, 'a' * 24)
        self.assertEqual(first.status, 200, await first.text())
        response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
        self.assertEqual(response.status, 200, await response.text())
        clan = (await response.json())['pools']['lazy'][0]
        self.assertEqual(clan['draw_state'], 'sent')
        self.assertTrue(clan['posted_with_all'])
        with self.app['store'].tx() as db:
            db.execute("UPDATE bonus_raffle_draws SET approved_at='2099-01-01T00:00:00+00:00' "
                       "WHERE season_id=? AND pool='lazy'", (self.sid,))
        latest = await self.preview()
        self.assertFalse(latest['previous_posts'])
        self.assertFalse(latest['clans'][0]['posted_with_all'])
        self.assertEqual(latest['clans'][0]['draw_state'], 'approved')
        # The old all-clan receipt does not suppress the newly approved draw.
        result = await self.post(latest, 'b' * 24)
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 2)

    async def test_optional_repost_is_a_strict_boolean_and_failed_claim_is_visible(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('failed')
        self.assertEqual([row['status'] for row in (await self.preview())['previous_posts']], ['failed'])
        for value in (1, 'true', None):
            response = await self.call('POST', self.url, self.owner,
                                       json={**self.body(preview, 'b' * 24), 'repost': value})
            self.assertEqual(response.status, 400, await response.text())
        self.assertEqual(self.transport.calls, [])

    async def test_sent_all_clans_blocks_single_clan_until_confirmed_repost(self):
        await self.approved_lazy()
        all_preview = await self.preview(scope='all', clan=None)
        first = await self.post(all_preview, 'a' * 24)
        self.assertEqual(first.status, 200, await first.text())
        first_data = await first.json()
        single = await self.preview()
        blocked = await self.post(single, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(len(self.transport.calls), 1)
        records = self.prior_records_in(single)
        self.assertTrue(any(row['status'] == 'sent' and row.get('clans') == ['#C2Y']
                            and row.get('urls') == first_data['urls'] for row in records))
        self.assertTrue(any(row.get('at') or row.get('created_at') for row in records))
        repeated = await self.post(single, 'c' * 24, repost=True)
        self.assertEqual(repeated.status, 200, await repeated.text())
        self.assertEqual((await repeated.json())['status'], 'sent')
        self.assertEqual(len(self.transport.calls), 2)

    async def test_same_uncertain_request_id_returns_conflict_even_with_repost(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.transport.failure = AnnouncementUncertain('Synthetic transport timeout')
        first = await self.post(preview, 'a' * 24)
        self.assertEqual((await first.json())['status'], 'uncertain')
        self.transport.failure = None
        for repost in (False, True):
            repeated = await self.post(preview, 'a' * 24, repost=repost)
            self.assertEqual(repeated.status, 409, await repeated.text())
            conflict = await repeated.json()
            self.assertEqual(conflict['code'], 'already_posted')
            self.assertEqual(conflict['previous_posts'][0]['request_id'], 'a' * 24)
            self.assertEqual(conflict['previous_posts'][0]['status'], 'uncertain')
            self.assertTrue(conflict['previous_posts'][0]['at'])
        self.assertEqual(len(self.transport.calls), 1)
        result = await self.post(await self.preview(), 'b' * 24, repost=True)
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 2)

    async def test_uncertain_post_requires_confirmation_and_preview_retains_warning(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.transport.failure = AnnouncementUncertain('Synthetic transport timeout')
        first = await self.post(preview, 'a' * 24)
        self.assertEqual((await first.json())['status'], 'uncertain')
        self.transport.failure = None
        latest = await self.preview()
        records = self.prior_records_in(latest)
        self.assertTrue(any(row['status'] == 'uncertain' and row.get('clans') == ['#C2Y']
                            for row in records))
        blocked = await self.post(latest, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(len(self.transport.calls), 1)
        sent = await self.post(latest, 'c' * 24, repost=True)
        self.assertEqual(sent.status, 200, await sent.text())
        self.assertEqual(len(self.transport.calls), 2)

    async def test_unresolved_sending_after_restart_becomes_uncertain_without_send(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('sending')
        transport = self.transport
        await self.client.close()
        self.app = create_app(db_path=str(Path(self.tmp.name) / 'cwl.sqlite'),
                              providers=self.providers, secure_cookies=False)
        self.app['announcement_transport'] = transport
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.owner = self.auth('505227988229554179')
        recovered = await self.preview()
        records = self.prior_records_in(recovered)
        self.assertTrue(any(row['status'] == 'uncertain' for row in records))
        blocked = await self.post(preview, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(self.transport.calls, [])

    async def test_cancel_after_transport_acceptance_recovers_uncertain_without_resend(self):
        await self.approved_lazy()
        preview = await self.preview()
        accepted = asyncio.Event()
        original = self.transport.send_components

        async def accepted_then_wait(*args, **kwargs):
            await original(*args, **kwargs)
            accepted.set()
            await asyncio.Event().wait()

        self.transport.send_components = accepted_then_wait
        task = asyncio.create_task(bonus_announcement.send(self.direct_request(preview, 'a' * 24)))
        try:
            await asyncio.wait_for(accepted.wait(), 3)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(self.transport.calls), 1)
        recovered = await self.preview()
        self.assertTrue(any(row['status'] == 'uncertain'
                            for row in self.prior_records_in(recovered)))
        blocked = await self.post(recovered, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual(len(self.transport.calls), 1)

    async def test_cancelled_later_page_keeps_confirmed_message_link(self):
        await self.approved_lazy()
        preview = await self.preview()
        original_messages = bonus_announcement.render.messages
        original_send = self.transport.send_components
        waiting = asyncio.Event()
        calls = 0
        async def second_page_waits(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                waiting.set()
                await asyncio.Event().wait()
            return await original_send(*args, **kwargs)
        def two_pages(*args, **kwargs):
            pages = original_messages(*args, **kwargs)
            return [pages[0], pages[0]]
        self.transport.send_components = second_page_waits
        original_audit = bonus_announcement._audit
        def unavailable_cleanup(db, sid, actor, record):
            if record.get('status') == 'uncertain':
                raise RuntimeError('Synthetic cancellation receipt save unavailable')
            return original_audit(db, sid, actor, record)
        with patch.object(bonus_announcement.render, 'messages', side_effect=two_pages), \
                patch.object(bonus_announcement, '_audit', side_effect=unavailable_cleanup):
            task = asyncio.create_task(bonus_announcement.send(self.direct_request(preview, 'a' * 24)))
            try:
                await asyncio.wait_for(waiting.wait(), 3)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        prior = (await self.preview())['previous_posts'][0]
        self.assertEqual(prior['status'], 'uncertain')
        self.assertEqual(prior['message_ids'], ['900000000000000001'])
        self.assertEqual(prior['urls'], ['https://discord.com/channels/644963518025826315/'
                                         + MAIN_CHANNEL + '/900000000000000001'])
        self.assertEqual(len(self.transport.calls), 1)

    async def test_failed_result_save_recovers_uncertain_and_blocks_new_request(self):
        await self.approved_lazy()
        preview = await self.preview()
        original = bonus_announcement._audit

        def fail_finished_result(db, sid, actor, record):
            if record.get('status') == 'sent':
                raise RuntimeError('Synthetic storage unavailable after acceptance')
            return original(db, sid, actor, record)

        with patch.object(bonus_announcement, '_audit', side_effect=fail_finished_result):
            response = await self.post(preview, 'a' * 24)
        self.assertIn(response.status, (200, 500, 503), await response.text())
        if response.status == 200:
            self.assertEqual((await response.json())['status'], 'uncertain')
        self.assertEqual(len(self.transport.calls), 1)
        recovered = await self.preview()
        receipt = next(row for row in recovered['previous_posts'] if row['status'] == 'uncertain')
        self.assertEqual(receipt['message_ids'], ['900000000000000001'])
        self.assertEqual(receipt['urls'], ['https://discord.com/channels/644963518025826315/'
                                          + MAIN_CHANNEL + '/900000000000000001'])
        self.assertFalse(self.app['store']._bonus_delivery_results)
        blocked = await self.post(recovered, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(len(self.transport.calls), 1)

    async def test_normal_clan_send_rejects_all_six_shared_coverage_states(self):
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        for scope in ('one', 'all'):
            for status in ('sending', 'sent', 'uncertain'):
                with self.subTest(scope=scope, status=status):
                    with self.app['store'].tx() as db:
                        db.execute("DELETE FROM bonus_audit WHERE action='lazy_bonus_announcement'")
                    record = self.seed_record(status)
                    record.update(scope=scope, clan_tag='#C2Y' if scope == 'one' else None)
                    with self.app['store'].tx() as db:
                        db.execute("UPDATE bonus_audit SET after_json=? WHERE action='lazy_bonus_announcement'", (json.dumps(record),))
                    response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                               json={'channel_id': MAIN_CHANNEL})
                    self.assertEqual(response.status, 409, await response.text())
                    error = await response.json()
                    if status == 'sending':
                        self.assertEqual(error['error'], 'Another post is being sent. Check Discord.')
                    else:
                        self.assertEqual(error['code'], 'already_posted')
                    status_response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
                    shared = (await status_response.json())['pools']['lazy'][0]['shared_post']
                    self.assertEqual((shared['status'], shared['scope']), (status, scope))
                    self.assertTrue(shared['at'])
                    self.assertEqual(shared['urls'], record['urls'])
                    self.assertEqual(self.transport.calls, [])

    async def test_newer_approval_allows_normal_clan_send_after_old_shared_post(self):
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        self.seed_record('sent')
        with self.app['store'].tx() as db:
            db.execute("UPDATE bonus_raffle_draws SET approved_at='2099-01-01T00:00:00+00:00' WHERE id=?", (draw['id'],))
        response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                   json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(len(self.transport.calls), 1)

    async def test_lazy_clan_restart_recovers_uncertain_and_allows_confirmed_shared_post(self):
        from utils.cwl_bonus_raffle_store import RaffleStore
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        with self.app['store'].tx() as db:
            RaffleStore(db, self.sid).reserve_delivery(draw['id'], MAIN_CHANNEL, 'fixture')
        await self.client.close()
        self.app = create_app(db_path=str(Path(self.tmp.name) / 'cwl.sqlite'),
                              providers=self.providers, secure_cookies=False)
        self.app['announcement_transport'] = self.transport
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.owner = self.auth('505227988229554179')
        preview = await self.preview()
        self.assertEqual(preview['previous_posts'][0]['status'], 'uncertain')
        self.assertEqual(self.transport.calls, [])
        result = await self.post(preview, 'b' * 24, repost=True)
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 1)

    async def test_lazy_clan_failed_page_result_recovers_known_id_without_restart(self):
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        original = self.app['store'].run_tx
        async def failed_write(operation, **kwargs):
            if operation.__name__ in ('_send_transaction_5', '_send_transaction_6'):
                raise RuntimeError('Synthetic result save unavailable')
            return await original(operation, **kwargs)
        with patch.object(self.app['store'], 'run_tx', side_effect=failed_write):
            response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                       json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 500, await response.text())
        self.assertEqual(len(self.transport.calls), 1)
        preview = await self.preview()
        prior = preview['previous_posts'][0]
        self.assertEqual(prior['status'], 'uncertain')
        self.assertTrue(prior['message_ids'])
        self.assertTrue(prior['urls'][0].endswith('/' + prior['message_ids'][0]))
        blocked = await self.post(preview, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        result = await self.post(preview, 'c' * 24, repost=True)
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 2)

    async def test_lazy_clan_failed_final_status_recovers_uncertain_with_saved_pages(self):
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        original = self.app['store'].run_tx
        async def failed_status(operation, **kwargs):
            if operation.__name__ == '_send_transaction_4':
                raise RuntimeError('Synthetic final status unavailable')
            return await original(operation, **kwargs)
        with patch.object(self.app['store'], 'run_tx', side_effect=failed_status):
            response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                       json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 500, await response.text())
        preview = await self.preview()
        self.assertEqual(preview['previous_posts'][0]['status'], 'uncertain')
        self.assertTrue(preview['previous_posts'][0]['urls'])
        self.assertEqual(len(self.transport.calls), 1)
        result = await self.post(preview, 'c' * 24, repost=True)
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 2)

    async def test_lazy_clan_cancel_recovers_without_interrupting_live_send(self):
        from cwl_web import bonus_raffle
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        entered = asyncio.Event()
        original = self.transport.send
        async def accepted_wait(*args, **kwargs):
            await original(*args, **kwargs)
            entered.set()
            await asyncio.Event().wait()
        self.transport.send = accepted_wait
        request = self.direct_request(await self.preview(), 'a' * 24)
        request.match_info['draw_id'] = str(draw['id'])
        request.json = AsyncMock(return_value={'channel_id': MAIN_CHANNEL})
        task = asyncio.create_task(bonus_raffle.send(request))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.assertEqual((await self.preview())['previous_posts'][0]['status'], 'sending')
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual((await self.preview())['previous_posts'][0]['status'], 'uncertain')
        self.assertEqual(len(self.transport.calls), 1)

    async def test_normal_clan_reservation_blocks_shared_post_until_it_finishes(self):
        await self.approved_lazy()
        draw = (await self.get_state())['draws'][0]
        preview = await self.preview()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.transport.send
        async def held(*args, **kwargs):
            entered.set()
            await release.wait()
            return await original(*args, **kwargs)
        self.transport.send = held
        task = asyncio.create_task(self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                             json={'channel_id': MAIN_CHANNEL}))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            response = await self.post(preview, 'a' * 24, repost=True)
            self.assertEqual(response.status, 409, await response.text())
            self.assertEqual((await response.json())['error'], 'Another post is being sent. Check Discord.')
        finally:
            release.set()
            result = await task
        self.assertEqual(result.status, 200, await result.text())
        self.assertEqual(len(self.transport.calls), 1)
        response = await self.post(await self.preview(), 'b' * 24)
        self.assertEqual(response.status, 409, await response.text())
        self.assertEqual((await response.json())['code'], 'already_posted')

    async def test_sent_post_blocks_another_request_id_without_repost(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('sent')
        blocked = await self.post(preview, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(self.transport.calls, [])

    async def test_uncertain_post_blocks_another_request_id_without_repost(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('uncertain')
        blocked = await self.post(preview, 'b' * 24)
        self.assertEqual(blocked.status, 409, await blocked.text())
        self.assertEqual((await blocked.json())['code'], 'already_posted')
        self.assertEqual(self.transport.calls, [])

    async def test_explicit_confirmed_repost_can_follow_sent_record(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('sent')
        response = await self.post(preview, 'b' * 24, repost=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual((await response.json())['status'], 'sent')
        self.assertEqual(len(self.transport.calls), 1)

    async def test_failed_post_can_be_sent_again(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.transport.failure = AnnouncementRejected('Synthetic permission rejection')
        first = await self.post(preview, 'a' * 24)
        self.assertEqual((await first.json())['status'], 'failed')
        self.transport.failure = None
        response = await self.post(await self.preview(), 'b' * 24)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual((await response.json())['status'], 'sent')
        self.assertEqual(len(self.transport.calls), 2)

    async def test_nonoverlapping_clan_record_does_not_block(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('sent', clans=['#Q2Y'])
        response = await self.post(preview, 'a' * 24)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(len(self.transport.calls), 1)

    async def test_other_month_and_season_records_do_not_block(self):
        await self.approved_lazy()
        preview = await self.preview()
        self.seed_record('uncertain', cycle='2026-09')
        with self.app['store'].tx() as db:
            other_sid = db.execute("INSERT INTO seasons(label,status) VALUES('October 2026 copy','draft')").lastrowid
        self.seed_record('sent', season_id=other_sid)
        response = await self.post(preview, 'a' * 24)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(len(self.transport.calls), 1)


class MainPostRecoveryTests(unittest.IsolatedAsyncioTestCase):
    """A failed Main result write uses its exact abandoned runtime attempt."""
    from test_cwl_main_bonus356 import JanuaryRouteTests as _fixture
    asyncSetUp = _fixture.asyncSetUp
    asyncTearDown = _fixture.asyncTearDown
    auth, call, revision, signup = _fixture.auth, _fixture.call, _fixture.revision, _fixture.signup
    setup_published, ready, tags = _fixture.setup_published, _fixture.ready, _fixture.tags
    dump, january, state, preview = _fixture.dump, _fixture.january, _fixture.state, _fixture.preview
    base, approved_main = _fixture.base, _fixture.approved_main
    del _fixture

    async def test_final_publish_and_immediate_recovery_failure_close_on_later_writer_without_get(self):
        await self.failed_publish_recovers_on_later_writer()

    async def test_legacy_main_publish_failure_closes_on_later_writer_without_get(self):
        await self.failed_publish_recovers_on_later_writer(legacy_version=1)

    async def test_unversioned_main_publish_failure_closes_on_later_writer_without_get(self):
        await self.failed_publish_recovers_on_later_writer(legacy_version=None)

    async def failed_publish_recovers_on_later_writer(self, legacy_version=5):
        from utils.cwl_bonus_raffle_store import RaffleStore

        draw = await self.approved_main()
        store = self.app['store']
        if legacy_version != 5:
            with store.tx() as db:
                row = db.execute('SELECT snapshot_json FROM bonus_raffle_draws WHERE id=?', (draw['id'],)).fetchone()
                snapshot = json.loads(row['snapshot_json'])
                if legacy_version is None:
                    snapshot.pop('rules_version')
                else:
                    snapshot['rules_version'] = legacy_version
                db.execute('UPDATE bonus_raffle_draws SET snapshot_json=? WHERE id=?',
                           (json.dumps(snapshot), draw['id']))
        failed_publishes = []

        def publish(db):
            delivery = db.execute(
                'SELECT status FROM bonus_raffle_deliveries WHERE draw_id=?', (draw['id'],)
            ).fetchone()
            if delivery and delivery['status'] == 'sent':
                failed_publishes.append(delivery['status'])
                raise RuntimeError('Synthetic durable publication unavailable')

        durability = SimpleNamespace(check=lambda: None, publish=publish, poisoned=False)
        with patch.object(store, 'durability', durability):
            response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                       json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 500, await response.text())
        self.assertEqual(failed_publishes, ['sent', 'sent'])
        self.assertEqual(len(self.transport.calls), 1)
        with store.read() as db:
            pending = RaffleStore(db, self.sid).get(draw['id'])['delivery']
            self.assertEqual(pending['status'], 'sending')
            message = pending['pages'][0]['message_id']
            self.assertTrue(message)

        # A later writer drains the abandoned attempt without a page read or send.
        await store.run_tx(lambda db: db.execute('SELECT 1').fetchone())
        with store.read() as db:
            recovered = RaffleStore(db, self.sid).get(draw['id'])['delivery']
            self.assertEqual(recovered['status'], 'sent')
            self.assertEqual(recovered['pages'][0]['message_id'], message)
        self.assertEqual(len(self.transport.calls), 1)

    async def test_main_failed_page_and_failure_save_recovers_on_next_read_without_restart(self):
        draw = await self.approved_main()
        original = self.app['store'].run_tx
        async def failed_result(operation, **kwargs):
            if operation.__name__ in ('_send_transaction_5', '_send_transaction_6'):
                raise RuntimeError('Synthetic receipt storage unavailable')
            return await original(operation, **kwargs)
        with patch.object(self.app['store'], 'run_tx', side_effect=failed_result):
            response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                       json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 500, await response.text())
        self.assertEqual(len(self.transport.calls), 1)
        with self.app['store'].read() as db:
            from utils.cwl_bonus_raffle_store import RaffleStore
            self.assertEqual(RaffleStore(db, self.sid).get(draw['id'])['delivery']['status'], 'uncertain')
            before = list(db.iterdump())
        with patch.object(self.app['store'], 'run_tx', side_effect=AssertionError('GET entered writer')):
            saved = (await self.state())['draws'][0]
        self.assertEqual(saved['delivery']['status'], 'uncertain')
        with self.app['store'].read() as db:
            self.assertEqual(list(db.iterdump()), before)
        response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                   json={'channel_id': MAIN_CHANNEL, 'retry': True})
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(len(self.transport.calls), 1)

    async def test_main_failed_final_status_preserves_confirmed_page_as_sent(self):
        draw = await self.approved_main()
        original = self.app['store'].run_tx
        async def failed_status(operation, **kwargs):
            if operation.__name__ == '_send_transaction_4':
                raise RuntimeError('Synthetic final status unavailable')
            return await original(operation, **kwargs)
        with patch.object(self.app['store'], 'run_tx', side_effect=failed_status):
            response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                       json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(response.status, 500, await response.text())
        self.assertEqual(len(self.transport.calls), 1)
        with self.app['store'].read() as db:
            from utils.cwl_bonus_raffle_store import RaffleStore
            self.assertEqual(RaffleStore(db, self.sid).get(draw['id'])['delivery']['status'], 'sent')
            before = list(db.iterdump())
        with patch.object(self.app['store'], 'run_tx', side_effect=AssertionError('GET entered writer')):
            saved = (await self.state())['draws'][0]
        self.assertEqual(saved['delivery']['status'], 'sent')
        self.assertTrue(saved['delivery']['pages'][0]['message_id'])
        self.assertEqual(len(self.transport.calls), 1)
        with self.app['store'].read() as db:
            self.assertEqual(list(db.iterdump()), before)
