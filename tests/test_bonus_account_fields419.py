"""Synthetic reply and mark-preservation regressions for batch 419A."""

import asyncio
from contextlib import ExitStack, asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web
import pytest

from cwl_web import bonus_raffle
import test_cwl_bonus_raffle as raffle_fixtures
import test_cwl_flag_http380 as flag_fixtures
import test_cwl_main_bonus356 as january_fixtures
from test_cwl_web_announcements import MAIN_CHANNEL
from utils.cwl_bonus_raffle_store import RaffleStore


ACCOUNT_FIELDS = ('fwa_member', 'fwa_membership_known', 'return_status')


def account_fields(payload):
    """Require every current account to retain the complete GET decoration."""
    return {
        row['tag']: {field: row[field] for field in ACCOUNT_FIELDS}
        for row in payload['accounts']
    }


class RaffleFixture:
    asyncSetUp = raffle_fixtures.RaffleTests.asyncSetUp
    asyncTearDown = raffle_fixtures.RaffleTests.asyncTearDown
    auth = raffle_fixtures.RaffleTests.auth
    call = raffle_fixtures.RaffleTests.call
    revision = raffle_fixtures.RaffleTests.revision
    signup = raffle_fixtures.RaffleTests.signup
    setup_published = raffle_fixtures.RaffleTests.setup_published
    ready = raffle_fixtures.RaffleTests.ready
    get_state = raffle_fixtures.RaffleTests.get_state
    draw = raffle_fixtures.RaffleTests.draw
    approve = raffle_fixtures.RaffleTests.approve

    @property
    def base(self):
        return f'/seasons/{self.sid}/bonus-raffle'

    async def checked_reply(self, response, before):
        self.assertEqual(response.status, 200, await response.text())
        actual = await response.json()
        self.assertEqual(account_fields(actual), account_fields(before))
        return actual


class AccountReplies419Tests(RaffleFixture, unittest.IsolatedAsyncioTestCase):
    async def test_get_keeps_known_member_and_return_fields(self):
        await self.ready()
        fields = account_fields(await self.get_state())
        self.assertTrue(fields)
        self.assertTrue(all(row['fwa_member'] and row['fwa_membership_known'] for row in fields.values()))

    async def test_get_marks_membership_unknown_when_the_synthetic_source_fails(self):
        await self.ready()
        with patch('cwl_web.cwl_strike_records.fwa_accounts', AsyncMock(side_effect=RuntimeError('Fixture unavailable'))):
            fields = account_fields(await self.get_state())
        self.assertTrue(fields)
        self.assertTrue(all(row['fwa_membership_known'] is False for row in fields.values()))
        self.assertTrue(all(row['return_status'] == {'state': 'unknown', 'away_days': None} for row in fields.values()))

    async def test_refresh_retains_get_account_fields(self):
        await self.ready()
        before = await self.get_state()
        with patch('cwl_web.participation_sync.sync_season', AsyncMock(return_value={})):
            response = await self.call('POST', self.base + '/refresh-results', self.owner, json={})
        await self.checked_reply(response, before)

    async def test_account_review_reply_retains_get_account_fields(self):
        await self.ready()
        with self.app['store'].tx() as db:
            db.execute("UPDATE signups SET pool='lazy' WHERE season_id=?", (self.sid,))
            db.execute("UPDATE clans SET pool='lazy' WHERE tag='#C2Y'")
        before = await self.get_state()
        response = await self.call('PATCH', self.base + '/account-review', self.owner,
                                   json={'tag': '#P2Y', 'flags': [], 'override_reason': '',
                                         'revision': before['revision']})
        await self.checked_reply(response, before)

    async def test_preview_account_rows_retain_get_account_fields(self):
        await self.ready()
        before = await self.get_state()
        response = await self.call('POST', self.base + '/preview', self.owner,
                                   json={'pool': 'main', 'clan_tag': '#C2Y', 'slots': 2})
        self.assertEqual(response.status, 200, await response.text())
        preview = await response.json()
        self.assertEqual(account_fields({'accounts': preview['eligible'] + preview['excluded']}),
                         account_fields(before))

    async def test_minimum_save_retains_get_account_fields(self):
        await self.ready()
        before = await self.get_state()
        response = await self.call('PATCH', self.base + '/policy', self.owner,
                                   json={'pool': 'main', 'minimum': 4, 'revision': before['revision']})
        await self.checked_reply(response, before)

    async def test_draw_retains_get_account_fields(self):
        await self.ready()
        before = await self.get_state()
        await self.draw()
        response = await self.call('POST', self.base + '/draw', self.owner, json=self.body)
        await self.checked_reply(response, before)

    async def test_approval_retains_get_account_fields(self):
        await self.ready()
        draw = await self.draw()
        before = await self.get_state()
        response = await self.call('POST', self.base + f"/{draw['id']}/approve", self.owner, json={})
        await self.checked_reply(response, before)

    async def test_cancel_retains_get_account_fields(self):
        await self.ready()
        draw = await self.draw()
        before = await self.get_state()
        response = await self.call('POST', self.base + f"/{draw['id']}/cancel", self.owner,
                                   json={'reason': 'Fixture review'})
        await self.checked_reply(response, before)

    async def test_send_retains_get_account_fields(self):
        await self.ready()
        draw = await self.draw()
        await self.approve(draw)
        before = await self.get_state()
        response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                   json={'channel_id': MAIN_CHANNEL})
        await self.checked_reply(response, before)
        self.assertTrue(self.transport.calls)

    async def test_existing_delivery_early_return_retains_fields_and_does_not_resend(self):
        await self.ready()
        draw = await self.draw()
        await self.approve(draw)
        first = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(first.status, 200, await first.text())
        before = await self.get_state()
        sent = list(self.transport.calls)
        response = await self.call('POST', self.base + f"/{draw['id']}/send", self.owner,
                                   json={'channel_id': MAIN_CHANNEL})
        self.assertEqual(self.transport.calls, sent)
        await self.checked_reply(response, before)


