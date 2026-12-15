"""Read-only TH dashboard checks with local synthetic Mongo collections."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from aiohttp import web
import pytest

from cwl_web import th_upgrade_alerts as api
from utils.th_upgrade_alerts import ThUpgradeAlertStore

CHANNEL = '123456789012345678'
MESSAGE = '234567890123456789'
NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)


def run(value):
    return asyncio.run(value)


class Cursor:
    def __init__(self, rows):
        self.rows = deepcopy(rows)

    def sort(self, keys):
        for key, order in reversed(keys):
            self.rows.sort(key=lambda row: row.get(key, ''), reverse=order == -1)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    async def to_list(self, length):
        return self.rows if length is None else self.rows[:length]


class Rows:
    def __init__(self, rows):
        self.rows = deepcopy(rows)
        self.create_index = AsyncMock()
        self.insert_one = AsyncMock(side_effect=AssertionError('Unexpected write'))
        self.update_one = AsyncMock(side_effect=AssertionError('Unexpected write'))

    def find(self, query, projection=None):
        def matches(row):
            return all(row.get(key) in value['$in'] if isinstance(value, dict) and '$in' in value
                       else row.get(key) != value['$ne'] if isinstance(value, dict) and '$ne' in value
                       else row.get(key) == value for key, value in query.items())
        return Cursor([row for row in self.rows if matches(row)])

    async def find_one(self, query, sort=None):
        cursor = self.find(query)
        if sort:
            cursor.sort(sort)
        rows = await cursor.to_list(length=1)
        return rows[0] if rows else None


def claim(index=0):
    return dict(_id=f'#P0Y:{index + 15}', clan_tag='#P0Y', player_tag='#P0Y',
                town_hall=index + 15, state='sent', ping_kind='user',
                channel_id=int(CHANNEL), message_id=int(MESSAGE),
                claimed_at=NOW + timedelta(minutes=index), sent_at=NOW)


@pytest.fixture
def fixture(monkeypatch):
    db = NS(clans=Rows([
        dict(tag='#P0Y', name='Sent clan', type='FWA', chat_channel_id=CHANNEL),
        dict(tag='#Q2L', name='Unknown clan', type='FWA', chat_channel_id='invalid'),
        dict(tag='#P2L', name='No alert clan', type='FWA'),
        dict(tag='#Q0Y', name='CWL clan', type='CWL', chat_channel_id=CHANNEL),
        dict(tag='#L0Y', name='Archived', type='FWA', archived=True),
        dict(tag='#R0Y', name='Inactive', type='FWA', active=False)]),
        th_upgrade_alerts=Rows([claim(), dict(claim(1), clan_tag='#Q2L', state='claimed')]),
        player_activity=Rows([dict(tag='#P0Y', name='<b>Name</b> **text**')]))

    @asynccontextmanager
    async def mongo(request):
        yield db

    auth = AsyncMock(return_value={'user_id': '123'})
    monkeypatch.setattr(api, 'mongo', mongo)
    monkeypatch.setattr(api, 'require_manage', auth)
    return NS(app={}, match_info={'tag': '#P0Y'}), db, auth


@pytest.mark.parametrize('handler', [api.overview, api.recent])
@pytest.mark.parametrize('error', [web.HTTPUnauthorized, web.HTTPForbidden])
def test_denied_before_storage(fixture, monkeypatch, handler, error):
    request, _, auth = fixture
    auth.side_effect = error()
    opened = AsyncMock(side_effect=AssertionError('Storage before auth'))
    monkeypatch.setattr(api, 'ThUpgradeAlertStore', opened)
    with pytest.raises(error):
        run(handler(request))
    auth.assert_awaited_once_with(request, 'clans')
    opened.assert_not_called()


def test_overview_active_fwa_states_channels_and_read_only(fixture):
    request, db, auth = fixture
    rows = {row['tag']: row for row in json.loads(run(api.overview(request)).text)['clans']}
    assert set(rows) == {'#P0Y', '#Q2L', '#P2L'}
    assert rows['#P0Y']['last_alert']['player_name'] == '<b>Name</b> **text**'
    assert rows['#P0Y']['last_alert']['message_url'] == f'https://discord.com/channels/{api.GUILD_ID}/{CHANNEL}/{MESSAGE}'
    assert rows['#Q2L']['chat_channel_id'] == ''
    assert rows['#Q2L']['last_alert']['state'] == 'claimed'
    assert rows['#Q2L']['last_alert']['message_url'] is None
    assert rows['#P2L']['chat_channel_id'] == '' and rows['#P2L']['last_alert'] is None
    assert rows['#P0Y']['last_alert']['claimed_at'] == NOW.isoformat()
    auth.assert_awaited_once_with(request, 'clans')
    for collection in (db.clans, db.th_upgrade_alerts, db.player_activity):
        collection.create_index.assert_not_awaited()
        collection.insert_one.assert_not_awaited()
        collection.update_one.assert_not_awaited()


@pytest.mark.parametrize('state', ['sent', 'failed', 'claimed'])
@pytest.mark.parametrize('channel,message', [(CHANNEL, MESSAGE), ('bad', MESSAGE), (CHANNEL, None), (True, MESSAGE), ('0' * 18, MESSAGE)])
def test_sent_links_need_valid_ids(state, channel, message):
    result = api.alert_public(dict(claim(), state=state, channel_id=channel, message_id=message))
    assert bool(result['message_url']) == (state == 'sent' and channel == CHANNEL and message == MESSAGE)
    assert not {'channel_id', 'message_id', '_id'} & result.keys()


def test_recent_ten_newest_and_name_fallback(fixture):
    request, db, _ = fixture
    db.th_upgrade_alerts.rows = [dict(claim(i), player_tag='#Q2L') for i in range(12)]
    result = json.loads(run(api.recent(request)).text)['alerts']
    assert len(result) == 10
    assert [row['town_hall'] for row in result] == list(range(26, 16, -1))
    assert all(row['player_name'] == '#Q2L' for row in result)
    assert result[0]['claimed_at'] == (NOW + timedelta(minutes=11)).isoformat()


@pytest.mark.parametrize('tag', ['#Q0Y', '#L0Y', '#R0Y', '#V0Y'])
def test_recent_missing_non_fwa_and_inactive_404(fixture, tag):
    request, _, _ = fixture
    request.match_info['tag'] = tag
    with pytest.raises(web.HTTPNotFound):
        run(api.recent(request))


def test_recent_invalid_tag_400(fixture):
    request, _, _ = fixture
    request.match_info['tag'] = 'injected/$ne'
    with pytest.raises(web.HTTPBadRequest):
        run(api.recent(request))


def test_explicit_index_and_startup_only(fixture):
    _, db, _ = fixture
    store = ThUpgradeAlertStore(db)
    db.th_upgrade_alerts.create_index.assert_not_awaited()
    run(store.ensure_indexes())
    db.th_upgrade_alerts.create_index.assert_awaited_once_with(
        [('clan_tag', 1), ('claimed_at', -1)], name='clan_upgrade_history')
    db.th_upgrade_alerts.create_index.reset_mock()

    async def start():
        lifecycle = api.lifecycle({'dashboard_mongo': db})
        await anext(lifecycle)
        await lifecycle.aclose()
        empty = api.lifecycle({})
        await anext(empty)
        await empty.aclose()
    run(start())
    db.th_upgrade_alerts.create_index.assert_awaited_once()


def test_read_routes_and_explicit_settings_save_registration():
    assert [(route.method, route.path) for route in api.routes] == [
        ('GET', '/api/cwl/manage/th-upgrade-alerts/overview'),
        ('PUT', '/api/cwl/manage/th-upgrade-alerts/{tag}'),
        ('GET', '/api/cwl/manage/th-upgrade-alerts/{tag}/recent')]
    from pathlib import Path
    app = (Path(__file__).resolve().parents[1] / 'cwl_web/app.py').read_text()
    assert 'app.cleanup_ctx.append(th_upgrade_alerts.lifecycle)' in app
    import ast
    tree = ast.parse(app)
    assert any(
        isinstance(node, ast.For)
        and isinstance(node.target, ast.Name) and node.target.id == 'module'
        and isinstance(node.iter, (ast.Tuple, ast.List))
        and any(isinstance(item, ast.Name) and item.id == 'th_upgrade_alerts'
                for item in node.iter.elts)
        and any(ast.unparse(statement) == 'routes.extend(module.routes)'
                for statement in node.body)
        for node in ast.walk(tree)
    )
    assert any(isinstance(node, ast.Call) and ast.unparse(node) == 'app.add_routes(routes)'
               for node in ast.walk(tree))


def test_clan_removed_during_recent_read_returns404(fixture, monkeypatch):
    request, db, _ = fixture
    original = ThUpgradeAlertStore.recent_alerts

    async def removed(store, clan_tag):
        rows = await original(store, clan_tag)
        db.clans.rows = []
        return rows

    monkeypatch.setattr(ThUpgradeAlertStore, 'recent_alerts', removed)
    with pytest.raises(web.HTTPNotFound):
        run(api.recent(request))


def test_recent_equal_timestamps_use_stable_receipt_order(fixture):
    request, db, _ = fixture
    db.th_upgrade_alerts.rows = [dict(claim(), _id=key, town_hall=level)
                                for key, level in (('a', 15), ('c', 17), ('b', 16))]
    result = json.loads(run(api.recent(request)).text)['alerts']
    assert [row['town_hall'] for row in result] == [17, 16, 15]


def test_failed_overview_and_missing_message_receipt(fixture):
    request, db, _ = fixture
    db.th_upgrade_alerts.rows = [dict(claim(), state='failed', failed_at=NOW)]
    row = json.loads(run(api.overview(request)).text)['clans']
    last = next(item['last_alert'] for item in row if item['tag'] == '#P0Y')
    assert last['state'] == 'failed' and last['failed_at'] == NOW.isoformat()
    assert last['message_url'] is None
    db.th_upgrade_alerts.rows = [dict(claim(), message_id=None)]
    row = json.loads(run(api.overview(request)).text)['clans']
    last = next(item['last_alert'] for item in row if item['tag'] == '#P0Y')
    assert last['state'] == 'sent' and last['message_url'] is None


@pytest.mark.parametrize('handler', [api.overview, api.recent])
@pytest.mark.parametrize('status', [401, 403])
def test_shared_permission_gate_returns_session_and_scope_errors(fixture, monkeypatch, handler, status):
    request, db, _ = fixture
    from cwl_web import server_management
    monkeypatch.setattr(api, 'require_manage', server_management.require_manage)
    identity = AsyncMock(side_effect=web.HTTPUnauthorized() if status == 401 else None,
                         return_value={'user_id': '123'})
    monkeypatch.setattr(server_management, 'identity', identity)
    monkeypatch.setattr(server_management, 'allowed', AsyncMock(return_value=False))

    @asynccontextmanager
    async def mongo(_request):
        yield db

    monkeypatch.setattr(server_management, 'mongo', mongo)
    with pytest.raises(web.HTTPException) as error:
        run(handler(request))
    assert error.value.status == status
    db.th_upgrade_alerts.create_index.assert_not_awaited()


def test_awaiting_exact_logs_keep_summary_and_receipts_but_default_overview_hides(fixture):
    from utils.clan_directory import AWAITING
    request, db, _ = fixture
    db.clans.rows[0]['type'] = AWAITING
    default = json.loads(run(api.overview(request)).text)['clans']
    assert '#P0Y' not in {row['tag'] for row in default}
    request.query = {'clan_tag': '#P0Y'}
    selected = json.loads(run(api.overview(request)).text)['clans']
    assert len(selected) == 1 and selected[0]['type'] == AWAITING
    assert selected[0]['last_alert']['state'] == 'sent'
    assert json.loads(run(api.recent(request)).text)['alerts']
    db.clans.insert_one.assert_not_awaited()
    db.clans.update_one.assert_not_awaited()


@pytest.mark.parametrize('value', ['', 'bad tag', '#bad!'])
def test_exact_overview_tag_validation(fixture, value):
    request, _, _ = fixture
    request.query = {'clan_tag': value}
    with pytest.raises(web.HTTPBadRequest):
        run(api.overview(request))


def test_exact_logs_never_include_an_unrelated_awaiting_clan(fixture):
    from utils.clan_directory import AWAITING
    request, db, _ = fixture
    db.clans.rows[0]['type'] = AWAITING
    request.query = {'clan_tag': '#Q2L'}
    selected = json.loads(run(api.overview(request)).text)['clans']
    assert [row['tag'] for row in selected] == ['#Q2L']
    request.query = {'clan_tag': '#V0Y'}
    assert json.loads(run(api.overview(request)).text)['clans'] == []
