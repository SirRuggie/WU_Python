"""Synthetic read-only FWA plan and Moderation destination summaries."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import re
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from aiohttp import web
import pytest

from cwl_web import fwa_war_plans as plans
from cwl_web import member_events as events
from cwl_web import server_management
from utils.fwa_war_plan_auto import WarPlanAutomationStore
from utils.member_events import MemberEventStore

NOW = datetime(2026, 12, 8, 16, tzinfo=timezone.utc)
CHANNEL = '123456789012345678'
THREAD = '223456789012345678'
PARENT = '323456789012345678'
GUILD = plans.GUILD_ID


class Cursor:
    def __init__(self, rows):
        self.rows = deepcopy(rows)

    def sort(self, field, direction=1):
        self.rows.sort(key=lambda row: str(row.get(field) or "").casefold(), reverse=direction < 0)
        return self

    async def to_list(self, length):
        return self.rows if length is None else self.rows[:length]


class Rows:
    def __init__(self, rows=()):
        self.rows = deepcopy(list(rows))
        self.queries = []
        self.insert_one = AsyncMock(side_effect=AssertionError('Read endpoint wrote'))
        self.update_one = AsyncMock(side_effect=AssertionError('Read endpoint wrote'))
        self.create_index = AsyncMock(side_effect=AssertionError('Read endpoint created index'))

    def find(self, query, projection=None, **options):
        self.queries.append((query, projection, options))

        def matches(row, query):
            for key, expected in query.items():
                if key == '$and':
                    if not all(matches(row, clause) for clause in expected):
                        return False
                elif key == '$or':
                    if not any(matches(row, clause) for clause in expected):
                        return False
                elif isinstance(expected, dict):
                    value = row.get(key)
                    if '$ne' in expected and value == expected['$ne']:
                        return False
                    if '$regex' in expected and not re.search(expected['$regex'], str(value)):
                        return False
                    if '$gte' in expected and (not isinstance(value, datetime) or value < expected['$gte']):
                        return False
                    if '$lte' in expected and (not isinstance(value, datetime) or value > expected['$lte']):
                        return False
                elif row.get(key) != expected:
                    return False
            return True

        return Cursor([row for row in self.rows if matches(row, query)])

    async def find_one(self, query):
        rows = await self.find(query).to_list(length=1)
        return rows[0] if rows else None


def claim(tag='#P0Y', state='sent', at=NOW, guild=GUILD, **extra):
    return dict(_id=f'{guild}:{tag}:enemy:{at.isoformat()}', state=state,
                outcome='win', updated_at=at, **extra)


def fixture_db():
    settings = Rows()
    bot_config = Rows()
    bot_config.database = NS(get_collection=lambda name, **options: settings)
    return NS(bot_config=bot_config, clan_log_settings=settings, clans=Rows([
        {'tag': '#P0Y', 'name': 'Clan one', 'type': 'FWA', 'announcement_id': int(CHANNEL)},
        {'tag': '#Q2L', 'name': 'Clan two', 'type': 'FWA'},
        {'tag': '#P2L', 'type': 'FWA', 'active': False},
        {'tag': '#Q0Y', 'type': 'CWL'},
        {'tag': '#R0Y', 'type': 'FWA', 'guild_id': GUILD + 1},
    ]), fwa_war_plan_auto=Rows([
        claim(at=NOW - timedelta(days=1)), claim(state='failed', at=NOW - timedelta(hours=1)),
        claim(state='claimed', at=NOW - timedelta(days=31)),
        claim(guild=GUILD + 1),
    ]), fwa_war_plan_alerts=Rows(), fwa_points=Rows([{'_id': 'config', 'auto_post_enabled': True}]))


def run(value):
    return asyncio.run(value)


def test_plan_overview_uses_saved_channel_latest_window_guild_and_read_only():
    db = fixture_db()
    before = deepcopy(vars(db))
    result = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW))
    assert result['unavailable'] == []
    assert [(row['tag'], row['state']) for row in result['clans']] == [('#P0Y', 'failed'), ('#Q2L', 'idle')]
    assert result['clans'][0]['channel_id'] == int(CHANNEL)
    assert all(query['_id']['$regex'].startswith('^' + str(GUILD) + ':')
               and options['max_time_ms'] == 5000
               for query, _, options in db.fwa_war_plan_auto.queries)
    assert db.clans.rows == before['clans'].rows
    assert db.fwa_war_plan_auto.rows == before['fwa_war_plan_auto'].rows
    for collection in vars(db).values():
        collection.insert_one.assert_not_awaited()
        collection.update_one.assert_not_awaited()
        collection.create_index.assert_not_awaited()


def test_plan_overview_keeps_other_clans_when_one_claim_is_bad():
    db = fixture_db()
    db.fwa_war_plan_auto.rows.append(claim(tag='#Q2L', state='bad'))
    result = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW))
    assert result['unavailable'] == ['#Q2L']
    assert result['clans'][0]['state'] == 'failed'
    assert result['clans'][1]['state'] is None


def test_plan_overview_sent_timestamp_and_malformed_clan_are_partial():
    db = fixture_db()
    db.clans.rows.append({'tag': None, 'type': 'FWA'})
    db.fwa_war_plan_auto.rows = [claim()]
    result = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW))
    assert result['unavailable'] == ['clan_identity']
    assert result['clans'][0]['sent_at'] == NOW
    assert result['clans'][0]['updated_at'] == NOW


def test_plan_overview_does_not_coerce_foreign_guild_identity():
    db = fixture_db()
    db.clans.rows.extend([
        {'tag': '#L0Y', 'type': 'FWA', 'guild_id': str(GUILD) + '.0'},
        {'tag': '#L2Y', 'type': 'FWA', 'guild_id': True},
    ])
    result = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW))
    assert {entry['tag'] for entry in result['clans']} == {'#P0Y', '#Q2L'}
    assert result['unavailable'] == []


@pytest.mark.parametrize('state', ['seeded', 'claimed', 'corrected'])
def test_plan_overview_uses_current_transition_after_seeded_receipt(state):
    db = fixture_db()
    seeded_at = NOW - timedelta(hours=2)
    old_update = NOW - timedelta(hours=1)
    claimed_at = NOW - timedelta(minutes=10)
    row = {'_id': f'{GUILD}:#P0Y:seeded-war', 'state': 'sent',
           'outcome': 'win', 'sent_at': seeded_at}
    expected_at = seeded_at
    if state != 'seeded':
        row.update(state='claimed', updated_at=old_update, claimed_at=claimed_at)
        expected_at = claimed_at
    if state == 'corrected':
        row.update(state='sent', updated_at=NOW, outcome='lose')
        expected_at = NOW
    db.fwa_war_plan_auto.rows = [row]
    before = deepcopy(row)
    summary = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW))['clans'][0]
    assert summary['updated_at'] == expected_at
    assert summary['sent_at'] == (None if state == 'claimed' else expected_at)
    assert summary['state'] == ('claimed' if state == 'claimed' else 'sent')
    assert db.fwa_war_plan_auto.rows == [before]


@pytest.mark.parametrize('permissions', [0, 8])
@pytest.mark.parametrize('master_enabled', [False, True])
def test_plan_endpoint_setting_visibility_and_safe_projection(monkeypatch, permissions, master_enabled):
    db = fixture_db()
    db.fwa_points.rows[0]['auto_post_enabled'] = master_enabled
    db.clan_log_settings.rows.append({'_id': '#P0Y', 'enabled': False, 'version': 3,
                                      'updated_by': 'private actor', 'internal': 'not public'})

    @asynccontextmanager
    async def mongo(_request):
        yield db

    monkeypatch.setattr(plans, 'mongo', mongo)
    guard = AsyncMock(return_value={'permissions': permissions})
    monkeypatch.setattr(plans, 'require_manage', guard)
    response = run(plans.overview(NS()))
    result = json.loads(response.text)
    assert result['auto_post'] is master_enabled
    assert result['window_days'] == 30
    assert result['clans'][0]['channel_id'] == CHANNEL
    assert all(set(row) == {'tag', 'name', 'type', 'channel_id', 'state', 'outcome', 'updated_at', 'sent_at', 'settings', 'revision'}
               for row in result['clans'])
    assert result['clans'][0]['settings'] == {'enabled': False}
    assert result['clans'][0]['revision'] == '3'
    assert result['clans'][1]['settings'] == {'enabled': True}
    assert result['clans'][1]['revision'] == '0'
    assert 'private actor' not in response.text and 'not public' not in response.text
    guard.assert_awaited_once_with(guard.await_args.args[0], 'clans')
    assert response.headers['Cache-Control'] == 'no-store'


def test_plan_endpoint_denies_before_opening_storage(monkeypatch):
    monkeypatch.setattr(plans, 'require_manage', AsyncMock(side_effect=web.HTTPForbidden()))
    opened = AsyncMock(side_effect=AssertionError('Storage opened before authorization'))
    monkeypatch.setattr(plans, 'mongo', opened)
    with pytest.raises(web.HTTPForbidden):
        run(plans.overview(NS()))
    opened.assert_not_called()


@pytest.mark.parametrize('metadata,permissions,problem', [
    ({'locked': True}, 8, 'locked_post'),
    ({'archived': True}, 8, 'archived_thread'),
    ({}, 0, 'missing_permission'),
    ({}, 8, None),
])
def test_moderation_options_explain_thread_causes(metadata, permissions, problem):
    actor = {'permissions': permissions, 'role_ids': set(), 'user_id': '1'}
    parent = {'id': PARENT, 'guild_id': str(GUILD), 'type': 15}
    channel = {'id': THREAD, 'guild_id': str(GUILD), 'parent_id': PARENT,
               'type': 11, 'name': 'Saved post', 'thread_metadata': metadata}
    option = events._channel_option(channel, actor, lambda *_: permissions, parent=parent)
    assert option['problem'] == problem


@pytest.mark.parametrize('failure,expected', [
    (web.HTTPNotFound, 'deleted'), (web.HTTPForbidden, 'missing_permission'),
    (web.HTTPServiceUnavailable, None),
])
def test_moderation_settings_missing_destination_records_cause_without_extra_lookups(monkeypatch, failure, expected):
    saved = MemberEventStore.default_settings()
    for event in saved['events'].values():
        event.update(channel_id=None, forum_tag_id=None)
    saved['main'] = {'channel_id': CHANNEL, 'forum_tag_id': None}
    saved['events']['join']['channel_id'] = CHANNEL
    store = NS(settings=AsyncMock(return_value=saved), bot_actors=AsyncMock(return_value={}))
    class Store:
        default_settings = staticmethod(MemberEventStore.default_settings)

        def __new__(cls, _collection):
            return store
    monkeypatch.setattr(events, 'MemberEventStore', Store)

    @asynccontextmanager
    async def mongo(_request):
        yield NS(member_events=NS())

    monkeypatch.setattr(events, 'mongo', mongo)
    monkeypatch.setattr(events, 'require_manage', AsyncMock(return_value={'permissions': 8, 'role_ids': set(), 'user_id': '1'}))
    monkeypatch.setattr(events, '_own_bot', AsyncMock(return_value=None))
    monkeypatch.setattr(events, '_bot_permissions', AsyncMock(return_value=(
        {'permissions': 8, 'role_ids': set(), 'user_id': '1'}, lambda *_: 8)))
    resolve = AsyncMock(side_effect=failure())
    monkeypatch.setattr(events, '_resolve_option', resolve)

    async def discord(request, method, path, **kwargs):
        assert method == 'GET'
        if path.endswith('/threads/active'):
            return {'threads': []}
        return []

    monkeypatch.setattr(server_management, 'discord', discord)
    result = json.loads(run(events.settings(NS())).text)
    assert result['destination_problems']['main']['problem'] == expected
    assert result['destination_problems']['events']['join']['problem'] == expected
    assert result['destination_problems']['events']['leave']['problem'] == expected
    assert set(result['main']) == {'channel_id', 'forum_tag_id'}
    assert set(result['events']['join']) == {'enabled', 'channel_id', 'forum_tag_id'}
    editable = {key: result[key] for key in
                ('schema_version', 'revision', 'main', 'categories', 'events', 'ignores', 'invite_names')}
    assert events._checked_settings(editable)['main'] == result['main']
    assert result['unavailable'] == (['destinations'] if failure is web.HTTPServiceUnavailable else [])
    resolve.assert_awaited_once()


def test_moderation_settings_denies_before_storage(monkeypatch):
    monkeypatch.setattr(events, 'require_manage', AsyncMock(side_effect=web.HTTPForbidden()))
    opened = AsyncMock(side_effect=AssertionError('Storage opened before authorization'))
    monkeypatch.setattr(events, 'mongo', opened)
    with pytest.raises(web.HTTPForbidden):
        run(events.settings(NS()))
    opened.assert_not_called()


@pytest.mark.parametrize('selected,expected', [(None, ['#P0Y']), ('#Q2L', ['#Q2L']), ('#P0Y', ['#P0Y'])])
def test_plan_overview_normalizes_rows_without_shadowing_exact_query(selected, expected):
    from utils.clan_directory import AWAITING
    db = fixture_db()
    db.clans.rows[1]['type'] = AWAITING
    options = {'clan_tag': selected} if selected is not None else {}
    result = run(WarPlanAutomationStore(db).overview(GUILD, at=NOW, **options))
    assert [row['tag'] for row in result['clans']] == expected
    assert result['unavailable'] == []
    if selected == '#Q2L':
        assert result['clans'][0]['type'] == AWAITING
    for collection in (db.clans, db.bot_config, db.fwa_war_plan_auto):
        collection.insert_one.assert_not_awaited()
        collection.update_one.assert_not_awaited()
