"""Read-only reminder summaries use the worker's threshold and claim rules."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from utils import war_reminders as reminders
from utils.war_reminder_store import WarReminderStore, occurrence_key

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
CONFIG = {
    **reminders.settings(), '_id': '#P2Y', 'enabled': True,
    'channel_id': '123456789012345678', 'minutes': [480, 60],
    'version': 2, 'updated_at': NOW - timedelta(days=1),
}
WAR = {'start': NOW - timedelta(hours=23), 'end': NOW + timedelta(hours=2)}
STATE = {
    'war_start': WAR['start'], 'war_end': WAR['end'], 'error': None,
    'checked_at': NOW, 'settings_version': 2,
    'settings_updated_at': CONFIG['updated_at'],
}


def store_with_claims(claims=()):
    store = WarReminderStore.__new__(WarReminderStore)
    cursor = NS(to_list=AsyncMock(return_value=[{'_id': key} for key in claims]))
    store.deliveries = NS(find=Mock(return_value=cursor))
    store.current_maintenance_window = AsyncMock(return_value=True)
    return store


def test_next_threshold_is_the_same_event_the_worker_will_find_due():
    at, event = reminders.next_run(WAR, CONFIG, NOW)
    assert (at, event) == (WAR['end'] - timedelta(hours=1), '60')
    assert reminders.due(WAR, CONFIG, at) == [event]


def test_due_occurrence_is_ready_now_and_claimed_occurrences_are_excluded():
    now = WAR['end'] - timedelta(minutes=59)
    assert reminders.next_run(WAR, CONFIG, now) == (now, '60')
    assert reminders.next_run(WAR, CONFIG, now, claimed=['60']) is None
    assert reminders.next_run(WAR, CONFIG, WAR['end']) is None
    assert reminders.next_run(None, CONFIG, NOW) is None
    assert reminders.next_run(WAR, {**CONFIG, 'enabled': False}, NOW) is None


def test_recovery_uses_latest_catchup_only_and_never_falls_back_to_earlier_claim():
    war = {**WAR, 'end': NOW + timedelta(minutes=40)}
    since = NOW - timedelta(hours=8)
    missed = reminders.catchup_events(war, CONFIG, NOW, since, war['start'])
    assert [event for event, _ in missed] == ['480', '60']
    assert reminders.next_run(war, CONFIG, NOW, maintenance_since=since,
                              prior_war_start=war['start']) == (NOW, '60')
    assert reminders.next_run(war, CONFIG, NOW, ['60'], maintenance_since=since,
                              prior_war_start=war['start']) is None


def test_store_reads_existing_claim_keys_without_mutating_receipts():
    key = occurrence_key(CONFIG['_id'], WAR['start'], '60')
    store = store_with_claims([key])
    before = deepcopy((CONFIG, STATE))
    assert asyncio.run(store.next_run(CONFIG, STATE, NOW)) is None
    assert before == (CONFIG, STATE)
    query, projection = store.deliveries.find.call_args.args
    assert key in query['_id']['$in'] and projection == {'_id': 1}
    assert not hasattr(store.deliveries, 'insert_one')


@pytest.mark.parametrize('patch', [
    {'error': 'Maintenance'}, {'settings_version': 1},
    {'war_end': None}, {'war_start': None},
])
def test_unknown_or_paused_status_has_no_next_run_and_no_receipt_query(patch):
    store = store_with_claims()
    assert asyncio.run(store.next_run(CONFIG, {**STATE, **patch}, NOW)) is None
    store.deliveries.find.assert_not_called()


def test_recovery_rechecks_current_maintenance_window_before_showing_catchup():
    store = store_with_claims()
    state = {**STATE, 'war_end': NOW + timedelta(minutes=40),
             'maintenance_since': NOW - timedelta(hours=8)}
    assert asyncio.run(store.next_run(CONFIG, state, NOW)) == (NOW, '60')
    store.current_maintenance_window.assert_awaited_once_with(
        CONFIG, state['maintenance_since'], STATE['war_start'])
    store.current_maintenance_window.return_value = False
    store.deliveries.find.reset_mock()
    assert asyncio.run(store.next_run(CONFIG, state, NOW)) is None
    store.deliveries.find.assert_not_called()


def test_malformed_clan_does_not_hide_other_schedule_summaries():
    store = store_with_claims()
    store.next_run = AsyncMock(side_effect=[ValueError('bad data'), (NOW, '60')])
    rows = [({'tag': '#BAD'}, {}, {}, None), ({'tag': '#P2Y'}, CONFIG, STATE, None)]
    result, unavailable = asyncio.run(store.next_runs(rows, NOW))
    assert result == {'#P2Y': (NOW, '60')} and unavailable == ['#BAD']


def test_overview_exposes_next_run_fields_and_partial_failure_without_writes(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import war_reminders as api

    monkeypatch.setattr(api, 'require_manage', AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    clan = {'tag': '#P2Y', 'name': 'Fixture clan'}
    bad = {'tag': '#BAD', 'name': 'Unavailable clan'}
    rows = [(clan, CONFIG, STATE, None), (bad, None, None, None)]
    store = NS(
        family_overview=AsyncMock(return_value=rows),
        next_runs=AsyncMock(return_value=({'#P2Y': (NOW, '60')}, ['#BAD'])),
        delivery_counts=AsyncMock(return_value=({}, {}, [])),
    )
    monkeypatch.setattr(api, 'WarReminderStore', lambda db: store)
    body = json.loads(asyncio.run(api.overview(NS(query={}))).text)
    assert body['clans'][0]['next_run_at'] == NOW.isoformat()
    assert body['clans'][0]['next_event'] == '60'
    assert body['clans'][1]['next_run_at'] is None
    assert body['clans'][1]['next_event'] is None
    assert body['unavailable'] == ['#BAD']
    assert set(vars(store)) == {'family_overview', 'next_runs', 'delivery_counts'}


def test_overview_keeps_other_clans_when_saved_schedule_is_malformed(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import war_reminders as api

    monkeypatch.setattr(api, 'require_manage', AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    rows = [({'tag': '#BAD', 'name': 'Broken'}, {**CONFIG, 'minutes': None}, STATE, None),
            ({'tag': '#P2Y', 'name': 'Valid'}, CONFIG, STATE, None)]
    store = NS(family_overview=AsyncMock(return_value=rows),
               next_runs=AsyncMock(return_value=({'#P2Y': (NOW, '60')}, ['#BAD'])),
               delivery_counts=AsyncMock(return_value=({}, {}, [])))
    monkeypatch.setattr(api, 'WarReminderStore', lambda db: store)
    body = json.loads(asyncio.run(api.overview(NS(query={}))).text)
    assert body['clans'][0]['health']['label'] == 'Summary unavailable'
    assert body['clans'][1]['next_event'] == '60'
    assert body['unavailable'] == ['#BAD']


def test_delivery_counts_exclude_tests_removed_clans_and_group_sending_as_uncertain():
    from bson.int64 import Int64

    store = WarReminderStore.__new__(WarReminderStore)
    rows = [
        {'_id': {'clan_tag': '#P2Y', 'status': 'sent'}, 'count': Int64(4)},
        {'_id': {'clan_tag': '#P2Y', 'status': 'sending'}, 'count': 2},
        {'_id': {'clan_tag': '#P2Y', 'status': 'uncertain'}, 'count': 1},
        {'_id': {'clan_tag': '#P2Y', 'status': 'skipped'}, 'count': 3},
        {'_id': {'clan_tag': '#P2Y', 'status': 'failed'}, 'count': 1},
    ]
    cursor = NS(to_list=AsyncMock(return_value=rows))
    store.deliveries = NS(aggregate=AsyncMock(return_value=cursor))
    since = NOW - timedelta(days=3)
    counts, clans, unavailable = asyncio.run(store.delivery_counts(
        since, now=NOW, clan_tags=['#P2Y', '#EMPTY']))
    assert counts == {'sent': 4, 'skipped': 3, 'failed': 1, 'uncertain': 3}
    assert clans['#P2Y'] == counts
    assert clans['#EMPTY'] == {'sent': 0, 'skipped': 0, 'failed': 0, 'uncertain': 0}
    assert unavailable == []
    args = store.deliveries.aggregate.await_args
    assert args.kwargs == {'maxTimeMS': 10000}
    assert args.args[0][0] == {'$match': {
        'clan_tag': {'$in': ['#P2Y', '#EMPTY']}, 'test': False,
        'at': {'$gte': since, '$lte': NOW},
    }}


def test_delivery_counts_keep_other_clan_results_when_one_group_is_invalid():
    store = WarReminderStore.__new__(WarReminderStore)
    cursor = NS(to_list=AsyncMock(return_value=[
        {'_id': {'clan_tag': '#BAD', 'status': {'malformed': True}}, 'count': 1},
        {'_id': {'clan_tag': '#P2Y', 'status': 'sent'}, 'count': 2},
    ]))
    store.deliveries = NS(aggregate=AsyncMock(return_value=cursor))
    counts, clans, unavailable = asyncio.run(store.delivery_counts(
        NOW - timedelta(days=1), now=NOW, clan_tags=['#BAD', '#P2Y']))
    assert counts['sent'] == clans['#P2Y']['sent'] == 2
    assert unavailable == ['#BAD']


@pytest.mark.parametrize('delta', [timedelta(days=31), -timedelta(seconds=1)])
def test_delivery_count_window_is_bounded_before_any_query(delta):
    store = WarReminderStore.__new__(WarReminderStore)
    store.deliveries = NS(aggregate=AsyncMock())
    with pytest.raises(ValueError):
        asyncio.run(store.delivery_counts(NOW-delta, now=NOW, clan_tags=['#P2Y']))
    store.deliveries.aggregate.assert_not_awaited()


@pytest.mark.parametrize('value', ['', '0', '31', '-1', '1.5', 'true', ' 3', '003'])
def test_overview_rejects_malformed_count_windows_after_auth_before_database(monkeypatch, value):
    from aiohttp import web
    from cwl_web import war_reminders as api

    auth = AsyncMock()
    database = Mock()
    monkeypatch.setattr(api, 'require_manage', auth)
    monkeypatch.setattr(api, 'mongo', database)
    request = NS(query={'days': value})
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(api.overview(request))
    auth.assert_awaited_once_with(request, 'clans')
    database.assert_not_called()


def test_overview_counts_failure_keeps_known_clan_data(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import war_reminders as api

    monkeypatch.setattr(api, 'require_manage', AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    rows = [({'tag': '#P2Y', 'name': 'Clan'}, CONFIG, STATE, None)]
    store = NS(family_overview=AsyncMock(return_value=rows),
               next_runs=AsyncMock(return_value=({'#P2Y': (NOW, '60')}, [])),
               delivery_counts=AsyncMock(side_effect=RuntimeError('unavailable')))
    monkeypatch.setattr(api, 'WarReminderStore', lambda db: store)
    result = json.loads(asyncio.run(api.overview(NS(query={}))).text)
    assert result['counts'] is None and result['days'] == 3
    assert result['clans'][0]['counts'] is None
    assert result['clans'][0]['next_event'] == '60'
    assert result['unavailable'] == ['#P2Y']


def test_nonmapping_status_keeps_valid_overview_rows(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import war_reminders as api

    monkeypatch.setattr(api, 'require_manage', AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    rows = [({'tag': '#BAD', 'name': 'Broken status'}, CONFIG, ['malformed'], None),
            ({'tag': '#P2Y', 'name': 'Valid'}, CONFIG, STATE, None)]
    store = NS(family_overview=AsyncMock(return_value=rows),
               next_runs=AsyncMock(return_value=({'#P2Y': (NOW, '60')}, ['#BAD'])),
               delivery_counts=AsyncMock(return_value=({}, {}, [])))
    monkeypatch.setattr(api, 'WarReminderStore', lambda db: store)
    body = json.loads(asyncio.run(api.overview(NS(query={}))).text)
    assert body['clans'][0]['checked_at'] is None
    assert body['clans'][0]['health']['label'] == 'Summary unavailable'
    assert body['clans'][1]['next_event'] == '60'
    assert body['unavailable'] == ['#BAD']


def test_family_overview_excludes_invalid_identity_before_batch_reads(monkeypatch):
    from utils import war_reminder_store as storage

    def cursor(rows):
        value = NS(to_list=AsyncMock(return_value=rows))
        value.sort = Mock(return_value=value)
        return value

    valid = {'tag': '#P2Y', 'name': 'Valid'}
    invalid = [{'name': 'Missing'}, {'tag': ['#BAD']}, {'tag': ''},
               {'tag': None}, {'tag': '#WITH SPACE'}, {'tag': 'unbound'}, ['malformed']]
    clans = NS(find=Mock(return_value=cursor([*invalid, valid])))
    settings = NS(find=Mock(return_value=cursor([])))
    statuses = NS(find=Mock(return_value=cursor([])))
    deliveries = NS(aggregate=AsyncMock(return_value=cursor([])))
    collections = {'war_reminder_settings': settings, 'war_reminder_status': statuses,
                   'war_reminder_deliveries': deliveries}
    monkeypatch.setattr(storage, 'collection',
                        lambda db, name='war_reminder_settings': collections[name])
    store = WarReminderStore(NS(clans=clans))
    rows = asyncio.run(store.family_overview())
    assert rows == [(valid, None, None, None)]
    assert store.overview_unavailable == ['clan_identity']
    settings.find.assert_called_once_with({'_id': {'$in': ['#P2Y']}})
    assert deliveries.aggregate.await_args.args[0][0]['$match']['clan_tag'] == {'$in': ['#P2Y']}


def test_overview_reports_unidentifiable_clan_without_exposing_storage_id(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import war_reminders as api

    monkeypatch.setattr(api, 'require_manage', AsyncMock())
    @asynccontextmanager
    async def mongo(request):
        yield object()
    monkeypatch.setattr(api, 'mongo', mongo)
    store = NS(overview_unavailable=['clan_identity'],
               family_overview=AsyncMock(return_value=[]),
               next_runs=AsyncMock(return_value=({}, [])),
               delivery_counts=AsyncMock(return_value=({}, {}, [])))
    monkeypatch.setattr(api, 'WarReminderStore', lambda db: store)
    body = json.loads(asyncio.run(api.overview(NS(query={}))).text)
    assert body['clans'] == [] and body['unavailable'] == ['clan_identity']
