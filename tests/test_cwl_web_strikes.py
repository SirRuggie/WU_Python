"""Isolated strike route guards and response-shape regressions."""

import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
import pytest

from cwl_web import strikes


def test_mutation_authorization_runs_before_handler():
    called = []

    async def deny(request, section, *, write=False):
        assert section == 'strikes'
        assert write is True
        raise web.HTTPForbidden(text='No strike access')

    @strikes.endpoint
    async def mutating_handler(request):
        called.append(True)
        return web.json_response({'ok': True})

    async def run():
        with patch.object(strikes.shared, 'require_manage', deny):
            with pytest.raises(web.HTTPForbidden):
                await mutating_handler(SimpleNamespace(method='POST'))

    asyncio.run(run())
    assert called == []


@pytest.mark.parametrize('value', [True, 1.0, '1.0', '１', '-1', None])
def test_number_rejects_ambiguous_input(value):
    with pytest.raises(ValueError):
        strikes.number(value)


def test_completed_war_is_not_labeled_one_missed():
    row = {'_id': 'done', 'player_tag': '#PC9YGL0JL', 'kind': 'completed',
           'status': 'completed', 'source': 'war', 'occurred_at': '2026-10-19T12:00:00+00:00',
           'missed_attacks': 0}
    visible = strikes.entry(row, {})
    assert visible['status'] != 'recorded'
    assert visible['kind'] != 'miss'


def test_import_apply_returns_numeric_skipped_count():
    class Ledger:
        async def validate_import_selection(self, guild_id, preview_id, actor_id, war_keys):
            assert war_keys == ['war1']

        async def apply_import(self, guild_id, preview_id, actor_id, excluded_keys=(), *, war_keys=None):
            assert guild_id == strikes.GUILD_ID
            assert preview_id == 'preview1234567890'
            assert actor_id == 123
            assert excluded_keys == ['row1']
            return {'applied': 2, 'strikes': 1, 'existing': 3,
                    'added_strikes': 1, 'history_only': 1, 'duplicates': 3,
                    'excluded': 1, 'skipped': [{'war': 'one'}, {'war': 'two'}]}

    async def permit(request, section, *, write=False):
        assert section == 'strikes_add'

    async def request_body(request, allowed):
        return {'preview_id': 'preview1234567890', 'excluded_keys': ['row1'], 'war_keys': ['war1']}

    async def fake_service(request, db):
        return Ledger()

    @asynccontextmanager
    async def fake_mongo(request):
        yield object()

    async def run():
        app = {}
        request = SimpleNamespace(method='POST', app=app)
        with patch.object(strikes.shared, 'require_manage', permit), \
             patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'body', request_body), \
             patch.object(strikes, 'service', fake_service), \
             patch('cwl_web.app._session', return_value={'user_id': '123'}):
            response = await strikes.import_apply(request)
            queued = json.loads(response.text)
            assert response.status == 202
            await asyncio.gather(*strikes._jobs(app)['tasks'])
            poll = SimpleNamespace(method='GET', app=app, match_info={'job_id': queued['job_id']})
            return await strikes.import_job(poll)

    response = asyncio.run(run())
    payload = json.loads(response.text)
    assert payload['result'] == {'applied': 2, 'strikes': 1, 'skipped': 4, 'skipped_wars': 2,
                                 'added_strikes': 1, 'history_only': 1, 'duplicates': 3, 'excluded': 1,
                                 'deferred_accounts': [], 'deferred_count': 0,
                                 'skipped_war_details': [{'war': 'one'}, {'war': 'two'}],
                                 'cwl_wars': 0, 'cwl_records': 0, 'cwl_missed': 0}


def test_confirmed_departed_discord_member_has_no_exempt_roles():
    async def missing(request, method, path):
        raise web.HTTPNotFound()

    async def run():
        request = SimpleNamespace(app={})
        with patch.object(strikes.shared, 'discord', missing):
            ledger = await strikes.service(request, object())
            assert await ledger.role_resolver(strikes.GUILD_ID, 123) == []
    asyncio.run(run())


