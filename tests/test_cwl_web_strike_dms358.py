"""Fixture-only HTTP guards, wire contracts, and post-commit DM isolation."""
import asyncio
from contextlib import asynccontextmanager
import json
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
import pytest

from cwl_web import strikes


@asynccontextmanager
async def mongo(_request):
    yield object()


@pytest.fixture
def store_module(monkeypatch):
    module = ModuleType('utils.strike_dm_store')
    module.SettingsConflict = type('SettingsConflict', (Exception,), {})
    module.StrikeDMStore = Mock()
    monkeypatch.setitem(__import__('sys').modules, 'utils.strike_dm_store', module)
    return module


@pytest.mark.parametrize('handler,method', [
    (strikes.dm_settings, 'GET'), (strikes.save_dm_settings, 'PUT'),
    (strikes.test_dm, 'POST'),
])
def test_dm_authorization_precedes_any_read_parse_or_send(handler, method):
    async def run():
        deny = AsyncMock(side_effect=web.HTTPForbidden())
        with patch.object(strikes.shared, 'require_manage', deny), \
             patch.object(strikes.shared, 'mongo') as db, \
             patch.object(strikes, 'body', AsyncMock()) as body:
            with pytest.raises(web.HTTPForbidden):
                await handler(SimpleNamespace(method=method))
            db.assert_not_called()
            body.assert_not_called()
            assert deny.call_args.args[1] == 'strikes'
            assert deny.call_args.kwargs['write'] is (method != 'GET')
    asyncio.run(run())


def test_dm_settings_exposes_only_enabled_revision_and_uses_actor_cas(store_module):
    async def run():
        store = store_module.StrikeDMStore.return_value
        store.get_settings = AsyncMock(return_value={'enabled': False, 'revision': 4, 'actor_id': 'secret'})
        store.update_settings = AsyncMock(return_value={'enabled': True, 'revision': 5})
        req = SimpleNamespace(method='GET', app={})
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', mongo), \
             patch.object(strikes, 'body', AsyncMock(return_value={'enabled': True, 'revision': 4})), \
             patch('cwl_web.app._session', return_value={'user_id': '123'}):
            assert json.loads((await strikes.dm_settings(req)).text) == {'enabled': False, 'revision': 4}
            req.method = 'PUT'
            assert json.loads((await strikes.save_dm_settings(req)).text) == {'enabled': True, 'revision': 5}
            store.update_settings.assert_awaited_once_with(strikes.GUILD_ID, True, 4, 123)
            store.update_settings.side_effect = store_module.SettingsConflict()
            with pytest.raises(web.HTTPConflict):
                await strikes.save_dm_settings(req)
    asyncio.run(run())


@pytest.mark.parametrize('data', [
    {}, {'enabled': 1, 'revision': 0}, {'enabled': 'false', 'revision': 0},
    {'enabled': True}, {'enabled': True, 'revision': True},
])
def test_dm_settings_rejects_malformed_values_before_storage(store_module, data):
    async def run():
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes, 'body', AsyncMock(return_value=data)):
            with pytest.raises(web.HTTPBadRequest):
                await strikes.save_dm_settings(SimpleNamespace(method='PUT', app={}))
        store_module.StrikeDMStore.assert_not_called()
    asyncio.run(run())


@pytest.mark.parametrize('receipt,result', [
    ({'state': 'sent'}, 'sent'),
    ({'state': 'not_delivered', 'reason': 'dms_closed'}, 'dms_closed'),
    ({'state': 'not_delivered', 'reason': 'left_server'}, 'failed'),
    ({'state': 'uncertain'}, 'uncertain'),
    ({'state': 'claimed'}, 'uncertain'),
    ({'state': 'not_delivered', 'reason': 'failed'}, 'failed'),
    (None, 'uncertain'),
])
def test_test_dm_targets_session_actor_only_and_returns_bounded_result(receipt, result):
    async def run():
        sender = SimpleNamespace(test=AsyncMock(return_value=receipt))
        req = SimpleNamespace(method='POST', app={'strike_dm_service': sender})
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', mongo), \
             patch('cwl_web.app._json', AsyncMock(return_value={})), \
             patch('cwl_web.app._session', return_value={'user_id': '123'}):
            assert json.loads((await strikes.test_dm(req)).text) == {'result': result}
            sender.test.assert_awaited_once_with(strikes.GUILD_ID, 123)
    asyncio.run(run())


def test_test_dm_rejects_destination_override_before_send():
    async def run():
        sender = SimpleNamespace(test=AsyncMock())
        req = SimpleNamespace(method='POST', app={'strike_dm_service': sender})
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch('cwl_web.app._json', AsyncMock(return_value={'member_id': '456'})):
            with pytest.raises(web.HTTPBadRequest):
                await strikes.test_dm(req)
            sender.test.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('enqueue_failure', [None, RuntimeError('failed'), 'hang', asyncio.CancelledError()])