class JanuaryAccountReplies419Tests(RaffleFixture, unittest.IsolatedAsyncioTestCase):
    ready = january_fixtures.JanuaryRouteTests.ready
    tags = january_fixtures.JanuaryRouteTests.tags
    january = january_fixtures.JanuaryRouteTests.january
    state = january_fixtures.JanuaryRouteTests.state

    async def prepare_january(self):
        await self.january()
        async def fwa(*args, **kwargs):
            return {'#P2Y': {'state': 'away', 'away_days': 2}}
        self.membership = patch('cwl_web.cwl_strike_records.fwa_accounts', fwa)
        self.membership.start()
        self.addCleanup(self.membership.stop)
        return await self.state()

    async def test_main_channel_save_retains_get_account_fields(self):
        before = await self.prepare_january()
        response = await self.call('PATCH', self.base + '/main-settings', self.owner,
                                   json={'clan_tag': '#C2Y', 'channel_id': MAIN_CHANNEL,
                                         'revision': before['revision']})
        await self.checked_reply(response, before)

    async def test_main_exclusion_save_retains_get_account_fields(self):
        before = await self.prepare_january()
        response = await self.call('PATCH', self.base + '/main-exclusion', self.owner,
                                   json={'tag': '#P2Y', 'reason': 'Fixture review',
                                         'revision': before['revision']})
        await self.checked_reply(response, before)


