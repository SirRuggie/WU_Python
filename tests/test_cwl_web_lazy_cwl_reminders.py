"""Isolated HTTP behavior for the Lazy CWL reminder settings and test flow."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from uuid import uuid4

from aiohttp import web
import pytest

from cwl_web import lazy_cwl_reminders as api


@pytest.fixture
def setup(monkeypatch):
    store = NS(get_settings=AsyncMock(return_value=None), history=AsyncMock(return_value=[]),
               own_reminders_enabled=AsyncMock(return_value=set()), get_status=AsyncMock(return_value=None),
               latest_scheduled_delivery=AsyncMock(return_value=None), active_missed_delivery=AsyncMock(return_value=None),
               save_settings=AsyncMock(),
               claim_delivery=AsyncMock(return_value=True), finish_delivery=AsyncMock())
    db = object()
    @asynccontextmanager
    async def mongo(request):
        yield db
    monkeypatch.setattr(api, 'mongo', mongo)
    monkeypatch.setattr(api, 'LazyCwlReminderStore', lambda db: store)
    monkeypatch.setattr(api, 'read_lazy_hosting_clans', AsyncMock(return_value=dict(
        season_id=5, label='December 2026', cycle='2026-12', clans=[{'tag': '#ABC', 'name': 'Lazy'}])), raising=False)
    monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '123456789012345678'}))
    channel = AsyncMock()
    monkeypatch.setattr(api, 'channel', channel)
    discord = AsyncMock(return_value={'id': '987654321098765432'})
    monkeypatch.setattr(api, 'discord', discord)
    req = NS(app={'providers': NS(home_roster_member_names=AsyncMock(return_value={})),
                  'store': NS(run_read=AsyncMock(return_value=api.read_lazy_hosting_clans.return_value))}, json=AsyncMock(return_value=dict(
        settings={**api.settings(), 'channel_id': '123456789012345679'}, revision=api.revision(None),
        clan_tag='#ABC', event='60', submission_id=str(uuid4()), mine=False, mention_me=True)))
    return req, store, channel, discord


def run(coro):
    return asyncio.run(coro)


def payload(call):
    if 'json' in call.kwargs:
        return call.kwargs['json']
    fields = {options['name']: value for options, _, value in call.kwargs['data']._fields}
    return json.loads(fields['payload_json'])


def test_default_response_uses_contract_and_drops_private_fields(setup):
    req, store, _, _ = setup
    store.history.return_value = [{'_id': 'secret', 'actor': '999', 'status': 'sent',
                                  'at': datetime.now(timezone.utc), 'event': '60', 'clan_tag': '#ABC'}]
    result = json.loads(run(api.read(req)).text)
    assert result['settings'] == dict(enabled=False, channel_id='', minutes=[240, 60], war_started=False)
    assert result['season'] == dict(id=5, label='December 2026', cycle='2026-12')
    assert result['clans'][0]['health'] == 'off'
    assert '_id' not in result['history'][0] and 'actor' not in result['history'][0]
    api.require_manage.assert_awaited_once_with(req, 'cwl')


def test_unavailable_snapshot_returns_explicit_error_and_empty_clans(setup):
    req, _, _, _ = setup
    req.app['store'].run_read.side_effect = api.DashboardDurabilityError('private failure')
    result = json.loads(run(api.read(req)).text)
    assert result['season'] is None and result['clans'] == []
    assert result['season_error'] and 'private failure' not in result['season_error']


def test_own_clan_reminders_show_skip_reason(setup):
    req, store, _, _ = setup
    store.own_reminders_enabled.return_value = {'#ABC'}
    result = json.loads(run(api.read(req)).text)['clans'][0]
    assert result['own_reminders'] is True and result['detail'] == 'Uses its own war reminders.'


@pytest.mark.parametrize('handler,write', [(api.read, False), (api.preview, False), (api.save, True), (api.test_send, True)])
def test_access_denied_before_data_or_destination_work(setup, handler, write):
    req, store, channel, discord = setup
    api.require_manage.side_effect = web.HTTPForbidden()
    with pytest.raises(web.HTTPForbidden):
        run(handler(req))
    req.json.assert_not_awaited()
    store.get_settings.assert_not_awaited()
    channel.assert_not_awaited()
    discord.assert_not_awaited()
    req.app['store'].run_read.assert_not_awaited()
    api.read_lazy_hosting_clans.assert_not_awaited()
    expected = {'write': True} if write else {}
    api.require_manage.assert_awaited_once_with(req, 'cwl', **expected)


@pytest.mark.parametrize('value', [None, [], 'bad', 42, {}, {'settings': {}}, {'settings': {**api.settings(), 'audience': 'zero'}},
                                  {'settings': {**api.settings(), 'enabled': 1}},
                                  {'settings': {**api.settings(), 'minutes': [0]}},
                                  {'settings': {**api.settings(), 'enabled': True}}])
def test_malformed_settings_are_400(value):
    with pytest.raises(web.HTTPBadRequest):
        api.candidate(value)


@pytest.mark.parametrize('value', [None, [], 'bad', 42])
def test_malformed_request_body_is_400(setup, value):
    req, store, _, _ = setup
    req.json.return_value = value
    with pytest.raises(web.HTTPBadRequest):
        run(api.save(req))
    store.save_settings.assert_not_awaited()


def test_invalid_json_is_400(setup):
    req, _, _, _ = setup
    req.json.side_effect = ValueError('fixture bad json')
    with pytest.raises(web.HTTPBadRequest):
        run(api.preview(req))


def test_save_normalizes_values_and_passes_version_actor(setup):
    req, store, channel, _ = setup
    req.json.return_value['settings']['minutes'] = [60, 240, 60]
    run(api.save(req))
    values, version, actor = store.save_settings.await_args.args
    assert values['minutes'] == [240, 60] and 'audience' not in values
    assert version == 0 and actor == '123456789012345678'
    channel.assert_awaited_once_with(req, '123456789012345679')
    api.require_manage.assert_awaited_once_with(req, 'cwl', write=True)
    api.read_lazy_hosting_clans.assert_not_awaited()
    req.app['store'].run_read.assert_awaited_once()


def test_stale_save_is_conflict(setup):
    req, store, _, _ = setup
    req.json.return_value['revision'] = 'old'
    with pytest.raises(web.HTTPConflict) as exc:
        run(api.save(req))
    assert exc.value.text == api.CONFLICT
    store.save_settings.assert_not_awaited()


def test_racing_save_is_conflict(setup):
    req, store, _, _ = setup
    store.save_settings.side_effect = api.SettingsConflict()
    with pytest.raises(web.HTTPConflict) as exc:
        run(api.save(req))
    assert exc.value.text == api.CONFLICT


def test_foreign_channel_prevents_claim_and_send(setup):
    req, store, channel, discord = setup
    channel.side_effect = web.HTTPBadRequest(text='Select a text or announcement channel in this server.')
    with pytest.raises(web.HTTPBadRequest):
        run(api.test_send(req))
    store.claim_delivery.assert_not_awaited()
    discord.assert_not_awaited()


def test_test_send_mentions_only_actor_and_records_receipt(setup):
    req, store, _, discord = setup
    req.json.return_value.update(user_id='999999999999999999', tester='999999999999999999')
    result = json.loads(run(api.test_send(req)).text)
    assert result['status'] == 'sent' and len(result['urls']) == 1
    assert result['clan_name'] == 'Lazy'
    assert store.claim_delivery.await_args.kwargs['clan_tag'] == '#ABC'
    assert store.claim_delivery.await_args.kwargs['clan_name'] == 'Lazy'
    assert payload(discord.await_args)['allowed_mentions']['users'] == ['123456789012345678']
    assert store.claim_delivery.await_args.args[0].startswith('lazy:test:')
    assert store.claim_delivery.await_args.kwargs['test'] is True
    assert store.finish_delivery.await_args.kwargs['status'] == 'sent'


def test_duplicate_test_never_sends(setup):
    req, store, _, discord = setup
    store.claim_delivery.return_value = False
    with pytest.raises(web.HTTPConflict):
        run(api.test_send(req))
    discord.assert_not_awaited()


def test_partial_failure_returns_uncertain_receipt_and_never_retries(setup, monkeypatch):
    req, store, _, discord = setup
    monkeypatch.setattr(api, 'samples', AsyncMock(return_value=[{'content': 'first'}, {'content': 'second'}]))
    discord.side_effect = [{'id': '1'}, TimeoutError()]
    result = json.loads(run(api.test_send(req)).text)
    assert result['status'] == 'uncertain' and len(result['urls']) == 1
    assert discord.await_count == 2
    assert store.finish_delivery.await_args.kwargs['status'] == 'uncertain'
    assert len(store.finish_delivery.await_args.kwargs['urls']) == 1


def test_failed_receipt_after_accepted_send_never_resends(setup):
    req, store, _, discord = setup
    store.finish_delivery.side_effect = [RuntimeError('fixture write failed'), None]
    result = json.loads(run(api.test_send(req)).text)
    assert result['status'] == 'uncertain' and len(result['urls']) == 1
    assert discord.await_count == 1


def test_preview_suppresses_mentions_and_uses_remaining_audience(setup):
    req, _, _, _ = setup
    result = json.loads(run(api.preview(req)).text)
    assert result['messages'][0]['allowed_mentions']['users'] == []
    assert 'Lazy' in result['messages'][0]['content']


@pytest.mark.parametrize('value', ['true', None, 1, []])
def test_malformed_sample_choice_is_400(setup, value):
    req, _, _, _ = setup
    req.json.return_value['mine'] = value
    with pytest.raises(web.HTTPBadRequest):
        run(api.preview(req))


def test_mine_accounts_use_only_signed_in_actor(setup, monkeypatch):
    req, _, _, _ = setup
    req.json.return_value['mine'] = True
    req.app['providers'].linked_tags = AsyncMock(return_value={'#P': True})
    req.app['providers'].clan_roster = AsyncMock(return_value={'members': [{'tag': '#P', 'name': 'Linked', 'town_hall': 18}]})
    result = json.loads(run(api.preview(req)).text)
    req.app['providers'].linked_tags.assert_awaited_once_with('123456789012345678')
    assert 'Linked' in result['messages'][0]['content']


@pytest.mark.parametrize('submission', ['', None, 42, 'not-a-uuid'])
def test_invalid_submission_is_400_before_destination_work(setup, submission):
    req, store, channel, discord = setup
    req.json.return_value['submission_id'] = submission
    with pytest.raises(web.HTTPBadRequest):
        run(api.test_send(req))
    channel.assert_not_awaited()
    store.claim_delivery.assert_not_awaited()
    discord.assert_not_awaited()


def test_mine_uses_only_the_selected_lazy_clan(setup):
    req, _, _, _ = setup
    req.json.return_value.update(mine=True, clan_tag='#DEF')
    api.read_lazy_hosting_clans.return_value['clans'].append({'tag': '#DEF', 'name': 'Lazy Two'})
    req.app['providers'].linked_tags = AsyncMock(return_value={'#P': True})
    req.app['providers'].clan_roster = AsyncMock(return_value={'members': [{'tag': '#P', 'name': 'Linked', 'town_hall': 18}]})
    result = json.loads(run(api.preview(req)).text)
    assert 'Linked' in result['messages'][0]['content'] and 'Lazy Two' in result['messages'][0]['content']
    req.app['providers'].clan_roster.assert_awaited_once_with('#DEF')
    req.app['providers'].linked_tags.assert_awaited_once_with('123456789012345678')


def test_cwl_sample_has_one_attack(setup, monkeypatch):
    req, _, _, _ = setup
    from cwl_web import war_reminder_samples
    rendered = []
    monkeypatch.setattr(war_reminder_samples.reminders, 'messages', lambda war, *args, **kwargs: rendered.append(war) or [])
    run(api.preview(req))
    assert rendered[0]['limit'] == 1


def test_routes_are_registered_under_manage_namespace():
    paths = {(route.method, route.path) for route in api.routes}
    assert paths == {('GET', '/api/cwl/manage/lazy-cwl-reminders'),
                     ('PUT', '/api/cwl/manage/lazy-cwl-reminders'),
                     ('POST', '/api/cwl/manage/lazy-cwl-reminders/preview'),
                     ('POST', '/api/cwl/manage/lazy-cwl-reminders/test')}


@pytest.mark.parametrize('handler', [api.preview, api.test_send])
@pytest.mark.parametrize('selected', [None, '', '#FOREIGN', [], 123])
def test_invalid_selected_clan_is_400_before_send_or_claim(setup, handler, selected):
    req, store, channel, discord = setup
    req.json.return_value['clan_tag'] = selected
    with pytest.raises(web.HTTPBadRequest) as exc:
        run(handler(req))
    assert exc.value.text == 'Select a Lazy clan.'
    store.claim_delivery.assert_not_awaited()
    channel.assert_not_awaited()
    discord.assert_not_awaited()


@pytest.mark.parametrize('handler', [api.preview, api.test_send])
def test_local_read_failure_rejects_selected_clan(setup, handler):
    req, store, channel, discord = setup
    req.app['store'].run_read.side_effect = api.DashboardDurabilityError('private')
    with pytest.raises(web.HTTPBadRequest) as exc:
        run(handler(req))
    assert exc.value.text == 'Select a Lazy clan.'
    store.claim_delivery.assert_not_awaited()
    channel.assert_not_awaited()
    discord.assert_not_awaited()
    api.read_lazy_hosting_clans.assert_not_awaited()


def test_uncertain_receipt_names_selected_clan(setup):
    req, _, _, discord = setup
    discord.side_effect = TimeoutError()
    result = json.loads(run(api.test_send(req)).text)
    assert result['status'] == 'uncertain' and result['clan_name'] == 'Lazy'


@pytest.mark.parametrize('snapshot', ['renamed', 'removed', 'unavailable'])
def test_scheduled_history_keeps_recorded_clan_name(setup, snapshot):
    req, store, _, _ = setup
    store.history.return_value = [{'clan_tag': '#ABC', 'clan_name': 'Lazy name when sent',
                                  'status': 'sent', 'event': '60', 'test': False}]
    if snapshot == 'renamed':
        api.read_lazy_hosting_clans.return_value['clans'][0]['name'] = 'Renamed Lazy clan'
    elif snapshot == 'removed':
        api.read_lazy_hosting_clans.return_value['clans'] = []
    else:
        req.app['store'].run_read.side_effect = api.DashboardDurabilityError('fixture snapshot unavailable')
    result = json.loads(run(api.read(req)).text)
    assert result['history'][0]['clan_name'] == 'Lazy name when sent'
    assert result['history'][0]['clan_tag'] == '#ABC'
    assert result['history'][0]['test'] is False


@pytest.mark.parametrize('reason', ['Maintenance', 'Account links', 'Channel', 'Clash', 'Dashboard data', 'Not running'])
def test_missed_receipt_keeps_safe_reason_and_scheduled_time(setup, reason):
    req, store, _, _ = setup
    now = datetime.now(timezone.utc)
    missed = {'status': 'missed', 'at': now, 'scheduled_at': now,
              'event': '60', 'detail': reason, '_id': 'private occurrence',
              'channel_id': 'private channel', 'actor': 'private actor'}
    store.history.return_value = [missed]
    store.active_missed_delivery.return_value = missed
    result = json.loads(run(api.read(req)).text)
    clan = result['clans'][0]
    assert clan['health'] == 'attention' and clan['detail'] == reason
    assert clan['latest']['status'] == 'missed'
    assert clan['latest']['scheduled_at'] == now.isoformat()
    assert result['history'][0]['detail'] == reason
    assert result['history'][0]['scheduled_at'] == now.isoformat()
    for field in ('_id', 'channel_id', 'actor'):
        assert field not in clan['latest'] and field not in result['history'][0]


@pytest.mark.parametrize('reason', ['private response body', {'secret': 'private'}, ['private'], 42])
def test_missed_receipt_does_not_expose_unrecognized_reason(setup, reason):
    req, store, _, _ = setup
    missed = {'status': 'missed', 'detail': reason, 'event': '60'}
    store.history.return_value = [missed]
    store.active_missed_delivery.return_value = missed
    result = json.loads(run(api.read(req)).text)
    assert result['clans'][0]['detail'] == 'Could not send this reminder.'
    assert result['history'][0]['detail'] == 'Could not send this reminder.'
    assert 'private' not in json.dumps(result)


@pytest.mark.parametrize('cleared_by', ['sent', 'war_end'])
def test_enabling_own_reminders_keeps_miss_until_success_or_war_end(setup, cleared_by):
    from test_lazy_reminder_missed420 import store as receipt_store
    from utils.lazy_cwl_reminder_store import occurrence_key

    req, store, _, _ = setup
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=12)
    state = {'war_start': start, 'war_end': now + timedelta(hours=12)}
    rows = [{'_id': occurrence_key('#ABC', start, '60'), 'clan_tag': '#ABC',
             'test': False, 'status': 'missed', 'event': '60',
             'at': now - timedelta(minutes=20), 'detail': 'Not running',
             'war_start': start, 'war_end': state['war_end']}]
    real = receipt_store(rows)
    store.get_status.return_value = state
    store.own_reminders_enabled.return_value = {'#ABC'}
    store.active_missed_delivery.side_effect = real.active_missed_delivery
    active = json.loads(run(api.read(req)).text)['clans'][0]
    assert active['own_reminders'] is True
    assert active['health'] == 'attention' and active['detail'] == 'Not running'
    assert active['latest']['status'] == 'missed'
    # The existing worker clears these fields when own reminders are enabled.
    state.update(war_start=None, war_end=None)
    cleared_state = json.loads(run(api.read(req)).text)['clans'][0]
    assert cleared_state['health'] == 'attention' and cleared_state['own_reminders'] is True

    if cleared_by == 'sent':
        rows.append({'_id': occurrence_key('#ABC', start, '30'), 'clan_tag': '#ABC',
                     'test': False, 'status': 'sent', 'event': '30',
                     'at': now - timedelta(minutes=10)})
    else:
        rows[0]['war_end'] = now - timedelta(seconds=1)
    cleared = json.loads(run(api.read(req)).text)['clans'][0]
    assert cleared['own_reminders'] is True
    assert cleared['health'] == 'off' and cleared['detail'] == 'Uses its own war reminders.'


@pytest.mark.parametrize('handler', [api.preview, api.test_send])
def test_preview_and_test_select_local_host_without_image_read(setup, handler):
    req, store, channel, discord = setup
    api.read_lazy_hosting_clans.side_effect = AssertionError('Image reads are forbidden for this page')
    result = json.loads(run(handler(req)).text)
    assert result
    req.app['store'].run_read.assert_awaited_once_with(api.lazy_hosting_clans)
    api.read_lazy_hosting_clans.assert_not_awaited()
    if handler is api.preview:
        channel.assert_not_awaited()
        discord.assert_not_awaited()
        store.claim_delivery.assert_not_awaited()
    else:
        channel.assert_awaited_once()
        discord.assert_awaited_once()
        store.claim_delivery.assert_awaited_once()


def test_ordinary_success_clears_miss_after_own_mode_and_status_changes(setup):
    from test_lazy_reminder_missed420 import store as receipt_store
    from utils.lazy_cwl_reminder_store import occurrence_key
    from utils.war_reminder_store import occurrence_key as own_occurrence_key

    req, store, _, _ = setup
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=12)
    state = {'war_start': start, 'war_end': now + timedelta(hours=12)}
    missed = {'_id': occurrence_key('#ABC', start, '60'), 'clan_tag': '#ABC',
              'test': False, 'status': 'missed', 'event': '60',
              'at': now - timedelta(minutes=20), 'detail': 'Not running',
              'war_start': start, 'war_end': state['war_end']}
    real = receipt_store([missed])
    store.get_status.return_value = state
    store.active_missed_delivery.side_effect = real.active_missed_delivery
    store.own_reminders_enabled.return_value = {'#ABC'}
    state.update(war_start=None, war_end=None)
    active = json.loads(run(api.read(req)).text)['clans'][0]
    assert active['own_reminders'] is True and active['health'] == 'attention'
    real.ordinary_receipts.rows.append({
        '_id': own_occurrence_key('#ABC', start, '30'), 'clan_tag': '#ABC',
        'test': False, 'status': 'sent', 'event': '30', 'at': now - timedelta(minutes=10)})
    cleared = json.loads(run(api.read(req)).text)['clans'][0]
    assert cleared['own_reminders'] is True and cleared['health'] == 'off'
    assert cleared['latest'] is None
    # Clearing remains effective if staff later switches this clan back to Lazy reminders.
    store.own_reminders_enabled.return_value = set()
    assert json.loads(run(api.read(req)).text)['clans'][0]['latest'] is None