def test_manual_enqueue_preserves_committed_response_and_deduplicates_request(enqueue_failure):
    async def run():
        row = {'_id': 'saved'}
        ledger = SimpleNamespace(add_manual=AsyncMock(return_value=row))
        async def hanging_enqueue(_row):
            await asyncio.Event().wait()
        effect = hanging_enqueue if enqueue_failure == 'hang' else enqueue_failure
        sender = SimpleNamespace(enqueue_manual=AsyncMock(side_effect=effect), manual=AsyncMock())
        req = SimpleNamespace(method='POST', app={
            'strike_dm_service': sender,
            'providers': SimpleNamespace(player=AsyncMock(return_value={'name': 'Player'})),
        })
        data = {'player_tag': '#PC9YGL0JL', 'reason': 'Reason', 'request_id': 'a' * 16}
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', mongo), \
             patch.object(strikes, 'body', AsyncMock(return_value=data)), \
             patch.object(strikes, 'service', AsyncMock(return_value=ledger)), \
             patch.object(strikes.recruit_links, 'resolve_players', AsyncMock(return_value=SimpleNamespace(
                 unavailable=False, conflicts={}, owners={'#PC9YGL0JL': 456}))), \
             patch('cwl_web.app._session', return_value={'user_id': '123'}), \
             patch.object(strikes, 'DM_ENQUEUE_TIMEOUT_SECONDS', 0.001):
            if isinstance(enqueue_failure, asyncio.CancelledError):
                with pytest.raises(asyncio.CancelledError):
                    await strikes.manual(req)
                ledger.add_manual.assert_awaited_once()
                sender.manual.assert_not_awaited()
                return
            response = await strikes.manual(req)
            assert response.status == 201
            assert json.loads(response.text) == {'id': 'saved'}
            # A retried HTTP request uses the same idempotency key. Ledger and
            # queue own durable deduplication; HTTP never attempts a send.
            repeated = await strikes.manual(req)
            assert repeated.status == 201
            assert json.loads(repeated.text) == {'id': 'saved'}
            assert ledger.add_manual.await_count == 2
            assert all(call.kwargs['request_id'] == 'a' * 16
                       for call in ledger.add_manual.await_args_list)
            assert all(call.args[3] == 123 for call in ledger.add_manual.await_args_list)
            assert sender.enqueue_manual.await_count == 2
            assert all(call.args == (row,) for call in sender.enqueue_manual.await_args_list)
            sender.manual.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('receipt,expected', [
    (None, None), ({'state': 'sent', 'member_id': 'secret'}, 'sent'),
    ({'state': 'not_delivered', 'reason': 'dms_closed'}, 'dms_closed'),
    ({'state': 'not_delivered', 'reason': 'left_server'}, 'left_server'),
    ({'state': 'uncertain'}, 'uncertain'), ({'state': 'claimed'}, 'uncertain'),
    ({'state': 'skipped_unlinked'}, None), ({'state': 'not_delivered', 'reason': 'secret'}, None),
])
def test_detail_status_never_exposes_receipt_data(receipt, expected):
    assert strikes.dm_status(receipt) == expected


@pytest.mark.parametrize('receipt_failure', [None, RuntimeError('private-upstream-detail'), asyncio.CancelledError()])
def test_authorized_history_attaches_status_without_receipt_ids(store_module, receipt_failure):
    async def run():
        row = {'_id': 'strike-one', 'player_tag': '#PC9YGL0JL', 'kind': 'strike',
               'status': 'active', 'source': 'manual', 'occurred_at': '2026-12-16T12:00:00Z'}
        ledger = SimpleNamespace(history=AsyncMock(return_value={'items': [row], 'total': 1}))
        db = SimpleNamespace(strike_profiles=SimpleNamespace(find=Mock(return_value=SimpleNamespace(
            to_list=AsyncMock(return_value=[])))))
        @asynccontextmanager
        async def database(_request):
            yield db
        store = store_module.StrikeDMStore.return_value
        store.status_for_strikes = AsyncMock(return_value={
            'strike-one': {'state': 'not_delivered', 'reason': 'left_server',
                           'member_id': '123456789012345678', '_id': 'private-receipt'},
        })
        store.status_for_strikes.side_effect = receipt_failure
        req = SimpleNamespace(method='GET', query={}, app={
            'providers': SimpleNamespace(player=AsyncMock(side_effect=strikes.ProviderUnavailable('offline'))),
        })
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', database), \
             patch.object(strikes, 'service', AsyncMock(return_value=ledger)), \
             patch.object(strikes, 'clan_rows', AsyncMock(return_value=[])), \
             patch.object(strikes, '_enrich_war_names', AsyncMock()):
            if isinstance(receipt_failure, asyncio.CancelledError):
                with pytest.raises(asyncio.CancelledError):
                    await strikes.overview(req)
                return
            response = await strikes.overview(req)
        payload = json.loads(response.text)
        assert response.status == 200
        assert payload['entries'][0]['id'] == 'strike-one'
        if receipt_failure:
            assert 'dm_status' not in payload['entries'][0]
        else:
            assert payload['entries'][0]['dm_status'] == 'left_server'
        assert 'private-receipt' not in response.text
        assert '123456789012345678' not in response.text
        store.status_for_strikes.assert_awaited_once_with(strikes.GUILD_ID, [row])
    asyncio.run(run())


def test_unknown_test_send_returns_uncertain_without_retry():
    async def run():
        sender = SimpleNamespace(test=AsyncMock(side_effect=TimeoutError()))
        req = SimpleNamespace(method='POST', app={'strike_dm_service': sender})
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', mongo), \
             patch('cwl_web.app._json', AsyncMock(return_value={})), \
             patch('cwl_web.app._session', return_value={'user_id': '123'}):
            assert json.loads((await strikes.test_dm(req)).text) == {'result': 'uncertain'}
        sender.test.assert_awaited_once()
    asyncio.run(run())
