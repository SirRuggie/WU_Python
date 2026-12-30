"""398 decision editors use the existing guarded content and history paths."""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import web
from cwl_web import manage_content as content, change_history as history
from cwl_web import server_management
from test_cwl_web_manage_content import db


@pytest.mark.parametrize('kind,count', [('approval', 2), ('denial', 4)])
def test_decision_schema_preview_and_lifetime(kind, count):
    async def check():
        mongo = db()
        item = content.descriptor('decision--' + kind)
        assert item['permission'] == 'recruitment_staff_thread'
        loaded = await content.load(mongo, item)
        document = await content.editor_document(item, loaded, mongo=mongo)
        assert document['description'] == 'Changes apply to the next decision.'
        assert len(document['fields']) == count
        assert all(field['required'] for field in document['fields'])
        assert all(field['type'] == 'textarea' and field['key'].endswith('.body') and field['max_length'] for field in document['fields'])
        assert not document['publish_endpoint']
        assert [action['id'] for action in document['actions']] == ['reset']
        assert 'artwork' not in document['actions'][0]['description']
        preview = document['preview']
        assert len([node for node in preview if node['type'] == 'container']) == count
        assert '@Applicant' in json.dumps(preview)
        assert 'Your reason goes here.' in json.dumps(preview) or kind == 'approval'
        assert '/artwork/' in json.dumps(preview)
        assert not mongo.ticket_decision_templates.rows
        return mongo, item, document
    asyncio.run(check())


@pytest.mark.parametrize('kind', ['approval', 'denial'])
def test_decision_save_reset_restore_and_conflict(kind):
    async def check():
        mongo = db()
        @asynccontextmanager
        async def database(_request):
            yield mongo
        actor = AsyncMock(return_value={'user_id': '123'})
        target = content.API + '/manage/content/decision--' + kind
        item = content.descriptor('decision--' + kind)
        loaded = await content.load(mongo, item)
        field = content.schema(item, loaded)['fields'][0]['key']
        request = SimpleNamespace(match_info={'item': item['id']}, method='PATCH', path=target, json=AsyncMock(return_value={'revision':0,'values':{field:'Edited text @everyone <@123> <@&456>'}}))
        with patch.object(server_management, 'mongo', database), patch.object(server_management, 'require_manage', actor):
            saved = json.loads((await content.item_handler(request)).text)
            assert saved['revision'] == 1
            assert saved['fields'][0]['value'] == 'Edited text @everyone <@123> <@&456>'
            with pytest.raises(web.HTTPConflict):
                await content.item_handler(request)
            request.method = 'POST'
            request.match_info['action'] = 'reset'
            request.json = AsyncMock(return_value={'revision':1,'values':{}})
            reset = json.loads((await content.item_handler(request)).text)
            assert reset['revision'] == 2
            row = next(row for row in mongo.bot_config.rows.values() if row.get('action') == 'reset')
            restore = SimpleNamespace(query={'target': target},json=AsyncMock(return_value={'id':row['_id'],'side':'before','revision':2}),method='POST',path=content.API+'/history/restore')
            with patch.object(history,'mongo',database), patch.object(history,'require_manage',actor):
                restored = json.loads((await history.restore(restore)).text)
            assert restored['revision'] == 3
            assert restored['fields'][0]['value'] == saved['fields'][0]['value']
    asyncio.run(check())


@pytest.mark.parametrize('kind', ['approval', 'denial'])
def test_decision_permission_is_required_for_each_existing_route(kind):
    async def check():
        denied = AsyncMock(side_effect=web.HTTPForbidden())
        target = content.API + '/manage/content/decision--' + kind
        with patch.object(server_management,'require_manage',denied), patch.object(history,'require_manage',denied):
            for method, action in [('GET',None),('POST','preview'),('PATCH',None),('POST','reset')]:
                request=SimpleNamespace(method=method,path=target+('/'+action if action else ''),match_info={'item':'decision--'+kind, **({'action':action} if action else {})})
                with pytest.raises(web.HTTPForbidden): await content.item_handler(request)
            for handler in [history.listing, history.restore]:
                with pytest.raises(web.HTTPForbidden): await handler(SimpleNamespace(query={'target':target}))
            with pytest.raises(web.HTTPForbidden): await content.artwork(SimpleNamespace(match_info={'item':'decision--'+kind,'token':'unknown'}))
        assert all(call.args[1] == 'recruitment_staff_thread' for call in denied.await_args_list)
    asyncio.run(check())


