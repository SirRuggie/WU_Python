"""Synthetic strike notice HTTP authorization, revision and destination contracts."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aiohttp import web
from cwl_web import strike_notices as api

CHANNEL = '123456789012345679'
OTHER_CHANNEL = '123456789012345680'
TAG = '#P0LY'
OTHER = '#P0LQ'


@pytest.fixture
def setup(monkeypatch):
    config = dict(enabled=False, channel_id=CHANNEL, version=1)
    row = dict(tag=TAG, name='@everyone **Warriors**', type='Main')
    store = NS(clan=AsyncMock(return_value=row), clan_exists=AsyncMock(return_value=True),
        get_settings=AsyncMock(return_value=config), recent_deliveries=AsyncMock(return_value=[]),
        latest_delivery=AsyncMock(return_value=None), get_status=AsyncMock(return_value=None),
        family_overview=AsyncMock(return_value=[(row, config, None, None)]), save_settings=AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    monkeypatch.setattr(api, 'StrikeNoticeStore', lambda db: store)
    monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '123456789012345678'}))
    transport = AsyncMock(return_value=dict(guild_id=str(api.GUILD_ID), type=0))
    monkeypatch.setattr(api, 'discord', transport)
    request = NS(app={'server_management_discord': transport}, match_info={'tag': TAG}, json=AsyncMock(return_value=dict(
        settings=api.settings(config), revision=api.revision(config))))
    return request, store, transport


def decode(response):
    return json.loads(response.text)


@pytest.mark.parametrize('handler', [api.read, api.overview, api.save, api.preview,
                                     api.test_send, api.copy_targets, api.copy_settings])
def test_permission_denial_precedes_body_storage_and_transport(setup, monkeypatch, handler):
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
def test_mutating_endpoints_require_write_permission(setup, handler):
    request, _, _ = setup
    try:
        asyncio.run(handler(request))
    except web.HTTPException:
        pass
    assert api.require_manage.await_args_list[0].kwargs == {'write': True}


@pytest.mark.parametrize('body', [None, [], {}, {'settings': {}}, {'settings': {'enabled': True, 'channel_id': ''}}])
def test_bad_settings_or_on_without_channel_rejected(body):
    with pytest.raises(web.HTTPBadRequest):
        api.candidate(body)


def test_preview_uses_only_sample_renderer_and_no_transport(setup):
    request, store, transport = setup
    request.json.return_value = dict(settings=api.settings(store.get_settings.return_value))
    result = decode(asyncio.run(api.preview(request)))
    assert result['messages'] == api.sample_messages({'tag': TAG, 'name': '@everyone **Warriors**'})
    assert '@everyone' not in json.dumps(result)
    assert all(part['allowed_mentions'] == dict(parse=[], users=[], roles=[], replied_user=False)
               for part in result['messages'])
    transport.assert_not_awaited()
    store.save_settings.assert_not_awaited()


def test_stale_revision_never_saves(setup):
    request, store, transport = setup
    request.json.return_value['revision'] = 'stale'
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.save(request))
    store.save_settings.assert_not_awaited()
    transport.assert_not_awaited()


@pytest.mark.parametrize(('guild', 'kind'), [('foreign', 0), (str(api.GUILD_ID), 2), (str(api.GUILD_ID), 4)])
def test_enable_rejects_other_guild_or_non_text_channel(setup, guild, kind):
    request, store, transport = setup
    request.json.return_value['settings']['enabled'] = True
    transport.return_value = dict(guild_id=guild, type=kind)
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.save(request))
    store.save_settings.assert_not_awaited()


def test_disable_preserves_unavailable_saved_channel_without_revalidation(setup):
    request, store, transport = setup
    store.get_settings.return_value['enabled'] = True
    request.json.return_value = dict(settings=dict(enabled=False, channel_id=CHANNEL),
                                    revision=api.revision(store.get_settings.return_value))
    asyncio.run(api.save(request))
    transport.assert_not_awaited()
    assert store.save_settings.await_args.args[2] == dict(enabled=False, channel_id=CHANNEL)


def test_store_cas_race_returns_conflict(setup):
    request, store, _ = setup
    store.save_settings.side_effect = api.SettingsConflict
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.save(request))


def test_test_send_uses_unsaved_channel_and_common_transport_without_saving(setup, monkeypatch):
    request, store, transport = setup
    from extensions import strike_notice_delivery
    sent = AsyncMock(return_value=dict(state='sent', channel_id=OTHER_CHANNEL,
        message_ids=['123456789012345681'], test=True, attempt_at=datetime.now(timezone.utc)))
    monkeypatch.setattr(strike_notice_delivery, 'send_http_test', sent)
    request_id = str(uuid4())
    request.json.return_value.update(settings=dict(enabled=False, channel_id=OTHER_CHANNEL), request_id=request_id)
    result = decode(asyncio.run(api.test_send(request)))
    assert sent.await_args.args[3:] == (OTHER_CHANNEL, request_id, '123456789012345678')
    assert result['url'].endswith('/' + OTHER_CHANNEL + '/123456789012345681')
    store.save_settings.assert_not_awaited()
    assert transport.await_count == 1


def test_test_requires_current_revision_before_transport_claim(setup, monkeypatch):
    request, _, _ = setup
    from extensions import strike_notice_delivery
    sent = AsyncMock()
    monkeypatch.setattr(strike_notice_delivery, 'send_http_test', sent)
    request.json.return_value.update(revision='stale', request_id=str(uuid4()))
    with pytest.raises(web.HTTPConflict):
        asyncio.run(api.test_send(request))
    sent.assert_not_awaited()


def test_read_separates_tests_and_uses_older_unconfirmed_receipt_for_health(setup):
    request, store, _ = setup
    store.recent_deliveries.side_effect = [
        [dict(state='sent', test=False, message_ids=[], attempt_at=datetime.now(timezone.utc))],
        [dict(state='failed', test=True, message_ids=[], attempt_at=datetime.now(timezone.utc))],
    ]
    store.latest_delivery.return_value = dict(state='uncertain')
    result = decode(asyncio.run(api.read(request)))
    assert result['history'][0]['test'] is False
    assert result['tests'][0]['test'] is True
    assert result['health']['label'] == 'Needs review'


def test_copy_preserves_target_destination_and_never_enables_unconfigured_clan(setup):
    request, store, transport = setup
    source = dict(enabled=True, channel_id=CHANNEL, version=1)
    target = dict(enabled=False, channel_id='', version=3)
    store.get_settings.side_effect = [source, target]
    request.json.return_value = dict(revision=api.revision(source), fields=['enabled'],
        targets=[dict(tag=OTHER, revision=api.revision(target))])
    result = decode(asyncio.run(api.copy_settings(request)))
    assert result['results'][0]['ok'] is True
    assert store.save_settings.await_args.args[2] == dict(enabled=False, channel_id='')
    transport.assert_not_awaited()


def test_overview_preserves_actual_last_posted_separately_from_issue(setup):
    request, store, _ = setup
    row, config, _, _ = store.family_overview.return_value[0]
    at = datetime.now(timezone.utc)
    store.family_overview.return_value = [(row, config, dict(checked_at=at, last_posted_at=at), dict(state='uncertain'))]
    result = decode(asyncio.run(api.overview(request)))['clans'][0]
    assert result['last_posted_at'] == at.isoformat()
    assert result['health']['label'] == 'Needs review'
    assert result['last_delivery']['status'] == 'uncertain'


def test_awaiting_manual_test_is_rejected_before_claim_or_send(setup, monkeypatch):
    from utils.clan_directory import AWAITING
    import extensions.strike_notice_delivery as delivery
    request, store, transport = setup
    request.json.return_value['request_id'] = str(uuid4())
    store.clan.return_value['type'] = AWAITING
    sender = AsyncMock()
    monkeypatch.setattr(delivery, 'send_http_test', sender)
    with pytest.raises(web.HTTPConflict) as rejected:
        asyncio.run(api.test_send(request))
    assert 'paused' in rejected.value.text
    sender.assert_not_awaited()
    assert transport.await_count == 1  # Destination authorization GET only.


def test_paused_before_claim_returns_conflict_when_delivery_declines(setup, monkeypatch):
    import extensions.strike_notice_delivery as delivery
    request, store, transport = setup
    request.json.return_value['request_id'] = str(uuid4())
    sender = AsyncMock(return_value=None)
    monkeypatch.setattr(delivery, 'send_http_test', sender)
    with pytest.raises(web.HTTPConflict) as rejected:
        asyncio.run(api.test_send(request))
    assert 'paused' in rejected.value.text
    sender.assert_awaited_once()
    assert transport.await_count == 1
