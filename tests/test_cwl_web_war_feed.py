"""Fixture-only HTTP contracts: authorization, samples and durable send boundaries."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aiohttp import web

from cwl_web import war_feed as api

CHANNEL = '123456789012345679'
CWL = '123456789012345680'
TAG = '#P0LY'
OTHER = '#P0LQ'


@pytest.fixture
def setup(monkeypatch):
    config = dict(enabled=False, channel_id=CHANNEL, cwl_channel_id=CWL, version=1)
    row = dict(tag=TAG, name='@everyone **Warriors**', type='FWA')
    store = NS(clan=AsyncMock(return_value=row), get_settings=AsyncMock(return_value=config),
        recent_boards=AsyncMock(return_value=[]), get_status=AsyncMock(return_value=None),
        latest_board=AsyncMock(return_value=None), family_overview=AsyncMock(return_value=[(row, config, None, None)]),
        save_settings=AsyncMock(), claim_test=AsyncMock(return_value=True),
        finish_test=AsyncMock(return_value=True), copy_targets=AsyncMock(return_value=[]))
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    monkeypatch.setattr(api, 'WarFeedStore', lambda db: store)
    monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '123456789012345678'}))
    transport = AsyncMock(return_value={'guild_id': str(api.GUILD_ID), 'type': 0, 'id': '456'})
    monkeypatch.setattr(api, 'discord', transport)
    request = NS(app={'server_management_discord': transport}, match_info={'tag': TAG}, json=AsyncMock(return_value=dict(
        settings=api.settings(config), revision=api.revision(config),
        event='battle', request_id=str(uuid4()))))
    return request, store, transport


def decode(response):
    return json.loads(response.text)


def outgoing(call):
    if 'json' in call.kwargs:
        return call.kwargs['json']
    fields = {options['name']: value for options, headers, value in call.kwargs['data']._fields}
    return json.loads(fields['payload_json'])


@pytest.mark.parametrize('handler', [api.read, api.overview, api.save, api.preview,
                                     api.test_send, api.copy_targets, api.copy_settings])
def test_denied_before_request_or_storage_or_discord(setup, monkeypatch, handler):
    request, store, transport = setup
    monkeypatch.setattr(api, 'require_manage', AsyncMock(side_effect=web.HTTPForbidden()))
    with pytest.raises(web.HTTPForbidden):
        asyncio.run(handler(request))
    request.json.assert_not_awaited()
    store.clan.assert_not_awaited()
    store.family_overview.assert_not_awaited()
    store.save_settings.assert_not_awaited()
    transport.assert_not_awaited()


@pytest.mark.parametrize('handler', [api.save, api.test_send, api.copy_settings])
def test_writes_require_admin_write_permission(setup, handler):
    request, _, _ = setup
    if handler is api.copy_settings:
        request.json.return_value = dict(revision='old', fields=['enabled'], targets=[dict(tag=OTHER, revision='old')])
    if handler is api.save:
        request.json.return_value = {key: value for key, value in request.json.return_value.items() if key in ('settings', 'revision')}
    try:
        asyncio.run(handler(request))
    except web.HTTPException:
        pass
    assert api.require_manage.await_args_list[0].kwargs == {'write': True}


@pytest.mark.parametrize('event', ['preparation', 'battle', 'part2', 'full', 'cwl', 'ended'])
def test_preview_is_exact_shared_sample_payload_and_never_transports(setup, event):
    request, store, transport = setup
    request.json.return_value['event'] = event
    result = decode(asyncio.run(api.preview(request)))
    assert result['messages'] == api.sample_messages({'name': '@everyone **Warriors**'}, event)
    assert all(message['allowed_mentions'] == dict(parse=[], users=[], roles=[], replied_user=False) for message in result['messages'])
    assert all(message['flags'] == 32768 for message in result['messages'])
    assert '@everyone' not in json.dumps(result)
    transport.assert_not_awaited()
    store.claim_test.assert_not_awaited()


@pytest.mark.parametrize('body', [None, [], 'invalid', 42, {}, {'settings': {'enabled': True}}])
def test_bad_settings_is_client_error(body):
    with pytest.raises(web.HTTPBadRequest):
        api.candidate(body)


@pytest.mark.parametrize('event', [None, True, 1, [], {}, 'live', 'x' * 10000])
def test_bad_event_is_client_error(event):
    with pytest.raises(web.HTTPBadRequest):
        api.event_key({'event': event})


def test_read_and_overview_match_contract_without_private_claim_tokens(setup):
    request, store, transport = setup
    board = dict(state='inWar', created_at=datetime.now(timezone.utc), channel_id=CHANNEL,
                 message_ids=['111'], parts=[dict(state='sent', token='private', message_id='111')])
    store.recent_boards.return_value = [board]
    store.latest_board.return_value = board
    store.family_overview.return_value = [({'tag': TAG, 'name': 'Warriors', 'type': 'FWA'}, store.get_settings.return_value, None, board)]
    detail = decode(asyncio.run(api.read(request)))
    assert set(detail) == {'settings', 'revision', 'history', 'status', 'health'}
    assert 'private' not in json.dumps(detail)
    overview = decode(asyncio.run(api.overview(request)))
    assert set(overview) == {'clans', 'generated_at'}
    assert set(overview['clans'][0]) == {'clan', 'settings', 'revision', 'health', 'checked_at', 'last_delivery'}
    transport.assert_not_awaited()


@pytest.mark.parametrize(('guild', 'kind'), [('foreign', 0), (str(api.GUILD_ID), 2), (str(api.GUILD_ID), 4)])
def test_foreign_or_non_text_destination_rejected_before_claim(setup, guild, kind):
    request, store, transport = setup
    transport.return_value = dict(guild_id=guild, type=kind)
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.test_send(request))
    store.claim_test.assert_not_awaited()
    assert transport.await_count == 1


def test_saved_revision_required_before_sample_claim(setup):
    request, store, transport = setup
    request.json.return_value['revision'] = 'stale'
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.test_send(request))
    store.claim_test.assert_not_awaited()
    assert transport.await_count == 1


def test_duplicate_request_never_posts(setup):
    request, store, transport = setup
    store.claim_test.return_value = False
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.test_send(request))
    assert transport.await_count == 1
    store.finish_test.assert_not_awaited()


def test_test_send_uploads_footer_blocks_mentions_and_records_receipts(setup):
    request, store, transport = setup
    result = decode(asyncio.run(api.test_send(request)))
    assert result['url'].endswith('/456')
    assert transport.await_count == 2
    payload = outgoing(transport.await_args)
    assert payload['allowed_mentions'] == dict(parse=[], users=[], roles=[], replied_user=False)
    assert 'footer' not in payload and payload['flags'] == 32768
    assert payload['attachments'] == [{'id': 0, 'filename': 'Gold_Footer.png'}]
    assert store.claim_test.await_args.kwargs['clan_tag'] == TAG
    assert store.finish_test.await_args.kwargs == dict(state='sent', message_ids=['456'])


def test_multi_part_uses_matching_cwl_destination_and_empty_means_no_send(setup):
    request, store, transport = setup
    request.json.return_value['event'] = 'cwl'
    asyncio.run(api.test_send(request))
    assert transport.await_args.args[2] == f'/channels/{CWL}/messages'
    transport.reset_mock()
    request.json.return_value['settings']['cwl_channel_id'] = ''
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.test_send(request))
    transport.assert_not_awaited()


def test_partial_timeout_records_confirmed_ids_and_no_retry(setup):
    request, store, transport = setup
    request.json.return_value['event'] = 'part2'
    transport.side_effect = [dict(guild_id=str(api.GUILD_ID), type=0), {'id': 'first'}, TimeoutError()]
    with pytest.raises(TimeoutError):
        asyncio.run(api.test_send(request))
    assert transport.await_count == 3
    assert store.finish_test.await_args.kwargs['state'] == 'unconfirmed'
    assert store.finish_test.await_args.kwargs['message_ids'] == ['first']


def test_cancelled_transport_stays_unconfirmed_without_retry(setup):
    request, store, transport = setup
    transport.side_effect = [dict(guild_id=str(api.GUILD_ID), type=0), asyncio.CancelledError()]
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(api.test_send(request))
    assert transport.await_count == 2
    assert store.finish_test.await_args.kwargs['state'] == 'unconfirmed'


def test_missing_footer_fails_before_claim_or_post(setup, monkeypatch):
    request, store, transport = setup
    monkeypatch.setattr(api.Path, 'read_bytes', lambda self: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(FileNotFoundError):
        asyncio.run(api.test_send(request))
    store.claim_test.assert_not_awaited()
    assert transport.await_count == 1


def test_save_validates_both_destinations_and_cas(setup, monkeypatch):
    request, store, transport = setup
    request.json.return_value['settings']['enabled'] = True
    request.json.return_value = {key: value for key, value in request.json.return_value.items() if key in ('settings', 'revision')}
    monkeypatch.setattr(api, 'read', AsyncMock(return_value=web.json_response({'ok': True})))
    asyncio.run(api.save(request))
    assert [call.args[-1] for call in transport.await_args_list] == [f'/channels/{CHANNEL}', f'/channels/{CWL}']
    assert store.save_settings.await_args.args[2] == request.json.return_value['settings']
    store.save_settings.side_effect = api.SettingsConflict
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.save(request))


def test_stale_save_never_writes(setup):
    request, store, _ = setup
    request.json.return_value = dict(settings=request.json.return_value['settings'], revision='stale')
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.save(request))
    store.save_settings.assert_not_awaited()


def test_copy_only_enabled_preserves_destination_and_forces_unconfigured_off(setup):
    request, store, transport = setup
    source = {**store.get_settings.return_value, 'enabled': True}
    target = dict(enabled=False, channel_id='', cwl_channel_id=CWL, version=2)
    store.get_settings.side_effect = [source, target]
    request.json.return_value = dict(revision=api.revision(source), fields=['enabled'],
        targets=[dict(tag=OTHER, revision=api.revision(target))])
    result = decode(asyncio.run(api.copy_settings(request)))
    assert result['results'][0]['ok'] is True
    assert store.save_settings.await_args.args[2] == dict(enabled=False, channel_id='', cwl_channel_id=CWL)
    assert 'Needs a channel' in result['results'][0]['message']
    transport.assert_not_awaited()


@pytest.mark.parametrize('fields', [[], ['channel_id'], ['cwl_channel_id'], ['enabled', 'channel_id']])
def test_copy_never_accepts_destination_fields(fields):
    with pytest.raises(web.HTTPBadRequest):
        api.copy_body(dict(revision='r', fields=fields, targets=[dict(tag=OTHER, revision='r')]), TAG)


def test_copy_rejects_duplicate_foreign_source_and_stale_targets(setup):
    request, store, _ = setup
    with pytest.raises(web.HTTPBadRequest):
        api.copy_body(dict(revision='r', fields=['enabled'], targets=[dict(tag=OTHER, revision='r')] * 2), TAG)
    with pytest.raises(web.HTTPBadRequest):
        api.copy_body(dict(revision='r', fields=['enabled'], targets=[dict(tag=TAG, revision='r')]), TAG)
    request.json.return_value = dict(revision=api.revision(store.get_settings.return_value), fields=['enabled'],
        targets=[dict(tag=OTHER, revision='stale')])
    response = decode(asyncio.run(api.copy_settings(request)))
    assert response['results'][0]['ok'] is False
    store.save_settings.assert_not_awaited()


def test_failed_receipt_stops_later_parts_and_keeps_claim_terminal(setup):
    request, store, transport = setup
    request.json.return_value['event'] = 'part2'
    store.finish_test.side_effect = [False, True]
    with pytest.raises(RuntimeError):
        asyncio.run(api.test_send(request))
    assert transport.await_count == 2
    assert store.finish_test.await_args.kwargs['state'] == 'unconfirmed'
    assert store.finish_test.await_args.kwargs['message_ids'] == ['456']


@pytest.mark.parametrize('request_id', ['', None, True, 'not-a-uuid', '9' * 5000])
def test_invalid_request_identity_never_validates_channel_or_claims(setup, request_id):
    request, store, transport = setup
    request.json.return_value['request_id'] = request_id
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.test_send(request))
    transport.assert_not_awaited()
    store.claim_test.assert_not_awaited()


def test_test_prepares_sample_before_claim_and_transport(setup, monkeypatch):
    request, store, transport = setup
    def unavailable(*args):
        raise ValueError('Fixture failed')
    monkeypatch.setattr(api, 'sample_messages', unavailable)
    with pytest.raises(ValueError):
        asyncio.run(api.test_send(request))
    store.claim_test.assert_not_awaited()
    assert transport.await_count == 1


def test_routes_include_only_new_feed_paths():
    assert {route.path for route in api.routes} == {
        api.API + '/war-feed/overview', api.BASE, api.BASE + '/copy',
        api.BASE + '/preview', api.BASE + '/test'}
    assert {route.method for route in api.routes if route.path == api.BASE} == {'GET', 'PUT'}


@pytest.mark.parametrize('handler', [api.save, api.preview, api.test_send, api.copy_settings])
@pytest.mark.parametrize('failure', [ValueError('malformed JSON'), json.JSONDecodeError('bad', '{', 1)])
def test_malformed_json_through_every_write_or_preview_handler_is_400(setup, handler, failure):
    request, store, transport = setup
    request.json.side_effect = failure
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(handler(request))
    store.clan.assert_not_awaited()
    store.claim_test.assert_not_awaited()
    store.save_settings.assert_not_awaited()
    transport.assert_not_awaited()


@pytest.mark.parametrize('destination', ['', CHANNEL])
@pytest.mark.parametrize('was_enabled', [False, True])
def test_direct_off_can_preserve_missing_deleted_or_foreign_saved_destinations(setup, monkeypatch, destination, was_enabled):
    request, store, transport = setup
    before = dict(enabled=was_enabled, channel_id=destination, cwl_channel_id=CWL, version=2)
    store.get_settings.return_value = before
    request.json.return_value = dict(settings={**api.settings(before), 'enabled': False}, revision=api.revision(before))
    transport.side_effect = web.HTTPNotFound(text='Deleted or foreign saved channel')
    monkeypatch.setattr(api, 'read', AsyncMock(return_value=web.json_response({'ok': True})))
    asyncio.run(api.save(request))
    transport.assert_not_awaited()
    assert store.save_settings.await_args.args[1] is before
    assert store.save_settings.await_args.args[2] == dict(enabled=False, channel_id=destination, cwl_channel_id=CWL)


@pytest.mark.parametrize('destination', ['', CHANNEL])
def test_copy_off_preserves_unavailable_destinations_without_discord_read(setup, destination):
    request, store, transport = setup
    source = {**store.get_settings.return_value, 'enabled': False}
    target = dict(enabled=True, channel_id=destination, cwl_channel_id=CWL, version=2)
    store.get_settings.side_effect = [source, target]
    request.json.return_value = dict(revision=api.revision(source), fields=['enabled'],
        targets=[dict(tag=OTHER, revision=api.revision(target))])
    transport.side_effect = web.HTTPNotFound(text='Deleted or foreign saved channel')
    result = decode(asyncio.run(api.copy_settings(request)))
    assert result['results'][0]['ok'] is True
    transport.assert_not_awaited()
    assert store.save_settings.await_args.args[2] == dict(enabled=False, channel_id=destination, cwl_channel_id=CWL)


@pytest.mark.parametrize('field', ['channel_id', 'cwl_channel_id'])
def test_off_save_still_validates_changed_destinations(setup, field):
    request, store, transport = setup
    values = {**request.json.return_value['settings'], field: '999999999999999999'}
    request.json.return_value = dict(settings=values, revision=api.revision(store.get_settings.return_value))
    transport.return_value = dict(guild_id='foreign', type=0)
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.save(request))
    store.save_settings.assert_not_awaited()
    assert transport.await_count == 1


def test_enabling_copy_validates_saved_channels_and_foreign_fails(setup):
    request, store, transport = setup
    source = {**store.get_settings.return_value, 'enabled': True}
    target = dict(enabled=False, channel_id=CHANNEL, cwl_channel_id=CWL, version=2)
    store.get_settings.side_effect = [source, target]
    request.json.return_value = dict(revision=api.revision(source), fields=['enabled'],
        targets=[dict(tag=OTHER, revision=api.revision(target))])
    transport.return_value = dict(guild_id='foreign', type=0)
    result = decode(asyncio.run(api.copy_settings(request)))
    assert result['results'][0]['ok'] is False
    store.save_settings.assert_not_awaited()
    assert transport.await_count == 1


def test_off_save_still_rejects_stale_revision_before_discord_reads(setup):
    request, store, transport = setup
    request.json.return_value = dict(settings={**request.json.return_value['settings'], 'enabled': False}, revision='stale')
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.save(request))
    store.save_settings.assert_not_awaited()
    transport.assert_not_awaited()


@pytest.mark.parametrize('status', [307, 308])
@pytest.mark.parametrize(('event', 'body_kind'), [('battle', 'data'), ('part2', 'json')])
def test_actual_adapter_redirect_is_unconfirmed_and_never_replays(setup, monkeypatch, status, event, body_kind):
    """Exercise the real shared adapter with a fully isolated aiohttp boundary."""
    from cwl_web import server_management
    request, store, _ = setup
    request.app = {}
    request.json.return_value['event'] = event
    monkeypatch.setattr(api, 'channel', AsyncMock())
    monkeypatch.setattr(api, 'discord', server_management.discord)
    monkeypatch.setenv('DISCORD_TOKEN', 'isolated-fixture-not-a-real-token')
    calls = []
    response = NS(status=status, json=AsyncMock())
    class Response:
        async def __aenter__(self):
            return response
        async def __aexit__(self, *args):
            return False
    class Session:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return Response()
    monkeypatch.setattr(server_management.aiohttp, 'ClientSession', lambda **kwargs: Session())
    with pytest.raises(web.HTTPServiceUnavailable):
        asyncio.run(api.test_send(request))
    assert len(calls) == 1
    method, url, kwargs = calls[0]
    assert method == 'POST' and url.endswith(f'/channels/{CHANNEL}/messages')
    assert kwargs['allow_redirects'] is False
    assert body_kind in kwargs
    assert ('json' if body_kind == 'data' else 'data') not in kwargs
    response.json.assert_not_awaited()
    store.claim_test.assert_awaited_once()
    assert store.finish_test.await_count == 1
    assert store.finish_test.await_args.kwargs['state'] == 'unconfirmed'
    assert store.finish_test.await_args.kwargs['message_ids'] == []


def test_awaiting_manual_test_is_rejected_before_claim_or_send(setup):
    from utils.clan_directory import AWAITING
    request, store, transport = setup
    store.clan.return_value['type'] = AWAITING
    with pytest.raises(web.HTTPConflict) as rejected:
        asyncio.run(api.test_send(request))
    assert 'paused' in rejected.value.text
    store.claim_test.assert_not_awaited()
    store.finish_test.assert_not_awaited()
    assert transport.await_count == 1  # Destination authorization GET only.


def test_type_switch_during_settings_read_stops_before_test_claim(setup):
    from utils.clan_directory import AWAITING
    request, store, transport = setup
    config = store.get_settings.return_value
    initial = dict(store.clan.return_value)
    store.clan.side_effect = lambda *_args: dict(initial)
    async def read_settings(*_args):
        initial['type'] = AWAITING
        return config
    store.get_settings.side_effect = read_settings
    with pytest.raises(web.HTTPConflict) as rejected:
        asyncio.run(api.test_send(request))
    assert 'paused' in rejected.value.text
    assert store.clan.await_count == 2
    store.claim_test.assert_not_awaited()
    store.finish_test.assert_not_awaited()
    assert transport.await_count == 1