@pytest.mark.parametrize('kind', ['approval', 'denial'])
@pytest.mark.parametrize('mode', ['preview', 'save'])
@pytest.mark.parametrize('invalid', ['', '   ', 4, 'x' * 1801], ids=['empty', 'whitespace', 'not-text', 'too-long'])
def test_decision_invalid_text_is_refused_before_any_write(kind, mode, invalid):
    async def check():
        mongo = db()

        @asynccontextmanager
        async def database(_request):
            yield mongo

        item = content.descriptor('decision--' + kind)
        loaded = await content.load(mongo, item)
        field = content.schema(item, loaded)['fields'][0]['key']
        target = content.API + '/manage/content/' + item['id']
        is_preview = mode == 'preview'
        request = SimpleNamespace(
            method='POST' if is_preview else 'PATCH',
            path=target + ('/preview' if is_preview else ''),
            match_info={'item': item['id']},
            json=AsyncMock(return_value={'revision': 0, 'values': {field: invalid}}),
        )
        with patch.object(server_management, 'mongo', database), patch.object(
            server_management, 'require_manage', AsyncMock(return_value={'user_id': '123'})
        ):
            with pytest.raises(web.HTTPBadRequest):
                await content.item_handler(request)
        assert not mongo.ticket_decision_templates.rows
        assert not mongo.bot_config.rows

    asyncio.run(check())


@pytest.mark.parametrize('kind', ['approval', 'denial'])
def test_decision_bson_revision_supports_preview_save_reset_and_restore(kind):
    from bson.int64 import Int64
    from utils import ticket_decision_content as decisions

    async def check():
        mongo = db()
        await decisions.save(mongo, content.GUILD_ID, kind, decisions.defaults(kind), 123)
        row = next(iter(mongo.ticket_decision_templates.rows.values()))

        @asynccontextmanager
        async def database(_request):
            yield mongo

        actor = AsyncMock(return_value={'user_id': '123'})
        item = content.descriptor('decision--' + kind)
        target = content.API + '/manage/content/' + item['id']
        field = content.schema(item, await content.load(mongo, item))['fields'][0]['key']

        async def send(method, revision, values=None, action=None):
            row['revision'] = Int64(row['revision'])
            request = SimpleNamespace(
                method=method,
                path=target + ('/' + action if action else ''),
                match_info={'item': item['id'], **({'action': action} if action == 'reset' else {})},
                json=AsyncMock(return_value={'revision': revision, 'values': values or {}}),
            )
            return json.loads((await content.item_handler(request)).text)

        with patch.object(server_management, 'mongo', database), patch.object(
            server_management, 'require_manage', actor
        ), patch.object(history, 'mongo', database), patch.object(history, 'require_manage', actor):
            preview = await send('POST', 1, {field: 'Unsaved preview'}, 'preview')
            assert preview['revision'] == 1
            assert row['revision'] == 1
            assert not mongo.bot_config.rows
            saved = await send('PATCH', 1, {field: 'Saved BSON revision words'})
            assert saved['revision'] == 2
            reset = await send('POST', 2, action='reset')
            assert reset['revision'] == 3
            event = next(event for event in mongo.bot_config.rows.values() if event.get('action') == 'reset')
            row['revision'] = Int64(3)
            restore = SimpleNamespace(
                query={'target': target},
                json=AsyncMock(return_value={'id': event['_id'], 'side': 'before', 'revision': 3}),
                method='POST', path=content.API + '/history/restore',
            )
            restored = json.loads((await history.restore(restore)).text)
            assert restored['revision'] == 4
            assert restored['fields'][0]['value'] == 'Saved BSON revision words'

    asyncio.run(check())


@pytest.mark.parametrize('kind', ['approval', 'denial'])
@pytest.mark.parametrize('revision', [True, 1.0, '1', None, 0])
def test_decision_bson_revision_still_refuses_wrong_json_revision(kind, revision):
    from bson.int64 import Int64
    from utils import ticket_decision_content as decisions

    loaded = decisions.defaults(kind)
    loaded['revision'] = Int64(1)
    with pytest.raises(web.HTTPConflict):
        content.candidate(content.descriptor('decision--' + kind), loaded, {
            'revision': revision, 'values': {},
        })
