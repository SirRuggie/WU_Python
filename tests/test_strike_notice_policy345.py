"""Synthetic 345 late-finalization and disputed no-ping policy checks."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cwl_web.strike_notices import receipt_public
from extensions.strike_notice_delivery import send_notice
from tests.test_strike_notices import fixture, enable, event, rows, rest
from tests.test_strike_streaks import GUILD, CLAN
from utils.strike_notice_service import StrikeNoticeService
from utils.strike_notice_store import health
from utils.strike_notices import render_notice, sample_notice, serialize_notice
from utils.strike_store import war_key
from utils.strike_tracking import StrikeTracking


async def captured_snapshot(hours, *, clan_type='Tactical', prepared=False, recovery_delay=timedelta()):
    db, _, store = fixture()
    db.clans.rows['clan']['type'] = clan_type
    await enable(store)
    tracking = StrikeTracking(db)
    finalized = datetime.now(timezone.utc) - recovery_delay
    if recovery_delay:
        store.settings.rows[CLAN].update(enabled_since=finalized - timedelta(hours=1),
                                        confirmed_at=finalized - timedelta(minutes=30))
    war = {'clan_tag': CLAN, 'clan_name': 'Fixture clan', 'opponent_tag': '#8GG8',
           'opponent_name': 'Fixture opponent', 'end_time': finalized - timedelta(hours=hours),
           'state': 'warEnded', 'type': 'regular', 'complete': True,
           'attacks_per_member': 2, 'members': []}
    key = tracking.snapshot_key(GUILD, war)
    db.strike_war_snapshots.rows[key] = {'_id': key, 'guild_id': GUILD, 'clan_tag': CLAN,
        'war_key': war_key(war), 'war': war, 'status': 'observing', 'seen_active': True,
        'end_time': war['end_time']}
    cohort = SimpleNamespace(official_strike_cohort=AsyncMock(return_value=rows()))
    if prepared:
        await StrikeNoticeService(store, AsyncMock()).prepare(tracking, cohort, GUILD, war)
    await tracking.finalized(GUILD, war, now=finalized if recovery_delay else None, notice_enrolled=True)
    return db, store, tracking, war, cohort


@pytest.mark.parametrize('clan_type', ['FWA', 'Tactical'])
@pytest.mark.parametrize('hours,posted', [(1, True), (7, False)])
def test_finalization_window_controls_notice_and_late_receipt_is_healthy(clan_type, hours, posted):
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(hours, clan_type=clan_type)
        discord = rest()
        send = AsyncMock()
        async def deliver(notice_store, notice_event, notice_rows):
            return await send_notice(notice_store, discord, notice_event, notice_rows)
        send.side_effect = deliver
        service = StrikeNoticeService(store, send)
        await service.after_finalized(tracking, GUILD, war, strikes=cohort)
        assert (await tracking.snapshot(GUILD, war))['strike_notice_done']
        receipt = await store.latest_delivery(CLAN)
        if posted:
            assert receipt['state'] == 'sent', receipt.get('detail')
            assert discord.create_message.await_count == 1
        else:
            send.assert_not_awaited()
            discord.fetch_channel.assert_not_awaited()
            discord.create_message.assert_not_awaited()
            cohort.official_strike_cohort.assert_not_awaited()
            assert receipt['state'] == 'skipped' and receipt['detail'] == receipt['reason'] == 'Finalized late'
            assert receipt['rows'] == [] and receipt['message_ids'] == []
            status = await store.get_status(CLAN)
            assert not status['error'] and not status['delivery_problem']
            assert health(await store.get_settings(CLAN), status, receipt, datetime.now(timezone.utc))[0] == 'tracking'
            public = receipt_public(receipt)
            assert public['state'] == public['status'] == 'skipped'
            assert public['detail'] == 'Finalized late' and public['urls'] == []
        saved = deepcopy(receipt)
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=cohort)
        assert await store.latest_delivery(CLAN) == saved
        assert discord.create_message.await_count == int(posted)
    asyncio.run(run())


def test_timely_finalization_remains_eligible_when_recovery_runs_days_later():
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(1, recovery_delay=timedelta(days=2))
        send = AsyncMock(return_value={'state': 'sent'})
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=cohort)
        assert send.await_count == 1
        assert not store.deliveries.rows
    asyncio.run(run())


@pytest.mark.parametrize('elapsed,late', [(timedelta(hours=6), False),
    (timedelta(hours=6, microseconds=1), True)])
def test_finalization_boundary_uses_the_saved_finalized_timestamp(elapsed, late):
    ended = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert StrikeNoticeService._finalized_late({'end_time': ended}, ended + elapsed) is late
    assert StrikeNoticeService._finalized_late({'end_time': ended}, None) is False


def test_late_prepare_does_not_read_cohort_or_create_an_unfinalized_receipt():
    async def run():
        _, _, store = fixture()
        tracking = SimpleNamespace(prepare_notice=AsyncMock())
        cohort = SimpleNamespace(official_strike_cohort=AsyncMock())
        war = {'clan_tag': CLAN, 'end_time': datetime.now(timezone.utc) - timedelta(hours=7)}
        await StrikeNoticeService(store, AsyncMock()).prepare(tracking, cohort, GUILD, war)
        cohort.official_strike_cohort.assert_not_awaited()
        tracking.prepare_notice.assert_not_awaited()
        assert not store.deliveries.rows
    asyncio.run(run())


@pytest.mark.parametrize('state', ['claimed', 'uncertain', 'failed', 'sent'])
def test_late_skip_never_rewrites_an_existing_permanent_receipt(state):
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(7)
        notice_event = StrikeNoticeService._event(GUILD, war, await store.get_settings(CLAN))
        receipt = await store.claim(notice_event, rows())
        if state != 'claimed':
            await store.finish(receipt['_id'], state, ['777'] if state == 'sent' else [], detail='original outcome')
        before = await store.get_delivery(receipt['_id'])
        send = AsyncMock()
        await StrikeNoticeService(store, send).after_finalized(tracking, GUILD, war, strikes=cohort)
        assert await store.get_delivery(receipt['_id']) == before
        assert (await tracking.snapshot(GUILD, war))['strike_notice_done']
        send.assert_not_awaited()
    asyncio.run(run())


def test_late_skip_is_atomic_idempotent_and_clears_only_its_own_problem():
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(7)
        key = store.key(GUILD, war_key(war))
        await store.record_delivery_problem(CLAN, key, preparation=True)
        await store.record_delivery_problem(CLAN, 'different-event', preparation=True)
        service = StrikeNoticeService(store, AsyncMock())
        snapshot = await tracking.snapshot(GUILD, war)
        await asyncio.gather(*(service.deliver_snapshot(tracking, snapshot, strikes=cohort) for _ in range(2)))
        assert len(store.deliveries.rows) == 1
        config = await store.get_settings(CLAN)
        assert store.problem_key(key) not in config['delivery_problems']
        assert store.problem_key('different-event') in config['delivery_problems']
        assert (await store.latest_delivery(CLAN))['state'] == 'skipped'
    asyncio.run(run())


def test_late_rule_creates_no_receipt_for_unenrolled_or_unfinalized_snapshot():
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(7)
        original = await tracking.snapshot(GUILD, war)
        service = StrikeNoticeService(store, AsyncMock())
        for delta in ({'status': 'observing'}, {'strike_notice_enrolled': False}):
            await service.deliver_snapshot(tracking, {**original, **delta}, strikes=cohort)
        assert not store.deliveries.rows
    asyncio.run(run())


@pytest.mark.parametrize('marker', [{'link_status': 'disputed'}, {'link_reason': 'owner_conflict'}])
@pytest.mark.parametrize('test', [False, True])
def test_disputed_notice_names_the_account_without_mentions_even_with_stale_owner(marker, test):
    row = rows()[0] | marker
    content = str(serialize_notice(render_notice(event(), [row], test=test)))
    assert 'Disputed link · no ping' in content
    assert row['player_tag'] in content and 'name' in content
    assert '<@42>' not in content and '<@999>' not in content and '@everyone' not in content


def test_disputed_transport_never_allows_a_stale_owner_ping():
    async def run():
        _, _, store = fixture()
        discord = rest()
        disputed = rows()[0] | {'link_status': 'disputed', 'link_reason': 'owner_conflict'}
        receipt = await send_notice(store, discord, event(), [disputed])
        assert receipt['state'] == 'sent'
        assert discord.create_message.await_args.kwargs['user_mentions'] == []
        assert not discord.create_message.await_args.kwargs['role_mentions']
        assert not discord.create_message.await_args.kwargs['mentions_everyone']
    asyncio.run(run())


def test_sample_preview_includes_resolved_conflict_with_zero_mentions():
    sample_event, sample_rows = sample_notice({'tag': CLAN, 'name': 'Fixture clan'})
    content = str(serialize_notice(render_notice(sample_event, sample_rows, test=True)))
    assert 'Link conflict · used Sample clan member' in content and 'Sample conflict account' in content
    assert '#P2Q' in content and '<@' not in content
    assert any(row.get('link_status') == 'resolved_conflict' for row in sample_rows)
    assert any('link_status' not in row and row['member_id'] is None for row in sample_rows)


def test_late_existing_envelope_is_skipped_without_reconstructing_or_transporting():
    async def run():
        db, store, tracking, war, cohort = await captured_snapshot(7)
        snapshot = next(iter(db.strike_war_snapshots.rows.values()))
        snapshot['strike_notice'] = {
            'event': StrikeNoticeService._event(GUILD, war, await store.get_settings(CLAN)),
            'rows': rows(),
        }
        send = AsyncMock()
        await StrikeNoticeService(store, send).deliver_snapshot(tracking, deepcopy(snapshot), strikes=cohort)
        cohort.official_strike_cohort.assert_not_awaited()
        send.assert_not_awaited()
        assert (await store.latest_delivery(CLAN))['state'] == 'skipped'
        assert snapshot['strike_notice_done']
    asyncio.run(run())


def test_failed_late_receipt_write_keeps_enrollment_pending_for_safe_retry():
    async def run():
        _, store, tracking, war, cohort = await captured_snapshot(7)
        original = store.skip
        store.skip = AsyncMock(side_effect=RuntimeError('fixture unavailable'))
        service = StrikeNoticeService(store, AsyncMock())
        with pytest.raises(RuntimeError, match='fixture unavailable'):
            await service.after_finalized(tracking, GUILD, war, strikes=cohort)
        assert not (await tracking.snapshot(GUILD, war))['strike_notice_done']
        store.skip = original
        await service.after_finalized(tracking, GUILD, war, strikes=cohort)
        assert (await store.latest_delivery(CLAN))['state'] == 'skipped'
        assert (await tracking.snapshot(GUILD, war))['strike_notice_done']
    asyncio.run(run())


@pytest.mark.parametrize('reason', ['in_server', 'clashperk_preferred'])
def test_resolved_conflict_notice_mentions_only_the_chosen_owner(reason):
    async def run():
        _, _, store = fixture()
        discord = rest()
        chosen, other = 422222222222222222, 433333333333333333
        selected = rows()[0] | {
            'member_id': chosen, 'link_status': 'resolved_conflict', 'link_reason': reason,
            'link_owner_name': 'Chosen clan member',
            'link_candidates': {'clashking': other, 'clashperk': chosen},
        }
        receipt = await send_notice(store, discord, event(), [selected])
        assert receipt['state'] == 'sent'
        sent = discord.create_message.await_args.kwargs
        content = str(serialize_notice([sent['components']]))
        assert 'Link conflict · used Chosen clan member' in content
        assert f'<@{chosen}>' in content and str(other) not in content
        assert sent['user_mentions'] == [chosen]
        assert not sent['role_mentions'] and not sent['mentions_everyone']
    asyncio.run(run())


def test_resolved_conflict_sample_escapes_owner_and_account_without_raw_audit_ids():
    chosen, other = 422222222222222222, 433333333333333333
    selected = rows()[0] | {
        'member_id': chosen, 'link_status': 'resolved_conflict', 'link_reason': 'in_server',
        'link_owner_name': '@everyone <@999> **Chosen**',
        'link_candidates': {'clashking': other, 'clashperk': chosen},
    }
    for sample in (False, True):
        content = str(serialize_notice(render_notice(event(), [selected], test=sample)))
        assert 'Link conflict · used' in content and 'Chosen' in content
        assert '@everyone' not in content and '<@999>' not in content
        assert str(other) not in content
        assert (f'<@{chosen}>' in content) is not sample


def test_resolved_conflict_multiple_parts_mention_the_chosen_member_once():
    async def run():
        _, _, store = fixture()
        discord = rest()
        selected = [row | {'link_status': 'resolved_conflict', 'link_reason': 'clashperk_preferred',
            'link_owner_name': 'Chosen clan member', 'link_candidates': {'clashking': 57, 'clashperk': 42}}
            for row in rows(50)]
        receipt = await send_notice(store, discord, event(), selected)
        assert receipt['state'] == 'sent' and discord.create_message.await_count > 1
        assert [person for call in discord.create_message.await_args_list
                for person in call.kwargs['user_mentions']] == [42]
    asyncio.run(run())


def test_resolved_conflict_name_fallback_never_exposes_a_raw_id():
    selected = rows()[0] | {'member_id': 42, 'link_status': 'resolved_conflict',
        'link_reason': 'in_server', 'link_owner_name': '422222222222222222'}
    content = str(serialize_notice(render_notice(event(), [selected], test=True)))
    assert 'Link conflict · used Member' in content
    assert '422222222222222222' not in content