def test_my_strikes_is_signed_in_own_account_read_and_serializes_dates():
    from datetime import datetime, timezone

    strike_date = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    expiry = datetime(2027, 2, 8, 12, tzinfo=timezone.utc)
    calls = []

    class Cursor:
        async def to_list(self, *, length):
            assert length == 100
            return [{'player_tag': '#OWN', 'player_name': 'Owned',
                     'town_hall': 16, 'current_clan_tag': '#CLAN'}]

    class Collection:
        def find(self, query, projection):
            assert query['player_tag']['$in'] == ['#OWN']
            return Cursor()

    class Ledger:
        async def history(self, guild_id, *, player_tag, status, limit, now):
            calls.append(('history', player_tag, status, limit, now))
            return {'total': 1, 'items': [{
                '_id': 'private-row', 'player_tag': player_tag,
                'kind': 'strike', 'occurred_at': strike_date,
                'expires_at': expiry, 'clan_tag': '#CLAN',
                'reason': 'Missed both attacks', 'player_name': 'Owned',
            }]}

        async def streak(self, guild_id, player_tag):
            calls.append(('streak', player_tag))
            return {'count': 1}

    @asynccontextmanager
    async def fake_mongo(request):
        yield SimpleNamespace(strike_profiles=Collection())

    async def own_links(member_id):
        assert member_id == 123
        return SimpleNamespace(sources={'#OWN': 123}, conflicts=set(), unavailable=False)

    async def fake_clans(db):
        return [{'tag': '#CLAN', 'name': 'Clan name'}]

    async def run():
        request = SimpleNamespace(method='GET', app={})
        with patch('cwl_web.app._session', return_value={'user_id': '123'}), \
             patch.object(strikes.recruit_links, 'resolve', own_links), \
             patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'service', AsyncMock(return_value=Ledger())), \
             patch.object(strikes, 'clan_rows', fake_clans), \
             patch('cwl_web.cwl_strike_records.summaries', AsyncMock(return_value={'#OWN': {'count': 0, 'months': [], 'items': []}})):
            response = await strikes.my_strikes(request)
        return json.loads(response.text)

    payload = asyncio.run(run())
    assert [row['tag'] for row in payload['accounts']] == ['#OWN']
    assert payload['accounts'][0]['active_strikes'] == 1
    assert payload['accounts'][0]['active'][0]['occurred_at'] == strike_date.isoformat()
    assert payload['accounts'][0]['active'][0]['expires_at'] == expiry.isoformat()
    assert payload['accounts'][0]['active'][0]['clan_name'] == 'Clan name'
    assert payload['accounts'][0]['streak'] == {
        'wars_played': 1, 'next_milestone': 2, 'wars_remaining': 1,
    }
    assert {call[1] for call in calls} == {'#OWN'}


def test_my_strikes_hides_disputed_accounts_and_marks_partial_links():
    account_reads = []

    @asynccontextmanager
    async def fake_mongo(request):
        account_reads.append('mongo')
        yield SimpleNamespace(strike_profiles=SimpleNamespace())

    async def links(member_id):
        return SimpleNamespace(sources={}, conflicts={'#DISPUTED'}, unavailable=True)

    async def fake_clans(db):
        return []

    async def run():
        request = SimpleNamespace(method='GET', app={})
        with patch('cwl_web.app._session', return_value={'user_id': '123'}), \
             patch.object(strikes.recruit_links, 'resolve', links), \
             patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'service', AsyncMock(side_effect=lambda *args: account_reads.append('service'))), \
             patch.object(strikes, 'clan_rows', fake_clans):
            return await strikes.my_strikes(request)

    payload = json.loads(asyncio.run(run()).text)
    assert payload['accounts'] == []
    assert payload['disputed_accounts'] == [{'tag': '#DISPUTED', 'link_status': 'disputed'}]
    assert payload['links_partial'] is True
    assert payload['link_warning']
    assert account_reads == []


def test_my_strikes_requires_a_signed_in_session():
    from aiohttp import web

    async def run():
        request = SimpleNamespace(method='GET', app={})
        with patch('cwl_web.app._session', side_effect=web.HTTPUnauthorized()):
            with pytest.raises(web.HTTPUnauthorized):
                await strikes.my_strikes(request)

    asyncio.run(run())