async def save_review(body, *, lookup_unknown=False, stale=False, denied=False):
    """Exercise the handler with the actual SQLite review owner and a fake ledger."""
    store = flag_fixtures.FixtureStore()
    owner = RaffleStore(store.db, 1)
    with patch.dict('os.environ', {'CWL_STRIKES_EFFECTIVE_AT': '2026-01-01T00:00:00+00:00'}):
        owner.save_account_review('#P2Y', ['missed_sync', 'lingering'], '', '123')
    before_audit = store.db.execute('SELECT COUNT(*) FROM bonus_raffle_review_audit').fetchone()[0]
    ledger = SimpleNamespace(set_cwl_flag=AsyncMock())
    account = dict(tag='#P2Y', pool='lazy', assigned_clan_tag='#C2Y', player_name='Fixture')
    state = {'cycle': '2027-01', 'accounts': [account], 'draws': []}
    request = SimpleNamespace(app={'store': store})

    @asynccontextmanager
    async def mongo(request):
        yield object()

    async def response(request, sid, **kwargs):
        return {'flags': owner.account_reviews()['#P2Y']['flags']}

    async def fwa(*args, **kwargs):
        if lookup_unknown:
            raise RuntimeError('Fixture membership unavailable')
        return {'#P2Y': {'state': 'away', 'away_days': 2}}

    try:
        with ExitStack() as patches:
            patches.enter_context(patch('cwl_web.app._require', side_effect=web.HTTPForbidden() if denied else None,
                                        return_value={'user_id': '123'}))
            patches.enter_context(patch('cwl_web.app._sid', return_value=1))
            patches.enter_context(patch('cwl_web.app._json', AsyncMock(return_value=body)))
            patches.enter_context(patch.object(bonus_raffle, '_state', return_value=state))
            patches.enter_context(patch.object(bonus_raffle, '_cas', side_effect=web.HTTPConflict() if stale else None))
            patches.enter_context(patch.object(bonus_raffle, '_bump'))
            patches.enter_context(patch.object(bonus_raffle, '_require_draft'))
            patches.enter_context(patch.object(bonus_raffle, '_response', response))
            patches.enter_context(patch('cwl_web.cwl_strike_records.fwa_accounts', fwa))
            patches.enter_context(patch('cwl_web.server_management.mongo', mongo))
            patches.enter_context(patch('cwl_web.strikes.service', AsyncMock(return_value=ledger)))
            patches.enter_context(patch.object(bonus_raffle, 'cwl_cycle_after_activation', return_value=True))
            patches.enter_context(patch.dict('os.environ', {'CWL_STRIKES_EFFECTIVE_AT': '2026-01-01T00:00:00+00:00'}))
            try:
                result = await bonus_raffle.account_review(request)
                status = 200
            except web.HTTPException as error:
                result, status = error.text, error.status
        flags = owner.account_reviews()['#P2Y']['flags']
        audit = store.db.execute('SELECT COUNT(*) FROM bonus_raffle_review_audit').fetchone()[0]
        return status, result, flags, ledger.set_cwl_flag.await_args_list, audit - before_audit
    finally:
        store.db.close()


def review_body(**changes):
    return {'tag': '#P2Y', 'flags': [], 'override_reason': 'Updated fixture reason', 'revision': 0, **changes}


def test_omitted_marks_keep_both_saved_marks_and_existing_strike():
    body = review_body()
    del body['flags']
    status, _, flags, calls, audits = asyncio.run(save_review(body))
    assert status == 200
    assert flags == ['lingering', 'missed_sync']
    assert calls == []
    assert audits == 1


def test_unknown_membership_submission_cannot_clear_saved_marks_or_strike():
    body = review_body(fwa_membership_known=False)
    status, _, flags, calls, audits = asyncio.run(save_review(body))
    assert status == 200
    assert flags == ['lingering', 'missed_sync']
    assert calls == []
    assert audits == 1


def test_old_page_empty_marks_without_explicit_clear_intent_keeps_saved_marks():
    status, _, flags, calls, audits = asyncio.run(save_review(review_body()))
    assert status == 200
    assert flags == ['lingering', 'missed_sync']
    assert calls == []
    assert audits == 1


def test_only_the_explicitly_cleared_mark_revokes_its_strike():
    body = review_body(clear_flags=['missed_sync'])
    status, _, flags, calls, audits = asyncio.run(save_review(body))
    assert status == 200
    assert flags == ['lingering']
    assert len(calls) == 1 and calls[0].args[3:5] == ('missed_sync', False)
    assert audits == 1


def test_unknown_membership_clear_intent_preserves_saved_marks():
    body = review_body(clear_flags=['missed_sync', 'lingering'], fwa_membership_known=False)
    status, _, flags, calls, audits = asyncio.run(save_review(body))
    assert status == 200
    assert flags == ['lingering', 'missed_sync']
    assert calls == []
    assert audits == 1


def test_failed_membership_lookup_preserves_saved_marks_on_visible_only_edit():
    status, _, flags, calls, audits = asyncio.run(save_review(review_body(), lookup_unknown=True))
    assert status == 200
    assert flags == ['lingering', 'missed_sync']
    assert calls == []
    assert audits == 1


def test_explicit_known_mark_clear_still_revokes_the_existing_strikes():
    status, _, flags, calls, audits = asyncio.run(save_review(review_body(clear_flags=['missed_sync', 'lingering'])))
    assert status == 200
    assert flags == []
    assert len(calls) == 2 and all(call.args[4] is False for call in calls)
    assert all(call.kwargs['known_set_intent'] is True for call in calls)
    assert audits == 1


