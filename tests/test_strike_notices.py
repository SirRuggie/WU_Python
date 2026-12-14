"""335 isolated storage, rendering, official attribution and transport regressions."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import hikari
import pytest
from bson.int64 import Int64

from extensions.commands.strikes import _finish_official_war
from extensions.strike_notice_delivery import send_notice, send_test
from tests.test_strike_streaks import setup, capture, war, GUILD, CLAN, PLAYER
from tests.test_strike_ux_backend import Collection as BaseCollection
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.discord_components import payload_budget
from utils.recruit_links import PlayerOwners
from utils.strike_notice_service import StrikeNoticeService
from utils.strike_notice_store import StrikeNoticeStore, SettingsConflict, settings, health, validate
from utils.strike_notices import render_notice, serialize_notice
from utils.strike_tracking import StrikeTracking

CHANNEL = '123456789012345678'
OTHER = '#PC9YGL0JQ'
NOW = datetime.now(timezone.utc)


class Collection(BaseCollection):
    async def update_one(self, query, update, upsert=False):
        result = await super().update_one(query, update, upsert=upsert)
        if result.matched_count:
            row = self.rows[query['_id']]
            for key, amount in update.get('$inc', {}).items():
                row[key] = row.get(key, 0) + amount
        return result


def fixture():
    db, strikes = setup()
    store = StrikeNoticeStore(db, settings_collection=Collection(), deliveries_collection=Collection())
    return db, strikes, store


async def enable(store):
    await store.save_settings(CLAN, None, {'enabled': True, 'channel_id': CHANNEL}, 9)


def event():
    return {'guild_id': WARRIORS_UNITED_GUILD_ID, 'war_key': 'fixture-war-key',
            'clan_tag': CLAN, 'clan_name': 'Fixture clan', 'opponent_name': 'Enemy',
            'channel_id': CHANNEL, 'war_end': NOW}


def rows(count=1):
    return [{'player_tag': PLAYER if index == 0 else OTHER, 'player_name': '@everyone <@999> **name**' + 'X' * 80,
             'member_id': 42, 'town_hall': 16, 'active_strikes': 2} for index in range(count)]


def rest():
    return SimpleNamespace(fetch_channel=AsyncMock(return_value=SimpleNamespace(
        guild_id=WARRIORS_UNITED_GUILD_ID, type=hikari.ChannelType.GUILD_TEXT)),
        create_message=AsyncMock(return_value=SimpleNamespace(id=777)))


def test_settings_disabled_default_validation_cas_and_enable_epoch():
    async def run():
        _, _, store = fixture()
        assert settings() == {'enabled': False, 'channel_id': ''}
        with pytest.raises(ValueError): validate({'enabled': True, 'channel_id': ''})
        with pytest.raises(ValueError): validate({'enabled': True, 'channel_id': 'not channel'})
        await enable(store)
        first = await store.get_settings(CLAN)
        assert first['version'] == 1
        await store.save_settings(CLAN, first, {'enabled': True, 'channel_id': '223456789012345678'}, 9)
        changed = await store.get_settings(CLAN)
        assert changed['enabled_since'] == first['enabled_since']
        with pytest.raises(SettingsConflict):
            await store.save_settings(CLAN, first, {'enabled': False, 'channel_id': CHANNEL}, 9)
        await store.save_settings(CLAN, changed, {'enabled': False, 'channel_id': CHANNEL}, 9)
        off = await store.get_settings(CLAN)
        await store.save_settings(CLAN, off, {'enabled': True, 'channel_id': CHANNEL}, 9)
        assert (await store.get_settings(CLAN))['enabled_since'] > first['enabled_since']
    asyncio.run(run())


def test_components_measured_escape_names_and_link_to_member_card():
    parts = render_notice(event(), rows(50))
    assert len(parts) > 1
    for part in serialize_notice(parts):
        count, text = payload_budget(part)
        assert count <= 40 and text <= 4000
        content = str(part)
        assert '@everyone' not in content and '<@999>' not in content
        assert '0/2' in content and '2 active strikes' in content
        assert '#my-strikes-title' in content and 'Gold_Footer.png' in content
    assert render_notice(event(), []) == []


def test_permanent_claim_duplicate_and_mentions_only_once_across_parts():
    async def run():
        _, _, store = fixture()
        discord = rest()
        result = await send_notice(store, discord, event(), rows(50))
        assert result['state'] == 'sent'
        count = discord.create_message.await_count
        assert count > 1
        users = [user for call in discord.create_message.await_args_list for user in call.kwargs['user_mentions']]
        assert users == [42]
        assert all(not call.kwargs['role_mentions'] and not call.kwargs['mentions_everyone'] for call in discord.create_message.await_args_list)
        nonces = [call.kwargs['nonce'] for call in discord.create_message.await_args_list]
        assert len(set(nonces)) == count and all(len(value) <= 25 for value in nonces)
        await send_notice(store, discord, event(), rows(50))
        assert discord.create_message.await_count == count
    asyncio.run(run())


def test_partial_timeout_and_restart_do_not_resend():
    async def run():
        _, _, store = fixture()
        discord = rest()
        discord.create_message.side_effect = [SimpleNamespace(id=777), TimeoutError('fixture')]
        receipt = await send_notice(store, discord, event(), rows(50))
        assert receipt['state'] == 'uncertain' and receipt['message_ids'] == ['777']
        before = discord.create_message.await_count
        await send_notice(store, discord, event(), rows(50))
        assert discord.create_message.await_count == before
        assert health({'enabled': True, 'channel_id': CHANNEL}, {}, receipt, NOW)[1] == 'Needs review'
    asyncio.run(run())


def test_cancellation_after_claim_leaves_uncertain_and_no_retry():
    async def run():
        _, _, store = fixture()
        discord = rest()
        discord.create_message.side_effect = asyncio.CancelledError
        with pytest.raises(asyncio.CancelledError):
            await send_notice(store, discord, event(), rows())
        receipt = await store.get_delivery(store.key(WARRIORS_UNITED_GUILD_ID, 'fixture-war-key'))
        assert receipt['state'] == 'uncertain'
        discord.create_message.side_effect = None
        await send_notice(store, discord, event(), rows())
        assert discord.create_message.await_count == 1
    asyncio.run(run())


def test_restart_after_claim_never_transports_and_test_is_separate_no_mentions():
    async def run():
        _, _, store = fixture()
        await store.claim(event(), rows())
        discord = rest()
        await send_notice(store, discord, event(), rows())
        discord.create_message.assert_not_awaited()
        request_id = str(uuid4())
        before = deepcopy(store.settings.rows)
        receipt = await send_test(store, discord, {'tag': CLAN, 'name': 'Sample'}, CHANNEL, request_id, 9)
        assert receipt['test'] and receipt['state'] == 'sent'
        assert discord.create_message.await_args.kwargs['user_mentions'] == []
        assert 'Test' in str(serialize_notice([discord.create_message.await_args.kwargs['components']]))
        assert store.settings.rows == before
        await send_test(store, discord, {'tag': CLAN}, CHANNEL, request_id, 9)
        assert discord.create_message.await_count == 1
    asyncio.run(run())


@pytest.mark.parametrize('guild_id,channel_type', [(1, hikari.ChannelType.GUILD_TEXT),
    (WARRIORS_UNITED_GUILD_ID, hikari.ChannelType.GUILD_VOICE)])
def test_destination_rejected_before_claim(guild_id, channel_type):
    async def run():
        _, _, store = fixture()
        discord = rest()
        discord.fetch_channel.return_value = SimpleNamespace(guild_id=guild_id, type=channel_type)
        with pytest.raises(ValueError): await send_notice(store, discord, event(), rows())
        discord.create_message.assert_not_awaited()
        assert not store.deliveries.rows
    asyncio.run(run())


def test_fresh_cohort_survives_partial_attempts_excludes_import_duplicate():
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        item['members'].append({'tag': OTHER, 'attacks': 0})
        strikes.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=(), conflicts=(OTHER,)))
        result = await strikes.process_war(GUILD, item, official_capture=True)
        assert result['strikes'] == 1 and result['deferred_count'] == 1
        strikes.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=(), conflicts=()))
        result = await strikes.process_war(GUILD, item, official_capture=True)
        assert result['strikes'] == 1 and result['existing'] == 1
        assert len(await strikes.official_strike_cohort(GUILD, item)) == 2
        saved = next(iter(db.strike_records.rows.values()))
        saved.pop('official_capture_token')
        saved['import_id'] = 'preexisting'
        assert len(await strikes.official_strike_cohort(GUILD, item)) == 1
    asyncio.run(run())


def test_finalization_handoff_recovers_only_explicit_enrollment_and_no_imports():
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        snapshot = next(iter(db.strike_war_snapshots.rows.values()))
        snapshot['clan_tag'] = CLAN
        send = AsyncMock(return_value={'state': 'sent'})
        notices = StrikeNoticeService(store, send)
        await strikes.process_war(GUILD, item, official_capture=True)
        await notices.prepare(tracking, strikes, GUILD, item)
        send.assert_not_awaited()
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        assert send.await_count == 1
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        assert send.await_count == 1
        assert snapshot.get('strike_notice_done')
        # Finalized legacy history has no envelope and is never enrolled by recovery.
        db.strike_war_snapshots.rows['old'] = {**deepcopy(snapshot), '_id': 'old'}
        db.strike_war_snapshots.rows['old'].pop('strike_notice', None)
        db.strike_war_snapshots.rows['old'].pop('strike_notice_enrolled', None)
        db.strike_war_snapshots.rows['old']['strike_notice_done'] = False
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        assert send.await_count == 1
    asyncio.run(run())


def test_changed_settings_skip_and_zero_strike_war_only_updates_last_check():
    async def run():
        db, strikes, store = fixture()
        tracking = StrikeTracking(db)
        send = AsyncMock()
        notices = StrikeNoticeService(store, send)
        await enable(store)
        item = await capture(db, strikes, 1, attacks=2, apply=False)
        await _finish_official_war(tracking, strikes, GUILD, item, notices=notices)
        assert (await tracking.snapshot(GUILD, item))['status'] == 'finalized'
        send.assert_not_awaited()
        assert (await store.get_status(CLAN))['checked_at']
        item = await capture(db, strikes, 2, attacks=0, apply=False)
        await strikes.process_war(GUILD, item, official_capture=True)
        await notices.prepare(tracking, strikes, GUILD, item)
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        config = await store.get_settings(CLAN)
        await store.save_settings(CLAN, config, {'enabled': False, 'channel_id': CHANNEL}, 9)
        await notices.after_finalized(tracking, GUILD, item, strikes=strikes)
        send.assert_not_awaited()
    asyncio.run(run())


def test_notice_failure_does_not_roll_back_finalization():
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        send = AsyncMock(side_effect=RuntimeError('fixture'))
        notices = StrikeNoticeService(store, send)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        assert await _finish_official_war(tracking, strikes, GUILD, item, notices=notices) == (1, 0, 0, 0)
        assert (await tracking.snapshot(GUILD, item))['status'] == 'finalized'
        assert len(db.strike_records.rows) == 1
    asyncio.run(run())


def test_bson_integer_th_and_count_are_supported():
    row = rows()[0] | {'town_hall': Int64(16), 'active_strikes': Int64(2)}
    assert '2 active strikes' in str(serialize_notice(render_notice(event(), [row])))


def test_unknown_discord_receipt_is_uncertain():
    async def run():
        _, _, store = fixture()
        discord = rest()
        discord.create_message.return_value = SimpleNamespace(id=None)
        result = await send_notice(store, discord, event(), rows())
        assert result['state'] == 'uncertain' and result['message_ids'] == []
    asyncio.run(run())


def test_http_test_adapter_uses_same_claim_and_explicit_empty_mentions(monkeypatch):
    import json
    from extensions.strike_notice_delivery import send_http_test
    class Form:
        def __init__(self): self.fields = {}
        def add_field(self, name, value, **options): self.fields[name] = value
    monkeypatch.setattr('extensions.strike_notice_delivery.aiohttp.FormData', Form)
    async def run():
        _, _, store = fixture()
        calls = []
        async def request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            return {'guild_id': str(WARRIORS_UNITED_GUILD_ID), 'type': 0} if method == 'GET' else {'id': '777'}
        result = await send_http_test(store, request, {'tag': CLAN, 'name': 'Fixture'}, CHANNEL, str(uuid4()), 9)
        assert result['state'] == 'sent' and result['test']
        post = next(call for call in calls if call[0] == 'POST')
        assert post[2]['allow_redirects'] is False
        payload = json.loads(post[2]['data'].fields['payload_json'])
        assert payload['allowed_mentions'] == {'parse': [], 'users': [], 'roles': [], 'replied_user': False}
        assert payload['flags'] == 32768 and payload['enforce_nonce']
        assert post[2]['data'].fields['files[0]'].startswith(b'\x89PNG')
    asyncio.run(run())


def test_issue_priority_survives_later_success_and_test_receipts_do_not_set_last_posted():
    async def run():
        _, _, store = fixture()
        await enable(store)
        receipt = await store.claim(event(), rows())
        await store.finish(receipt['_id'], 'uncertain', [])
        newer = event() | {'war_key': 'next-war'}
        receipt = await store.claim(newer, rows())
        await store.finish(receipt['_id'], 'sent', ['1'])
        assert (await store.latest_delivery(CLAN))['state'] == 'uncertain'
        before = (await store.get_status(CLAN))['last_posted_at']
        receipt = await store.claim(event(), rows(), test=True, request_id=str(uuid4()))
        await store.finish(receipt['_id'], 'sent', ['2'])
        assert (await store.get_status(CLAN))['last_posted_at'] == before
        assert len(await store.recent_deliveries(CLAN, test=True)) == 1
    asyncio.run(run())


def test_concurrent_finalization_and_duplicate_callback_post_once():
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        discord = rest()
        async def send(owner, event, cohort): return await send_notice(owner, discord, event, cohort)
        notices = StrikeNoticeService(store, send)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        await asyncio.gather(*[_finish_official_war(tracking, strikes, GUILD, item, notices=notices) for _ in range(2)])
        assert discord.create_message.await_count == 1
        assert (await tracking.snapshot(GUILD, item))['status'] == 'finalized'
        await notices.after_finalized(tracking, GUILD, item, strikes=strikes)
        assert discord.create_message.await_count == 1
    asyncio.run(run())


def test_switch_off_during_destination_lookup_stops_before_claim():
    async def run():
        _, _, store = fixture()
        await enable(store)
        config = await store.get_settings(CLAN)
        current_event = event() | {'enabled_since': config['enabled_since']}
        discord = rest()
        async def fetch(_):
            await store.save_settings(CLAN, config, {'enabled': False, 'channel_id': CHANNEL}, 9)
            return SimpleNamespace(guild_id=WARRIORS_UNITED_GUILD_ID, type=hikari.ChannelType.GUILD_TEXT)
        discord.fetch_channel.side_effect = fetch
        assert await send_notice(store, discord, current_event, rows()) is None
        discord.create_message.assert_not_awaited()
        assert not store.deliveries.rows
    asyncio.run(run())


def test_switch_off_between_parts_stops_remaining_delivery():
    async def run():
        _, _, store = fixture()
        await enable(store)
        config = await store.get_settings(CLAN)
        current_event = event() | {'enabled_since': config['enabled_since']}
        discord = rest()
        async def create(*_, **__):
            await store.save_settings(CLAN, config, {'enabled': False, 'channel_id': CHANNEL}, 9)
            return SimpleNamespace(id=777)
        discord.create_message.side_effect = create
        result = await send_notice(store, discord, current_event, rows(50))
        assert discord.create_message.await_count == 1
        assert result['state'] == 'failed' and result['message_ids'] == ['777']
    asyncio.run(run())


def test_status_updates_do_not_change_revision_and_first_save_keeps_cas():
    from utils.strike_notice_store import revision
    async def run():
        _, _, store = fixture()
        await store.record_check(CLAN)
        before = await store.get_settings(CLAN)
        assert revision(before) == '0'
        await store.record_check(CLAN, detail='changed')
        assert revision(await store.get_settings(CLAN)) == '0'
        await store.save_settings(CLAN, before, {'enabled': False, 'channel_id': CHANNEL}, 9)
        assert revision(await store.get_settings(CLAN)) == '1'
        assert revision({'version': Int64(7)}) == '7'
        for bad in (-1, True, '1', None):
            with pytest.raises(ValueError): revision({'version': bad})
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['500', 'timeout'])
def test_scheduled_raw_transport_makes_exactly_one_post_on_ambiguous_result(monkeypatch, failure):
    from extensions.strike_notice_delivery import BotNoticeRest
    calls = []
    class Response:
        def __init__(self, method):
            self.method = method
            self.status = 200 if method == 'GET' else 500 if failure == '500' else 200
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def json(self):
            if self.method == 'GET': return {'guild_id': str(WARRIORS_UNITED_GUILD_ID), 'type': 0}
            raise TimeoutError('fixture ambiguous reply')
    class Session:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return Response(method)
    monkeypatch.setattr('extensions.strike_notice_delivery.aiohttp.ClientSession', Session)
    async def run():
        _, _, store = fixture()
        raw = BotNoticeRest(token='fixture-token')
        result = await send_notice(store, raw, event(), rows())
        assert result['state'] == 'uncertain'
        await send_notice(store, raw, event(), rows())
        posts = [call for call in calls if call[0] == 'POST']
        assert len(posts) == 1
        assert posts[0][2]['allow_redirects'] is False
    asyncio.run(run())


@pytest.mark.parametrize('phase', ['settings', 'cohort', 'envelope'])
def test_failed_preparation_remains_enrolled_and_later_recovers_once(phase):
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        send = AsyncMock(return_value={'state': 'sent'})
        notices = StrikeNoticeService(store, send)
        owner, method = ((store, 'get_settings') if phase == 'settings' else
                         (strikes, 'official_strike_cohort') if phase == 'cohort' else (tracking, 'prepare_notice'))
        original = getattr(owner, method)
        setattr(owner, method, AsyncMock(side_effect=RuntimeError('fixture outage')))
        assert await _finish_official_war(tracking, strikes, GUILD, item, notices=notices) == (1, 0, 0, 0)
        snapshot = await tracking.snapshot(GUILD, item)
        assert snapshot['status'] == 'finalized' and snapshot['strike_notice_enrolled']
        assert not snapshot['strike_notice_done'] and 'strike_notice' not in snapshot
        send.assert_not_awaited()
        setattr(owner, method, original)
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        assert send.await_count == 1
        final = await tracking.snapshot(GUILD, item)
        assert final['strike_notice_done']
        frozen = deepcopy(final)
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        assert await tracking.snapshot(GUILD, item) == frozen
    asyncio.run(run())


def test_recovery_preserves_original_totals_after_later_manual_import_and_removal():
    async def run():
        db, strikes, store = fixture()
        db.strike_records = Collection()
        db.strike_imports = Collection()
        await enable(store)
        prior = await strikes.add_manual(GUILD, PLAYER, 'before', 9)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        send = AsyncMock(return_value={'state': 'sent'})
        notices = StrikeNoticeService(store, send)
        notices.prepare = AsyncMock(side_effect=RuntimeError('fixture outage'))
        notices.after_finalized = AsyncMock()  # crash immediately after the durable finalization marker
        await _finish_official_war(tracking, strikes, GUILD, item, notices=notices)
        await strikes.add_manual(GUILD, PLAYER, 'later manual', 9)
        preview = await strikes.preview_import(GUILD, [war(-2, attacks=0)], 9)
        await strikes.apply_import(GUILD, preview['preview_id'], 9)
        await strikes.revoke(GUILD, prior['_id'], 9, 'later removal')
        assert (await strikes.history(GUILD, player_tag=PLAYER, status='active'))['total'] == 3
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        cohort = send.await_args.args[2]
        assert len(cohort) == 1 and cohort[0]['player_tag'] == PLAYER
        assert cohort[0]['active_strikes'] == 2
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        assert send.await_count == 1
    asyncio.run(run())


@pytest.mark.parametrize('change', ['enable', 'reenable', 'channel'])
def test_recovery_does_not_apply_settings_changed_after_finalization(change):
    async def run():
        db, strikes, store = fixture()
        if change != 'enable': await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        before = await store.get_settings(CLAN)
        if change == 'reenable':
            await store.save_settings(CLAN, before, {'enabled': False, 'channel_id': CHANNEL}, 9)
            before = await store.get_settings(CLAN)
        channel = '223456789012345678' if change == 'channel' else CHANNEL
        await store.save_settings(CLAN, before, {'enabled': True, 'channel_id': channel}, 9)
        send = AsyncMock()
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        assert (await tracking.snapshot(GUILD, item))['strike_notice_done']
        if change == 'channel':
            receipt = await store.latest_delivery(CLAN)
            assert receipt['review_required'] and health(await store.get_settings(CLAN), {}, receipt, NOW)[1] == 'Needs review'
    asyncio.run(run())


@pytest.mark.parametrize('pause', ['cas', 'confirmation'])
def test_settings_write_commit_barriers_cannot_enable_hindsight_delivery(pause):
    async def run():
        db, strikes, store = fixture()
        await store.save_settings(CLAN, None, {'enabled': False, 'channel_id': CHANNEL}, 9)
        before = await store.get_settings(CLAN)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        entered, release = asyncio.Event(), asyncio.Event()
        update = store.settings.update_one
        async def gated(query, values, **options):
            is_cas = '$inc' in values
            if (pause == 'cas' and is_cas) or (pause == 'confirmation' and values.get('$set', {}).get('confirmed_at') is not None):
                entered.set()
                await release.wait()
            return await update(query, values, **options)
        store.settings.update_one = gated
        task = asyncio.create_task(store.save_settings(CLAN, before, {'enabled': True, 'channel_id': CHANNEL}, 9))
        await entered.wait()
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        send = AsyncMock()
        notices = StrikeNoticeService(store, send)
        if pause == 'confirmation':
            await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        release.set()
        await task
        await notices.recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        receipt = await store.latest_delivery(CLAN)
        assert receipt['review_required']
    asyncio.run(run())


def test_old_settings_confirmation_cannot_stamp_a_newer_version():
    async def run():
        _, _, store = fixture()
        entered, release = asyncio.Event(), asyncio.Event()
        update = store.settings.update_one
        async def gated(query, values, **options):
            if '$inc' not in values and query.get('version') == 1:
                entered.set()
                await release.wait()
            return await update(query, values, **options)
        store.settings.update_one = gated
        first = asyncio.create_task(store.save_settings(CLAN, None, {'enabled': True, 'channel_id': CHANNEL}, 9))
        await entered.wait()
        before = await store.get_settings(CLAN)
        await store.save_settings(CLAN, before, {'enabled': False, 'channel_id': CHANNEL}, 10)
        newer = deepcopy(await store.get_settings(CLAN))
        release.set()
        await first
        assert await store.get_settings(CLAN) == newer
        assert newer['version'] == 2 and newer['enabled'] is False
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('recorded_at', None), ('expires_at', 'broken'), ('revoked_at', 'broken')])
def test_unknown_historical_totals_become_durable_needs_review(field, value):
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        next(iter(db.strike_records.rows.values()))[field] = value
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        send = AsyncMock()
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        receipt = await store.latest_delivery(CLAN)
        assert receipt['review_required']
        assert 'active_strikes' not in receipt['rows'][0]
    asyncio.run(run())


def test_known_th_falls_back_to_text_when_emoji_snapshot_is_cold(monkeypatch):
    monkeypatch.setattr('utils.strike_notices.town_hall_emoji', lambda _: None)
    rendered = str(serialize_notice(render_notice(event(), rows())))
    assert 'TH16' in rendered and 'TH unknown' not in rendered


def test_finalization_write_interval_does_not_authorize_a_concurrent_enable():
    async def run():
        db, strikes, store = fixture()
        await store.save_settings(CLAN, None, {'enabled': False, 'channel_id': CHANNEL}, 9)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        entered, release = asyncio.Event(), asyncio.Event()
        update = db.strike_war_snapshots.update_one
        async def gated(query, values, **options):
            if values.get('$set', {}).get('status') == 'finalized':
                entered.set()
                await release.wait()
            return await update(query, values, **options)
        db.strike_war_snapshots.update_one = gated
        finalizing = asyncio.create_task(tracking.finalized(GUILD, item, notice_enrolled=True))
        await entered.wait()
        before = await store.get_settings(CLAN)
        await store.save_settings(CLAN, before, {'enabled': True, 'channel_id': CHANNEL}, 9)
        release.set()
        await finalizing
        snapshot = await tracking.snapshot(GUILD, item)
        config = await store.get_settings(CLAN)
        assert snapshot['finalized_at'] < config['confirmed_at'] < snapshot['finalization_confirmed_at']
        send = AsyncMock()
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        assert (await store.latest_delivery(CLAN))['review_required']
    asyncio.run(run())


@pytest.mark.parametrize('change', ['settings', 'manual', 'remove', 'expiry'])
def test_prepared_envelope_does_not_claim_counts_changed_during_finalization(change):
    async def run():
        db, strikes, store = fixture()
        db.strike_records = Collection()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        send = AsyncMock()
        notices = StrikeNoticeService(store, send)
        await notices.prepare(tracking, strikes, GUILD, item)
        strike_id = next(iter(db.strike_records.rows))
        if change == 'expiry':
            db.strike_records.rows[strike_id]['expires_at'] = datetime.now(timezone.utc) + timedelta(milliseconds=100)
        entered, release = asyncio.Event(), asyncio.Event()
        update = db.strike_war_snapshots.update_one
        async def gated(query, values, **options):
            if values.get('$set', {}).get('status') == 'finalized':
                entered.set()
                await release.wait()
            return await update(query, values, **options)
        db.strike_war_snapshots.update_one = gated
        finalizing = asyncio.create_task(tracking.finalized(GUILD, item, notice_enrolled=True))
        await entered.wait()
        if change == 'settings':
            before = await store.get_settings(CLAN)
            await store.save_settings(CLAN, before, {'enabled': True, 'channel_id': '223456789012345678'}, 9)
        elif change == 'manual':
            await strikes.add_manual(GUILD, PLAYER, 'concurrent', 9)
        elif change == 'remove':
            await strikes.revoke(GUILD, strike_id, 9, 'concurrent removal')
        else:
            await asyncio.sleep(0.11)
        release.set()
        await finalizing
        await notices.after_finalized(tracking, GUILD, item, strikes=strikes)
        send.assert_not_awaited()
        receipt = await store.latest_delivery(CLAN)
        assert receipt['review_required']
        assert all('active_strikes' not in row for row in receipt['rows'])
    asyncio.run(run())


def test_removal_started_before_finalization_but_acknowledged_after_it_is_unknown():
    async def run():
        db, strikes, store = fixture()
        db.strike_records = Collection()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        strike_id = next(iter(db.strike_records.rows))
        entered, release = asyncio.Event(), asyncio.Event()
        update = db.strike_records.find_one_and_update
        async def gated(*args, **kwargs):
            entered.set()
            await release.wait()
            return await update(*args, **kwargs)
        db.strike_records.find_one_and_update = gated
        removing = asyncio.create_task(strikes.revoke(GUILD, strike_id, 9, 'in flight'))
        await entered.wait()
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        release.set()
        await removing
        send = AsyncMock()
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        assert (await store.latest_delivery(CLAN))['review_required']
    asyncio.run(run())


def test_prepared_counts_are_recomputed_after_a_write_definitely_before_finalization():
    async def run():
        db, strikes, store = fixture()
        await enable(store)
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await strikes.process_war(GUILD, item, official_capture=True)
        send = AsyncMock(return_value={'state': 'sent'})
        notices = StrikeNoticeService(store, send)
        await notices.prepare(tracking, strikes, GUILD, item)
        assert (await tracking.snapshot(GUILD, item))['strike_notice']['rows'][0]['active_strikes'] == 1
        await strikes.add_manual(GUILD, PLAYER, 'before tracking finalized', 9)
        await tracking.finalized(GUILD, item, notice_enrolled=True)
        await notices.after_finalized(tracking, GUILD, item, strikes=strikes)
        assert send.await_args.args[2][0]['active_strikes'] == 2
        assert (await tracking.snapshot(GUILD, item))['strike_notice_confirmed']
    asyncio.run(run())


@pytest.mark.parametrize('attacks,kind', [(2, 'completed'), (1, 'missed')])
def test_non_strike_rows_have_no_additional_intake_metadata(attacks, kind):
    async def run():
        db, strikes, _ = fixture()
        await strikes.process_war(GUILD, war(1, attacks=attacks))
        row = next(iter(db.strike_records.rows.values()))
        assert row['kind'] == kind
        assert not {'recorded_version', 'recording_started_at', 'recorded_at'} & row.keys()
    asyncio.run(run())


@pytest.mark.parametrize('phase', ['intake', 'removal', 'finalization', 'settings'])
def test_optional_timing_writes_are_bounded_and_leave_conservative_unknown(monkeypatch, phase):
    async def run():
        db, strikes, store = fixture()
        db.strike_records = Collection()
        monkeypatch.setattr('utils.strike_store.NOTICE_METADATA_TIMEOUT', 0.01)
        monkeypatch.setattr('utils.strike_tracking.NOTICE_METADATA_TIMEOUT', 0.01)
        monkeypatch.setattr('utils.strike_notice_store.NOTICE_METADATA_TIMEOUT', 0.01)
        if phase != 'settings': await enable(store)
        owner = db.strike_records if phase in ('intake', 'removal') else db.strike_war_snapshots if phase == 'finalization' else store.settings
        update = owner.update_one
        stalled_calls = []
        async def stall(query, values, **options):
            fields = values.get('$set', {})
            target = {'intake': 'recorded_at', 'removal': 'revocation_recorded_at',
                      'finalization': 'finalization_confirmed_at', 'settings': 'confirmed_at'}[phase]
            if fields.get(target) is not None:
                stalled_calls.append(1)
                await asyncio.Event().wait()
            return await update(query, values, **options)
        owner.update_one = stall
        if phase == 'settings':
            await asyncio.wait_for(enable(store), 1)
            assert (await store.get_settings(CLAN))['confirmed_at'] is None
        tracking = StrikeTracking(db)
        item = await capture(db, strikes, 1, attacks=0, apply=False)
        next(iter(db.strike_war_snapshots.rows.values()))['clan_tag'] = CLAN
        await asyncio.wait_for(strikes.process_war(GUILD, item, official_capture=True), 1)
        if phase == 'removal':
            identity = next(iter(db.strike_records.rows))
            removed = await asyncio.wait_for(strikes.revoke(GUILD, identity, 9, 'fixture'), 1)
            assert removed['status'] == 'removed'
        await asyncio.wait_for(tracking.finalized(GUILD, item, notice_enrolled=True), 1)
        assert (await tracking.snapshot(GUILD, item))['status'] == 'finalized'
        send = AsyncMock()
        await StrikeNoticeService(store, send).recover(tracking, GUILD, CLAN, strikes=strikes)
        send.assert_not_awaited()
        assert (await store.latest_delivery(CLAN))['review_required']
        assert len(stalled_calls) == 1
    asyncio.run(run())