def test_overview_passes_plan_neutral_history_status_to_storage():
    requested = []

    class Ledger:
        async def history(self, guild_id, **kwargs):
            requested.append(kwargs)
            return {'items': [], 'total': 0}

    @asynccontextmanager
    async def fake_mongo(request):
        class Profiles:
            def find(self, *args, **kwargs):
                return SimpleNamespace(to_list=AsyncMock(return_value=[]))
        yield SimpleNamespace(strike_profiles=Profiles())

    async def fake_clans(db):
        return []

    async def run():
        request = SimpleNamespace(method='GET', app={}, query={'status': 'plan_neutral'})
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'service', AsyncMock(return_value=Ledger())), \
             patch.object(strikes, 'clan_rows', fake_clans):
            return await strikes.overview(request)

    response = asyncio.run(run())
    assert response.status == 200
    assert requested[0]['status'] == 'plan_neutral'


def test_preview_api_separates_deferred_accounts_from_skipped_wars():
    from datetime import datetime, timezone
    from utils import strike_wars

    end = datetime(2026, 10, 19, tzinfo=timezone.utc)
    deferred = {'row_id': 'war:x', 'player_tag': '#PC9YGL0JL',
                'player_name': 'Player', 'clan_tag': '#2UVGQU9',
                'clan_name': 'Family', 'war_end': end,
                'missed_attacks': 2, 'reason': 'Account owner conflict'}

    class Ledger:
        async def preview_import(self, guild_id, wars, actor_id, *, cwl_wars=()):
            return {'preview_id': 'id123', 'wars': 1, 'war_list': [], 'items': [],
                    'summary': {'strikes': 0, 'accounts': 0, 'history_only': 0},
                    'existing': 0, 'deferred_accounts': [deferred],
                    'skipped': [{'war': '#2UVGQU9', 'reason': 'Account links unavailable'}]}

    async def fake_service(request, db):
        return Ledger()

    async def fake_clans(db):
        return [{'tag': '#2UVGQU9', 'name': 'Family'}]

    async def fake_history(clan_tag, days=90):
        return {'wars': [{'end_time': end}], 'skipped': [], 'source_count': 1}

    @asynccontextmanager
    async def fake_mongo(request):
        yield object()

    async def run():
        with patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'service', fake_service), \
             patch.object(strikes, 'clan_rows', fake_clans), \
             patch.object(strike_wars, 'fetch_history_report', fake_history):
            return await strikes._preview_work({}, 123, 90)
    result = asyncio.run(run())
    assert result['summary'] == {'strikes': 0, 'accounts': 0, 'history_only': 0}
    assert result['deferred_count'] == 1
    assert result['deferred_accounts'][0]['war_end'] == end.isoformat()
    assert result['incomplete_wars'] == 1
    assert result['coverage'][0]['deferred_accounts'] == 1
    assert result['coverage'][0]['processing_skipped_wars'] == 1


def test_quarantine_resolution_keeps_manage_permission_and_revision_boundary():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from contextlib import asynccontextmanager
    from aiohttp import web
    import pytest
    async def run():
        request=SimpleNamespace(method='POST')
        denied=AsyncMock(side_effect=web.HTTPForbidden())
        with patch.object(strikes.shared,'require_manage',denied):
            with pytest.raises(web.HTTPForbidden):await strikes.tracking_resolve(request)
            assert denied.call_args.args[1]=='strikes' and denied.call_args.kwargs['write'] is True
        @asynccontextmanager
        async def mongo(request):yield object()
        resolver=AsyncMock(return_value={'actor_id':123,'reason':'Reviewed','revision':2})
        with patch.object(strikes.shared,'require_manage',AsyncMock()), \
             patch.object(strikes.shared,'identity',AsyncMock(return_value={'user_id':'123'})), \
             patch.object(strikes.shared,'mongo',mongo), \
             patch.object(strikes,'body',AsyncMock(return_value={'war_key':'war','revision':1,'reason':'Reviewed'})), \
             patch.object(strikes,'StrikeTracking',return_value=SimpleNamespace(resolve_review=resolver)):
            result=await strikes.tracking_resolve(request)
            assert result.status==200
            resolver.assert_awaited_once_with(strikes.GUILD_ID,'war',1,'Reviewed',123)
    asyncio.run(run())


