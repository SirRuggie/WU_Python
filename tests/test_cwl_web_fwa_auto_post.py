"""Fixture-only dashboard adapter coverage for the shared auto-post switch."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import json
import hashlib
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cwl_web.store import Store
from cwl_web.server_management import GUILD_ID

from cwl_web import change_history, manage_operations as operations
from extensions.tasks import fwa_points_monitor as monitor
from tests.test_recruit_question_content import ConfigCollection
from tests.test_strike_ux_backend import Collection as BaseCollection


class Collection(BaseCollection):
    def __init__(self, rows=()):
        super().__init__(rows)
        self.writes = []

    async def update_one(self, query, update, upsert=False):
        self.writes.append((deepcopy(query), deepcopy(update), upsert))
        if self.before_write:
            callback, self.before_write = self.before_write, None
            await callback()
        if isinstance(query.get('watch_list'), list):
            row = self.rows.get(query['_id'])
            if row is None or row.get('watch_list') != query['watch_list']:
                return SimpleNamespace(matched_count=0, upserted_id=None)
            query = {key: value for key, value in query.items() if key != 'watch_list'}
        existed = query.get('_id') in self.rows
        result = await super().update_one(query, update, upsert=upsert)
        result.upserted_id = query.get('_id') if upsert and not existed else None
        return result


def fixture(monkeypatch, row=None, *, absent=False, admin=True):
    config = {'_id': 'config', 'enabled': True,
              'watch_list': [{'tag': 'P2Y', 'name': 'Extra'}], **(row or {})}
    db = SimpleNamespace(fwa_points=Collection([] if absent else [config]),
                         clans=Collection(), bot_config=ConfigCollection())

    @asynccontextmanager
    async def mongo(_request):
        yield db

    monkeypatch.setattr(operations.shared, 'mongo', mongo)
    monkeypatch.setattr(operations.shared, 'identity', AsyncMock(return_value={
        'user_id': '123', 'permissions': 8 if admin else 0,
        'guild_owner': False, 'role_ids': set(), 'scopes': set(),
    }))
    request = SimpleNamespace(match_info={'section': 'fwa_points', 'item': 'settings'})
    return db, request


async def save(monkeypatch, db, request, values, revision=None):
    current = await operations.load_document(db, 'fwa_points', 'settings')
    monkeypatch.setattr('cwl_web.app._json', AsyncMock(return_value={
        'revision': revision if revision is not None else current['revision'], 'values': values,
    }))
    return await operations.save(request)


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.mark.parametrize('stored,expected', [(None, False), (False, False), (True, True), ('true', False), (1, False)])
def test_document_uses_strict_switch_and_existing_boolean_editor(monkeypatch, stored, expected):
    async def scenario():
        db, _ = fixture(monkeypatch, {} if stored is None else {'auto_post_enabled': stored})
        doc = await operations.load_document(db, 'fwa_points', 'settings')
        assert [field['key'] for field in doc['fields']] == ['enabled', 'auto_post', 'watch_list']
        field = doc['fields'][1]
        assert field == {'key': 'auto_post', 'label': 'Auto-post war plans', 'value': expected,
                         'type': 'boolean', 'description': 'Posts Win, Lose and Blacklisted plans when the result is known.'}
    run(scenario())


def test_admin_switch_uses_public_settings_helper_and_records_history(monkeypatch):
    async def scenario():
        db, request = fixture(monkeypatch)
        before = deepcopy(db.fwa_points.rows['config'])
        setter = AsyncMock(wraps=monitor.set_points_settings)
        monkeypatch.setattr(monitor, 'set_points_settings', setter)
        response = await save(monkeypatch, db, request, {'auto_post': True})
        setter.assert_awaited_once_with(db, expected_config=before, auto_post=True, watch_list=None)
        after = db.fwa_points.rows['config']
        assert after == {**before, 'auto_post_enabled': True, 'auto_post_revision': 1}
        assert json.loads(response.text)['fields'][1]['value'] is True
        history = list(db.bot_config.rows.values())
        assert len(history) == 1 and history[0]['status'] == 'saved'
        assert history[0]['before']['auto_post'] is False
        assert history[0]['after']['auto_post'] is True
        assert history[0]['before']['watch_list'] == history[0]['after']['watch_list']
        assert (await monitor.load_config(db))['auto_post_enabled'] is True
    run(scenario())


@pytest.mark.parametrize('value', ['true', 'false', None, 0, 1, [], {}])
def test_non_boolean_rejected_before_history_or_config_write(monkeypatch, value):
    async def scenario():
        db, request = fixture(monkeypatch)
        before = deepcopy(db.fwa_points.rows)
        with pytest.raises(web.HTTPBadRequest) as error:
            await save(monkeypatch, db, request, {'auto_post': value})
        assert error.value.text == 'Select On or Off.'
        assert db.bot_config.rows == {} and db.fwa_points.rows == before
        assert db.fwa_points.writes == []
    run(scenario())


@pytest.mark.parametrize('row,value', [({}, False), ({'auto_post_enabled': True, 'auto_post_revision': 4}, True)])
def test_noop_switch_never_calls_setter_or_advances_revision(monkeypatch, row, value):
    async def scenario():
        db, request = fixture(monkeypatch, row)
        before = deepcopy(db.fwa_points.rows)
        setter = AsyncMock(wraps=monitor.set_points_settings)
        monkeypatch.setattr(monitor, 'set_points_settings', setter)
        await save(monkeypatch, db, request, {'auto_post': value})
        assert db.fwa_points.rows == before and not db.fwa_points.writes
        assert db.bot_config.rows == {}
    run(scenario())


def test_watch_list_only_preserves_switch_and_revision(monkeypatch):
    async def scenario():
        db, request = fixture(monkeypatch, {'auto_post_enabled': True, 'auto_post_revision': 6})
        setter = AsyncMock(wraps=monitor.set_points_settings)
        monkeypatch.setattr(monitor, 'set_points_settings', setter)
        await save(monkeypatch, db, request, {'watch_list': '#P2Y Updated'})
        assert db.fwa_points.rows['config'] == {'_id': 'config', 'enabled': True,
            'watch_list': [{'tag': 'P2Y', 'name': 'Updated'}],
            'auto_post_enabled': True, 'auto_post_revision': 6}
    run(scenario())


def test_discord_change_after_dashboard_load_rejects_old_document(monkeypatch):
    async def scenario():
        db, request = fixture(monkeypatch)
        initial = await operations.load_document(db, 'fwa_points', 'settings')
        await monitor.set_auto_post_enabled(db, True, expected_config=deepcopy(db.fwa_points.rows['config']))
        before = deepcopy(db.fwa_points.rows)
        with pytest.raises(web.HTTPConflict):
            await save(monkeypatch, db, request, {'auto_post': False}, initial['revision'])
        assert db.fwa_points.rows == before and db.bot_config.rows == {}
    run(scenario())


def test_discord_race_after_revision_check_maps_setter_conflict_to_409(monkeypatch):
    async def scenario():
        db, request = fixture(monkeypatch)
        async def discord_change():
            row = db.fwa_points.rows['config']
            await monitor.set_auto_post_enabled(db, True, expected_config=deepcopy(row))
            await monitor.set_auto_post_enabled(db, False, expected_config=deepcopy(row))
        db.fwa_points.before_write = discord_change
        with pytest.raises(web.HTTPConflict) as error:
            await save(monkeypatch, db, request, {'auto_post': True})
        assert error.value.text == 'Settings changed in Discord or another browser. Refresh and review your edit.'
        assert db.fwa_points.rows['config']['auto_post_enabled'] is False
        assert db.fwa_points.rows['config']['auto_post_revision'] == 2
        assert all(row['status'] == 'pending' for row in db.bot_config.rows.values())
    run(scenario())


def test_missing_config_is_conflict_without_creating_config(monkeypatch):
    async def scenario():
        db, request = fixture(monkeypatch, absent=True)
        with pytest.raises(web.HTTPConflict):
            await save(monkeypatch, db, request, {'auto_post': True})
        assert db.fwa_points.rows == {}
    run(scenario())


@pytest.mark.parametrize('operation', ['read', 'save'])
def test_non_admin_denied_by_existing_section_rule(monkeypatch, operation):
    async def scenario():
        db, request = fixture(monkeypatch, admin=False)
        before = deepcopy(db.fwa_points.rows)
        with pytest.raises(web.HTTPForbidden):
            if operation == 'read':
                await operations.read(request)
            else:
                await save(monkeypatch, db, request, {'auto_post': True})
        assert db.fwa_points.rows == before and db.bot_config.rows == {}
    run(scenario())


def test_mixed_save_commits_once_and_restore_uses_same_atomic_helper(monkeypatch):
    async def scenario():
        from cwl_web import change_history
        db, request = fixture(monkeypatch)
        before = deepcopy(db.fwa_points.rows['config'])
        await save(monkeypatch, db, request, {'auto_post': True, 'watch_list': '#P2Y Updated'})
        assert len(db.fwa_points.writes) == 1
        assert db.fwa_points.writes[0][1] == {'$set': {
            'auto_post_enabled': True, 'auto_post_revision': 1,
            'watch_list': [{'tag': 'P2Y', 'name': 'Updated'}]}}
        entry = next(iter(db.bot_config.rows.values()))
        current = await operations.load_document(db, 'fwa_points', 'settings')
        request.query = {'target': '/api/cwl/manage/operations/fwa_points/settings'}
        request.json = AsyncMock(return_value={'id': entry['_id'], 'side': 'before', 'revision': current['revision']})
        monkeypatch.setattr(change_history, 'mongo', operations.shared.mongo)
        monkeypatch.setattr('cwl_web.app._json', lambda req: req.json())
        await change_history.restore(request)
        assert len(db.fwa_points.writes) == 2
        assert db.fwa_points.rows['config'] == {**before, 'auto_post_enabled': False, 'auto_post_revision': 2}
        assert all(row['status'] == 'saved' for row in db.bot_config.rows.values())
    run(scenario())


@pytest.mark.parametrize('changed_field', ['auto_post', 'watch_list'])
@pytest.mark.parametrize('values', [
    {'auto_post': True}, {'watch_list': '#P2Y Updated'},
    {'auto_post': True, 'watch_list': '#P2Y Updated'},
])
def test_either_concurrent_field_change_rejects_all_requested_writes(monkeypatch, changed_field, values):
    async def scenario():
        db, request = fixture(monkeypatch)
        original = deepcopy(db.fwa_points.rows['config'])
        async def discord_change():
            if changed_field == 'auto_post':
                await monitor.set_auto_post_enabled(db, True, expected_config=original)
            else:
                db.fwa_points.rows['config']['watch_list'] = [{'tag': 'P2Y', 'name': 'Discord'}]
        db.fwa_points.before_write = discord_change
        with pytest.raises(web.HTTPConflict):
            await save(monkeypatch, db, request, values)
        expected = {**original, **({'auto_post_enabled': True, 'auto_post_revision': 1}
            if changed_field == 'auto_post' else {'watch_list': [{'tag': 'P2Y', 'name': 'Discord'}]})}
        assert db.fwa_points.rows['config'] == expected
        assert all(row['status'] == 'pending' for row in db.bot_config.rows.values())
    run(scenario())


def test_native_public_switch_keeps_partial_snapshot_contract(monkeypatch):
    async def scenario():
        db, _ = fixture(monkeypatch)
        await monitor.set_auto_post_enabled(db, True, expected_config={
            'auto_post_enabled': False, 'auto_post_revision': 0})
        assert db.fwa_points.rows['config']['auto_post_enabled'] is True
        assert db.fwa_points.rows['config']['watch_list'] == [{'tag': 'P2Y', 'name': 'Extra'}]
    run(scenario())


@pytest.mark.parametrize('changed_field', ['auto_post', 'watch_list'])
def test_mixed_restore_cannot_overwrite_concurrent_discord_edit(monkeypatch, changed_field):
    async def scenario():
        from cwl_web import change_history
        db, request = fixture(monkeypatch)
        await save(monkeypatch, db, request, {'auto_post': True, 'watch_list': '#P2Y Updated'})
        entry = next(iter(db.bot_config.rows.values()))
        current = await operations.load_document(db, 'fwa_points', 'settings')
        before = deepcopy(db.fwa_points.rows['config'])
        request.query = {'target': '/api/cwl/manage/operations/fwa_points/settings'}
        request.json = AsyncMock(return_value={'id': entry['_id'], 'side': 'before', 'revision': current['revision']})
        monkeypatch.setattr(change_history, 'mongo', operations.shared.mongo)
        monkeypatch.setattr('cwl_web.app._json', lambda req: req.json())
        async def discord_change():
            if changed_field == 'auto_post':
                await monitor.set_auto_post_enabled(db, False, expected_config=before)
            else:
                db.fwa_points.rows['config']['watch_list'] = [{'tag': 'P2Y', 'name': 'Discord'}]
        db.fwa_points.before_write = discord_change
        with pytest.raises(web.HTTPConflict):
            await change_history.restore(request)
        expected = {**before, **({'auto_post_enabled': False, 'auto_post_revision': 2}
            if changed_field == 'auto_post' else {'watch_list': [{'tag': 'P2Y', 'name': 'Discord'}]})}
        assert db.fwa_points.rows['config'] == expected
        assert [row['status'] for row in db.bot_config.rows.values()] == ['saved', 'pending']
    run(scenario())


# Real authenticated routes: sessions, CSRF and dashboard/Discord authorization.
@asynccontextmanager
async def route_fixture(tmp_path, *, admin=True, missing_fields=False, absent=False, granted=True):
    config = {'_id': 'config', 'enabled': True}
    if not missing_fields:
        config.update(watch_list=[{'tag': 'P2Y', 'name': 'Extra'}], auto_post_revision=0)
    db = SimpleNamespace(fwa_points=Collection([] if absent else [config]), clans=Collection(), bot_config=Collection(), admin=admin)
    db.bot_config.rows['dashboard-access-v2'] = {'_id': 'dashboard-access-v2', 'revision': 1,
        'grants': [{'kind': 'user', 'id': '123', 'permissions': ['fwa'] if granted else []}]}
    app = web.Application()
    app['store'] = Store(str(tmp_path / 'fixture.sqlite'))
    app['server_management_mongo'] = db
    from cwl_web import change_history
    app.router.add_routes(operations.routes + change_history.routes)
    async def discord(method, path):
        assert method == 'GET'
        if path.endswith('/members/123'):
            return {'roles': ['456'], 'user': {'id': '123'}}
        if path.endswith('/roles'):
            return [{'id': str(GUILD_ID), 'permissions': '0'},
                    {'id': '456', 'permissions': '8' if db.admin else '0'}]
        assert path == f'/guilds/{GUILD_ID}'
        return {'owner_id': '999'}
    app['server_management_discord'] = discord
    with app['store'].tx() as conn:
        with app['store'].local.tx() as local_db:
            local_db.execute('INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) VALUES (?,?,?,?,?,?)',
                (hashlib.sha256(b'fixture-token').hexdigest(), '123', 'Fixture', 0, 'fixture-csrf', int(time.time()) + 900))
        conn.execute('INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)', ('123', 'fixture', '["fwa"]'))
    headers = {'Cookie': 'cwl_session=fixture-token', 'X-CSRF-Token': 'fixture-csrf'}
    try:
        async with TestClient(TestServer(app)) as client:
            yield db, client, headers
    finally:
        await app['store'].close_writer()


URL = '/api/cwl/manage/operations/fwa_points/settings'


@pytest.mark.parametrize('admin', [False, True])
def test_real_dashboard_grant_and_fresh_admin_gate_only_the_switch(tmp_path, admin):
    async def scenario():
        async with route_fixture(tmp_path, admin=admin) as (db, client, headers):
            read = await client.get(URL, headers=headers)
            assert read.status == 200
            document = await read.json()
            assert ('auto_post' in {item['key'] for item in document['fields']}) is admin
            for values in ({'auto_post': True}, {'auto_post': False}, {'auto_post': True, 'watch_list': '#P2Y Updated'}):
                before = deepcopy(db.fwa_points.rows)
                history_before = deepcopy(db.bot_config.rows)
                current = await (await client.get(URL, headers=headers)).json()
                result = await client.patch(URL, headers=headers, json={'revision': current['revision'], 'values': values})
                assert result.status == (200 if admin else 403)
                if not admin:
                    assert db.fwa_points.rows == before and db.bot_config.rows == history_before
            current = await (await client.get(URL, headers=headers)).json()
            result = await client.patch(URL, headers=headers, json={
                'revision': current['revision'], 'values': {'watch_list': '#P2Y Watch only'}})
            assert result.status == 200
            response = await result.json()
            assert ('auto_post' in {item['key'] for item in response['fields']}) is admin
            assert db.fwa_points.rows['config']['watch_list'] == [{'tag': 'P2Y', 'name': 'Watch only'}]
    asyncio.run(scenario())


@pytest.mark.parametrize('csrf', [None, 'invalid'])
def test_real_route_enforces_csrf_before_any_config_write(tmp_path, csrf):
    async def scenario():
        async with route_fixture(tmp_path) as (db, client, headers):
            read = await client.get(URL, headers=headers)
            document = await read.json()
            if csrf is None:
                headers.pop('X-CSRF-Token')
            else:
                headers['X-CSRF-Token'] = csrf
            result = await client.patch(URL, headers=headers, json={
                'revision': document['revision'], 'values': {'auto_post': True}})
            assert result.status == 403
            assert not db.fwa_points.writes
            assert len(db.bot_config.rows) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize('concurrent', [None, 'auto_post', 'watch_list'])
def test_existing_legacy_config_and_real_route_cas_after_initial_revision_check(tmp_path, concurrent):
    async def scenario():
        async with route_fixture(tmp_path, missing_fields=True) as (db, client, headers):
            read = await client.get(URL, headers=headers)
            document = await read.json()
            assert document['fields'][1]['value'] is False
            before = deepcopy(db.fwa_points.rows['config'])
            async def discord_change():
                if concurrent == 'auto_post':
                    await monitor.set_auto_post_enabled(db, True, expected_config=before)
                else:
                    await db.fwa_points.update_one({'_id': 'config'}, {'$set': {
                        'watch_list': [{'tag': 'P2Y', 'name': 'Discord'}]}})
            if concurrent:
                db.fwa_points.before_write = discord_change
            result = await client.patch(URL, headers=headers, json={
                'revision': document['revision'], 'values': {'auto_post': True, 'watch_list': '#P2Y Dashboard'}})
            assert result.status == (409 if concurrent else 200)
            row = db.fwa_points.rows['config']
            if concurrent == 'watch_list':
                assert row == {**before, 'watch_list': [{'tag': 'P2Y', 'name': 'Discord'}]}
            elif concurrent == 'auto_post':
                assert row == {**before, 'auto_post_enabled': True, 'auto_post_revision': 1}
            else:
                assert row == {**before, 'auto_post_enabled': True, 'auto_post_revision': 1,
                    'watch_list': [{'tag': 'P2Y', 'name': 'Dashboard'}]}
    asyncio.run(scenario())


def test_admin_without_dashboard_grant_is_denied_and_permission_is_fresh(tmp_path):
    async def scenario():
        async with route_fixture(tmp_path, granted=False) as (db, client, headers):
            assert (await client.get(URL, headers=headers)).status == 403
            assert (await client.patch(URL, headers=headers, json={'values': {'auto_post': True}})).status == 403
            assert not db.fwa_points.writes
        async with route_fixture(tmp_path / 'fresh') as (db, client, headers):
            document = await (await client.get(URL, headers=headers)).json()
            db.admin = False
            result = await client.patch(URL, headers=headers, json={'revision': document['revision'], 'values': {'auto_post': True}})
            assert result.status == 403 and not db.fwa_points.writes
            assert 'auto_post' not in {field['key'] for field in (await (await client.get(URL, headers=headers)).json())['fields']}
    run(scenario())


@pytest.mark.parametrize('side', ['before', 'after'])
def test_nonadmin_history_redaction_mixed_restore_denial_and_watch_restore(tmp_path, side):
    async def scenario():
        history_url = '/api/cwl/manage/history'
        restore_url = history_url + '/restore'
        query = {'target': URL}
        async with route_fixture(tmp_path) as (db, client, headers):
            initial = await (await client.get(URL, headers=headers)).json()
            assert (await client.patch(URL, headers=headers, json={'revision': initial['revision'],
                'values': {'auto_post': True, 'watch_list': '#P2Y Mixed'}})).status == 200
            mixed_entry = next(row for row in db.bot_config.rows.values() if row.get('kind') == 'dashboard_history')
            current = await (await client.get(URL, headers=headers)).json()
            assert (await client.patch(URL, headers=headers, json={'revision': current['revision'], 'values': {'auto_post': False}})).status == 200
            db.admin = False
            listing = await (await client.get(history_url, headers=headers, params=query)).json()
            assert len(listing['entries']) == 1  # Auto-post-only edit is omitted.
            assert 'auto_post' not in json.dumps(listing)
            current = await (await client.get(URL, headers=headers)).json()
            before = deepcopy(db.fwa_points.rows)
            history_before = deepcopy(db.bot_config.rows)
            result = await client.post(restore_url, headers=headers, params=query, json={
                'id': mixed_entry['_id'], 'side': side, 'revision': current['revision']})
            assert result.status == 403
            assert db.fwa_points.rows == before and db.bot_config.rows == history_before
            assert (await client.patch(URL, headers=headers, json={'revision': current['revision'], 'values': {'watch_list': '#P2Y Nonadmin'}})).status == 200
            watch_entry = next(row for row in reversed(list(db.bot_config.rows.values())) if row.get('kind') == 'dashboard_history')
            assert 'auto_post' not in watch_entry['before'] and 'auto_post' not in watch_entry['after']
            current = await (await client.get(URL, headers=headers)).json()
            restored = await client.post(restore_url, headers=headers, params=query, json={
                'id': watch_entry['_id'], 'side': 'before', 'revision': current['revision']})
            assert restored.status == 200
            assert 'auto_post' not in {field['key'] for field in (await restored.json())['fields']}
            assert db.fwa_points.rows['config']['watch_list'] == [{'tag': 'P2Y', 'name': 'Mixed'}]
            assert db.fwa_points.rows['config']['auto_post_enabled'] is False
    run(scenario())


@pytest.mark.parametrize('admin', [False, True])
@pytest.mark.parametrize('value', [False, True])
def test_absent_config_auto_post_always_rejects_without_history(tmp_path, admin, value):
    async def scenario():
        async with route_fixture(tmp_path, admin=admin, absent=True) as (db, client, headers):
            document = await (await client.get(URL, headers=headers)).json()
            for values in ({'auto_post': value}, {'auto_post': value, 'watch_list': '#P2Y New'}):
                result = await client.patch(URL, headers=headers, json={'revision': document['revision'], 'values': values})
                assert result.status == (409 if admin else 403)
                assert db.fwa_points.rows == {} and not db.fwa_points.writes
                assert not any(row.get('kind') == 'dashboard_history' for row in db.bot_config.rows.values())
    run(scenario())


@pytest.mark.parametrize('creator', [None, 'minimal', 'populated', 'duplicate'])
def test_absent_config_watch_only_upsert_preserves_concurrent_creator(tmp_path, creator):
    async def scenario():
        from pymongo.errors import DuplicateKeyError
        async with route_fixture(tmp_path, admin=False, absent=True) as (db, client, headers):
            document = await (await client.get(URL, headers=headers)).json()
            concurrent_row = {'_id': 'config'}
            if creator == 'populated':
                concurrent_row.update(watch_list=[{'tag': 'P2Y', 'name': 'Discord'}], auto_post_revision=7, auto_post_enabled=True)
            async def concurrent_create():
                db.fwa_points.rows['config'] = deepcopy(concurrent_row)
                if creator == 'duplicate':
                    raise DuplicateKeyError('fixture creator race')
            if creator:
                db.fwa_points.before_write = concurrent_create
            result = await client.patch(URL, headers=headers, json={
                'revision': document['revision'], 'values': {'watch_list': '#P2Y Dashboard'}})
            assert result.status == (409 if creator else 200)
            if creator:
                assert db.fwa_points.rows['config'] == concurrent_row
                assert all(row.get('status') != 'saved' for row in db.bot_config.rows.values())
            else:
                assert db.fwa_points.rows['config'] == {'_id': 'config', 'watch_list': [{'tag': 'P2Y', 'name': 'Dashboard'}]}
            assert db.fwa_points.writes[0][1] == {'$setOnInsert': {'watch_list': [{'tag': 'P2Y', 'name': 'Dashboard'}]}}
    run(scenario())
