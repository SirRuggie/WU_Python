"""Kept clans retain identity while active directories exclude them."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils.clan_directory import AWAITING, active_clan_query, is_active_clan, active_directory, active_clan_tag, lazy_cwl_host_tag
from utils.constants import CLAN_TYPES


def matches(doc, query):
    for key, value in query.items():
        if key == '$and':
            if not all(matches(doc, part) for part in value):
                return False
        elif isinstance(value, dict) and '$ne' in value:
            if doc.get(key) == value['$ne']:
                return False
        elif doc.get(key) != value:
            return False
    return True


@pytest.mark.parametrize('extra', [None, {}, {'type': {'$ne': 'FWA'}}, {'type': AWAITING}, {'archived': True}])
def test_active_query_cannot_be_weakened(extra):
    query = active_clan_query(extra)
    for row in ({'type': AWAITING}, {'archived': True}, {'removed': True}):
        assert not matches(row, query)
    if extra in (None, {}) or extra == {'type': {'$ne': 'FWA'}}:
        assert matches({'type': 'CWL'}, query)


def test_query_owns_its_values():
    extra = {'type': {'$ne': 'FWA'}}
    query = active_clan_query(extra)
    extra['type']['$ne'] = AWAITING
    assert not matches({'type': 'FWA'}, query)


@pytest.mark.parametrize('row,expected', [(None, False), ({}, True), ({'type': AWAITING}, False), ({'type': 'CWL'}, True), ({'removed': True}, False), ({'archived': True}, False)])
def test_memory_matches_rule(row, expected):
    assert is_active_clan(row) is expected


def test_family_membership_separate_from_choices_and_cycle_resume():
    asyncio.run(family_membership_separate_from_choices_and_cycle_resume())


async def family_membership_separate_from_choices_and_cycle_resume():
    rows = [{'tag': '#P2Y', 'name': 'Kept', 'type': AWAITING}, {'tag': '#Q2Y', 'name': 'Active', 'type': 'CWL'}]
    provider = SimpleNamespace(family_clans=AsyncMock(return_value={'clans': rows, 'source': 'fixture'}))
    assert len((await provider.family_clans())['clans']) == 2
    assert [row['tag'] for row in (await active_directory(provider))['clans']] == ['#Q2Y']
    mongo = SimpleNamespace(clans=SimpleNamespace(find_one=AsyncMock(side_effect=lambda query: rows[0])))
    assert not await active_clan_tag(mongo, '#P2Y')
    rows[0]['type'] = 'CWL'
    assert await active_clan_tag(mongo, '#P2Y')
    assert len((await active_directory(provider))['clans']) == 2


def test_active_clan_tag_retains_legacy_tag_lookup_and_exact_pause():
    async def run():
        rows = {"P2Y": {"tag": "P2Y", "type": "FWA"}}
        mongo = SimpleNamespace(
            clans=SimpleNamespace(find_one=AsyncMock(side_effect=lambda query: rows.get(query["tag"])))
        )
        assert await active_clan_tag(mongo, "#P2Y")
        rows["P2Y"]["type"] = AWAITING
        assert not await active_clan_tag(mongo, "#P2Y")
        rows["#P2Y"] = {"tag": "#P2Y", "type": "CWL"}
        assert await active_clan_tag(mongo, "#P2Y")
        rows["#P2Y"]["type"] = AWAITING
        rows["P2Y"]["type"] = "FWA"
        assert not await active_clan_tag(mongo, "#P2Y")
    asyncio.run(run())


def test_lazy_host_allows_absent_row_and_preserves_exact_legacy_precedence():
    async def run():
        rows = {}
        mongo = SimpleNamespace(
            clans=SimpleNamespace(find_one=AsyncMock(side_effect=lambda query: rows.get(query['tag'])))
        )
        assert await lazy_cwl_host_tag(mongo, ' p2y ')
        assert not await active_clan_tag(mongo, '#P2Y')
        rows['P2Y'] = {'tag':'P2Y', 'type':AWAITING}
        assert not await lazy_cwl_host_tag(mongo, '#P2Y')
        rows['#P2Y'] = {'tag':'#P2Y', 'type':'CWL'}
        assert await lazy_cwl_host_tag(mongo, 'P2Y')
        rows['#P2Y']['archived'] = True
        rows['P2Y']['type'] = 'CWL'
        assert not await lazy_cwl_host_tag(mongo, '#P2Y')
        mongo.clans.find_one.reset_mock()
        assert not await lazy_cwl_host_tag(mongo, '')
        mongo.clans.find_one.assert_not_awaited()
    asyncio.run(run())


def test_editor_type_and_info_sections():
    from utils.info_channel_content import CLAN_TYPES as info_types
    assert CLAN_TYPES[-1] == AWAITING
    assert AWAITING not in info_types


ROOT = Path(__file__).resolve().parents[1]
# These are stored history or staff editor readers; current lists must use the rule.
ALLOWLIST = {
    'utils/info_channel_content.py': {
        ('active_clan_role_ids', 'mongo.clans.find(ACTIVE_CLAN_QUERY)'),
    },
    'extensions/commands/strikes.py': {
        ('scan_once', "mongo.clans.find({'tag': {'$type': 'string'}}, {'tag': 1})"),
    },
    'utils/strike_store.py': {
        ('StrikeService.activity_core.clans', 'self.mongo.clans.find({}, clan_fields)'),
    },
    'utils/clan_directory.py': {
        ('awaiting_clan_tags', "mongo.clans.find({'type': AWAITING, 'archived': {'$ne': True}, 'removed': {'$ne': True}}, {'tag': 1, 'type': 1})"),
    },
    'extensions/commands/cards.py': {
        ('_candidate_inventories', "mongo.clans.distinct('tag')"),
        ('cards_browse', "mongo.clans.distinct('tag')"),
    },
    # Each exception binds one existing call expression to its owning reader.
    'cwl_web/manage_clans.py': {('listing', 'db.clans.find({})')},
    'cwl_web/clan_history.py': {('history', "db.clans.find({'tag': {'$in': tags}}, {'tag': 1})")},
    'extensions/commands/clan/dashboard/view_clan_list.py': {('view_clan_list', 'mongo.clans.find()')},
    'cwl_web/providers.py': {('LiveProviders.family_clans', "collection.find({'archived': {'$ne': True}, 'removed': {'$ne': True}}, {'_id': 0, 'tag': 1, 'name': 1, 'type': 1, 'archived': 1, 'removed': 1}, max_time_ms=5000)")},
}


def unfiltered_readers(source, filename):
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    exemptions = set(ALLOWLIST.get(filename, set()))
    aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            value = node.value
            if any(isinstance(arg, ast.Constant) and arg.value == 'clans' for arg in value.args):
                aliases.update(target.id for target in node.targets if isinstance(target, ast.Name))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        is_clans = isinstance(owner, ast.Attribute) and owner.attr == 'clans' or isinstance(owner, ast.Name) and owner.id in aliases
        if not is_clans or node.func.attr not in {'find', 'aggregate', 'distinct'}:
            continue
        scope = []
        parent = node
        while parent in parents:
            parent = parents[parent]
            if isinstance(parent, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                scope.append(parent.name)
        call_site = ('.'.join(reversed(scope)), ast.unparse(node))
        if call_site in exemptions:
            assert 'Awaiting allowlist:' in source, filename
            exemptions.remove(call_site)
            continue
        def shared_query(value):
            return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == 'active_clan_query'
        index = 1 if node.func.attr == 'distinct' else 0
        query = node.args[index] if len(node.args) > index else next(
            (kw.value for kw in node.keywords if kw.arg in {'filter', 'query', 'pipeline'}), None)
        guarded = shared_query(query)
        if node.func.attr == 'aggregate' and isinstance(query, (ast.List, ast.Tuple)):
            guarded = any(
                isinstance(stage, ast.Dict) and any(
                    isinstance(key, ast.Constant) and key.value == '$match' and shared_query(value)
                    for key, value in zip(stage.keys, stage.values))
                for stage in query.elts)
        if not guarded:
            found.append(node.lineno)
    return found


def test_current_clan_readers_use_shared_rule():
    for area in ('utils', 'extensions', 'cwl_web'):
        for path in (ROOT / area).rglob('*.py'):
            assert not unfiltered_readers(path.read_text(), str(path.relative_to(ROOT))), str(path.relative_to(ROOT))


def test_reader_guard_rejects_unfiltered_mutant():
    assert unfiltered_readers('async def read(mongo):\n return await mongo.clans.find({}).to_list(length=None)\n', 'utils/mutant.py') == [2]
    assert unfiltered_readers('async def read(mongo):\n return await mongo.clans.find(active_clan_query()).to_list(length=None)\n', 'utils/mutant.py') == []

def test_reader_guard_rejects_unrelated_listing_inside_allowlisted_file():
    source = (ROOT / 'cwl_web/manage_clans.py').read_text()
    source += '\nasync def unrelated_directory(mongo):\n return await mongo.clans.find({}).to_list(length=None)\n'
    assert len(unfiltered_readers(source, 'cwl_web/manage_clans.py')) == 1


def test_reader_guard_rejects_extra_listing_inside_allowlisted_reader():
    source = '# Awaiting allowlist: staff editor.\nasync def listing(db):\n first = db.clans.find({})\n second = db.clans.find({})\n'
    assert unfiltered_readers(source, 'cwl_web/manage_clans.py') == [4]


def test_reader_guard_rejects_nested_helper_in_unfiltered_query_or_projection():
    for call in [
        "mongo.clans.find({'$or': [{}, active_clan_query()]})",
        "mongo.clans.find({}, active_clan_query())",
        "mongo.clans.distinct('tag', {}, projection=active_clan_query())",
    ]:
        assert unfiltered_readers('async def read(mongo):\n return ' + call + '\n', 'utils/mutant.py') == [2]


from test_cwl_auto_place_groups import roster, account


@pytest.mark.parametrize('leader', [False, True])
def test_auto_place_excludes_awaiting_host_without_mutating_assignments(roster, leader):
    from cwl_web.app import _auto_plan
    with roster.tx() as db:
        account(db, '#new', weight=100)
        account(db, '#saved', owner='other', clan='#B', kept=1)
        before = [tuple(row) for row in db.execute('SELECT * FROM roster_entries')]
        result = _auto_plan(db, 1, leaders={'#new': '#B'} if leader else {}, excluded_clan_tags={'#B'})
        assert all(row['assigned_clan_tag'] != '#B' for row in result[0])
        assert [tuple(row) for row in db.execute('SELECT * FROM roster_entries')] == before
        assert not any(row['archived'] for row in db.execute('SELECT archived FROM clans'))


@pytest.mark.parametrize('kind', ['war_reminders', 'war_feed'])
def test_scheduled_scan_pauses_and_resumes_before_any_upstream_or_write(monkeypatch, kind):
    from extensions.tasks import war_reminders, war_feed
    module = war_reminders if kind == 'war_reminders' else war_feed
    async def run():
        row = {'tag': '#P2Y', 'type': AWAITING}
        collection = SimpleNamespace(find_one=AsyncMock(side_effect=lambda *_: row))
        db = SimpleNamespace(clans=collection)
        store = SimpleNamespace(clan_active=lambda tag: active_clan_tag(db, tag), next_scan=AsyncMock(return_value=1), record_status=AsyncMock())
        monkeypatch.setattr(module, 'WarReminderStore' if kind == 'war_reminders' else 'WarFeedStore', lambda _: store)
        monkeypatch.setattr(module.coc_maintenance, 'in_maintenance', lambda: False)
        client = SimpleNamespace(get_current_war=AsyncMock(side_effect=RuntimeError('fixture unavailable')))
        config = {'_id': '#P2Y'}
        args = (db, client, None, None, config) if kind == 'war_reminders' else (db, client, None, config)
        await module.scan_clan(*args)
        client.get_current_war.assert_not_awaited()
        store.record_status.assert_not_awaited()
        store.next_scan.assert_not_awaited()
        row['type'] = 'CWL'
        await module.scan_clan(*args)
        client.get_current_war.assert_awaited_once()
    asyncio.run(run())


def test_strike_notice_cycle_pauses_without_finishing_pending_history():
    from utils.strike_notice_service import StrikeNoticeService
    async def run():
        row = {'type': AWAITING}
        store = SimpleNamespace(clan=AsyncMock(side_effect=lambda _: row), get_settings=AsyncMock(return_value={}), record_check=AsyncMock())
        service = StrikeNoticeService(store, AsyncMock())
        await service.prepare(None, None, 1, {'clan_tag': '#P2Y'})
        store.get_settings.assert_not_awaited()
        store.record_check.assert_not_awaited()
        row['type'] = 'CWL'
        await service.prepare(None, None, 1, {'clan_tag': '#P2Y'})
        store.get_settings.assert_awaited_once()
    asyncio.run(run())


def test_fwa_automation_rereads_type_before_official_request():
    from extensions.fwa_war_plan_delivery import current, WatchOnlyClan
    async def run():
        row = {'tag': '#P2Y', 'type': AWAITING}
        mongo = SimpleNamespace(clans=SimpleNamespace(find_one=AsyncMock(side_effect=lambda *_: row)))
        client = SimpleNamespace(get_clan_war=AsyncMock(side_effect=RuntimeError('fixture unavailable')))
        with pytest.raises(WatchOnlyClan):
            await current(mongo, client, '#P2Y')
        client.get_clan_war.assert_not_awaited()
        row['type'] = 'FWA'
        with pytest.raises(Exception, match='Current war unreadable'):
            await current(mongo, client, '#P2Y')
        client.get_clan_war.assert_awaited_once()
    asyncio.run(run())


def test_th_alert_exact_sender_eligibility_pauses_and_resumes():
    from utils.th_upgrade_alerts import ThUpgradeAlertStore
    async def run():
        row = {'tag': '#P2Y', 'type': AWAITING}
        store = object.__new__(ThUpgradeAlertStore)
        store.mongo = SimpleNamespace(clans=SimpleNamespace(find_one=AsyncMock(side_effect=lambda *_: row)))
        assert await store.active_fwa_clan('#P2Y') is None
        row['type'] = 'FWA'
        assert (await store.active_fwa_clan('#P2Y'))['tag'] == '#P2Y'
    asyncio.run(run())


def test_complete_sweep_does_not_infer_departure_for_paused_clan():
    from copy import deepcopy
    from datetime import timedelta
    from test_player_activity_store import ActivityCollection, PLAYER, CLAN
    from tests.test_player_activity import NOW
    from utils.player_activity_store import PlayerActivityStore
    async def run():
        collection = ActivityCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.record({'tag': PLAYER, 'attackWins': 1}, CLAN, now=NOW)
        before = deepcopy(collection.rows[PLAYER])
        # Another healthy active clan completes; the paused clan was not queried.
        await store.reconcile_membership({'#P2Y': '#Q2Y'}, now=NOW + timedelta(hours=1), paused_clan_tags=[CLAN])
        assert collection.rows[PLAYER] == before
        # After a type change back, a complete observed roster can confirm a departure.
        await store.reconcile_membership({}, now=NOW + timedelta(hours=2))
        assert collection.rows[PLAYER]['left_at'] == NOW + timedelta(hours=2)
    asyncio.run(run())


def test_exact_host_lookup_preserves_awaiting_identity_without_offering_host(monkeypatch):
    import json
    from cwl_web import app
    monkeypatch.setattr(app, '_require', lambda *args: {'user_id': '1'})
    monkeypatch.setattr(app, '_awaiting_hosts', AsyncMock(return_value={'#P2Y'}))
    provider = SimpleNamespace(clan=AsyncMock(return_value={'tag': '#P2Y', 'name': 'Kept clan'}))
    request = SimpleNamespace(query={'tag': '#P2Y'}, app={'providers': provider})
    result = json.loads(asyncio.run(app.lookup_clan(request)).text)
    assert result == {'tag': '#P2Y', 'name': 'Kept clan', 'awaiting': True}