def test_tracking_status_summary_counts_idle_and_slow():
    rows = [
        {'status': 'healthy', 'slow': False}, {'status': 'healthy', 'slow': True},
        {'status': 'behind', 'slow': True}, {'status': 'idle', 'slow': False},
        {'status': 'idle', 'slow': False}, {'status': 'private', 'slow': False},
        {'status': 'error', 'slow': False},
    ]

    @asynccontextmanager
    async def fake_mongo(request):
        yield object()

    async def fake_clans(db):
        return [{'tag': '#2UVGQU9', 'name': 'Family'}]

    async def run():
        with patch.object(strikes.shared, 'require_manage', AsyncMock()), \
             patch.object(strikes.shared, 'mongo', fake_mongo), \
             patch.object(strikes, 'clan_rows', fake_clans), \
             patch.object(strikes, 'StrikeTracking',
                          return_value=SimpleNamespace(rows=AsyncMock(return_value=rows))):
            return await strikes.tracking_status(SimpleNamespace(method='GET'))

    body = json.loads(asyncio.run(run()).text)
    assert body['summary'] == {'healthy': 2, 'behind': 1, 'private': 1,
                               'error': 1, 'idle': 2, 'slow': 2, 'total': 7}


@pytest.mark.parametrize('missing', [False, True])
def test_activity_town_hall_levels_use_public_reader_without_writes(missing):
    from copy import deepcopy
    from unittest.mock import Mock
    from utils import town_halls
    from cwl_web import strike_activity_identity

    registry = {'_id': str(strikes.GUILD_ID), 'schema_version': 1, 'revision': 0,
                'lowest_fwa_town_hall': 17,
                'levels': {'17': {'weight': {'min': 150001, 'max': 160000}},
                           '19': {}, '18': {}}}
    before = deepcopy(registry)
    reads = []

    class Collection:
        async def find_one(self, query):
            reads.append(query)
            return None if missing else registry

        def __getattr__(self, name):
            raise AssertionError(f'Unexpected collection operation: {name}')

    collection = Collection()
    database = SimpleNamespace(get_collection=Mock(return_value=collection))
    db = SimpleNamespace(fwa_data=SimpleNamespace(database=database))

    @asynccontextmanager
    async def mongo(_):
        yield db

    async def run():
        read = SimpleNamespace(activity=[], context={'clans': []}, warning=None,
                               history_warning=None, unavailable=False, updating=False, checked_at=None)
        request = SimpleNamespace(query={}, app={})
        with patch.object(strikes.shared, 'mongo', mongo), \
             patch.object(strikes, 'service', AsyncMock()), \
             patch('cwl_web.strike_activity_reads.read_activity', AsyncMock(return_value=read)), \
             patch('utils.player_activity_overview.family_activity_rows', return_value=[]), \
             patch.object(strike_activity_identity, 'account_identities', AsyncMock(return_value=({}, False))):
            response = await strikes.activity_accounts(request)
        assert response.status == 200
        assert json.loads(response.text)['town_hall_levels'] == ([] if missing else [19, 18, 17])
        assert reads == [{'_id': str(strikes.GUILD_ID)}]
        database.get_collection.assert_called_once_with('town_halls')
        assert registry == before
    asyncio.run(run())


@pytest.mark.parametrize('failure', [ValueError('fixture invalid registry'), strikes.PyMongoError('fixture unavailable'), TimeoutError('fixture timeout'), OSError('fixture unreadable'), ConnectionError('fixture disconnected')])
def test_activity_town_hall_registry_failure_keeps_accounts_response_available(failure):
    from utils import town_halls
    from cwl_web import strike_activity_identity

    @asynccontextmanager
    async def mongo(_):
        yield SimpleNamespace()

    async def run():
        read = SimpleNamespace(activity=[], context={'clans': []}, warning=None,
                               history_warning=None, unavailable=False, updating=False, checked_at=None)
        with patch.object(strikes.shared, 'mongo', mongo), \
             patch.object(strikes, 'service', AsyncMock()), \
             patch('cwl_web.strike_activity_reads.read_activity', AsyncMock(return_value=read)), \
             patch('utils.player_activity_overview.family_activity_rows', return_value=[]), \
             patch.object(strike_activity_identity, 'account_identities', AsyncMock(return_value=({}, False))), \
             patch.object(town_halls, 'load', AsyncMock(side_effect=failure)):
            response = await strikes.activity_accounts(SimpleNamespace(query={}, app={}))
        assert response.status == 200
        assert json.loads(response.text)['town_hall_levels'] == []
    asyncio.run(run())