@pytest.mark.parametrize('failure, expected', [('stale', 409), ('denied', 403)])
def test_rejected_review_preserves_marks_and_makes_no_ledger_write(failure, expected):
    status, _, flags, calls, audits = asyncio.run(save_review(review_body(), **{failure: True}))
    assert status == expected
    assert flags == ['lingering', 'missed_sync']
    assert calls == [] and audits == 0


@pytest.mark.parametrize('changes', [
    {'clear_flags': ['unknown']},
    {'clear_flags': ['lingering', 'lingering']},
    {'flags': ['lingering'], 'clear_flags': ['lingering']},
    {'clear_flags': True},
    {'retry_strike': 'true'},
    {'flags': None},
])
def test_invalid_clear_intent_never_changes_marks_or_strikes(changes):
    status, _, flags, calls, audits = asyncio.run(save_review(review_body(**changes)))
    assert status == 400
    assert flags == ['lingering', 'missed_sync']
    assert calls == [] and audits == 0


@pytest.mark.parametrize('clear_flags', [['missed_sync'], ['lingering'], ['missed_sync', 'lingering']])
def test_failed_lookup_rejects_explicit_protected_clear_without_saving(clear_flags):
    body = review_body(clear_flags=clear_flags)
    status, error, flags, calls, audits = asyncio.run(save_review(body, lookup_unknown=True))
    assert status == 503
    assert error == 'FWA return membership could not be checked. Try again.'
    assert flags == ['lingering', 'missed_sync']
    assert calls == [] and audits == 0


def test_reply_decoration_copies_policy_values_and_binds_one_membership_read():
    from copy import deepcopy
    account = {'tag': '#P2Y', 'player_name': 'Fixture', 'pool': 'lazy'}
    payload = {'cycle': '2027-01', 'accounts': [account], 'fingerprint': 'saved',
               'draws': [{'snapshot': {'winners': [account]}},
                         {'cycle': '2026-12', 'snapshot': {'winners': [account]}}],
               'eligible': [account], 'excluded': [], 'top_ties': [{'accounts': [account]}]}
    original = deepcopy(payload)
    request = object()
    reader = AsyncMock(return_value={'#P2Y': {'state': 'away', 'away_days': 2}})
    with patch('cwl_web.cwl_strike_records.fwa_accounts', reader),          patch.object(bonus_raffle, 'participation_json_response',
                       AsyncMock(side_effect=lambda request, result: result)):
        result = asyncio.run(bonus_raffle._account_response(request, payload))
    assert payload == original
    assert result['fingerprint'] == original['fingerprint']
    assert result['draws'][1]['snapshot']['winners'][0] == original['draws'][1]['snapshot']['winners'][0]
    reader.assert_awaited_once_with(request, '2027-01', locations=False)
    for account in [result['accounts'][0], result['draws'][0]['snapshot']['winners'][0],
                    result['eligible'][0], result['top_ties'][0]['accounts'][0]]:
        assert account['fwa_member'] is True
        assert account['fwa_membership_known'] is True
        assert account['return_status'] == {'state': 'away', 'away_days': 2}


def test_retrospective_rules_preview_retains_membership_fields_without_writes():
    import test_cwl_main_bonus_preview as previews
    async def check():
        fixture = previews.PreviewRouteTests('runTest')
        await fixture.asyncSetUp()
        try:
            await fixture.ready(saved_details=True)
            fwa = {'#P2Y': {'state': 'home', 'away_days': None}}
            with patch('cwl_web.cwl_strike_records.fwa_accounts', AsyncMock(return_value=fwa)):
                before = fixture.dump()
                response = await fixture.call('GET', fixture.preview_path, fixture.owner)
                assert response.status == 200, await response.text()
                result = await response.json()
                assert fixture.dump() == before
            accounts = result['top_three'] + result['draw_pool'] + result['failed_accounts'] + result['incomplete_accounts']
            assert accounts
            for account in accounts:
                assert account['fwa_membership_known'] is True
                assert account['fwa_member'] is (account['tag'] == '#P2Y')
                assert account['return_status'] == fwa.get(account['tag'], {'state': 'unknown', 'away_days': None})
        finally:
            await fixture.asyncTearDown()
            fixture.doCleanups()
    asyncio.run(check())
