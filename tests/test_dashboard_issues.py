import asyncio
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cwl_web import create_app
from cwl_web.providers import FixtureProviders
from utils.dashboard_issues import IssueRepository


class Collection:
    def __init__(self):
        self.items = []
        self.fail = False

    async def update_one(self, query, update, **kwargs):
        if self.fail:
            raise RuntimeError('secret database detail')
        self.items = (self.items + update['$push']['items']['$each'])[-500:]

    async def find_one(self, query):
        if self.fail:
            raise RuntimeError('offline')
        return {'items': self.items}


class IssuesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.collection = Collection()
        self.app = create_app(db_path=str(Path(self.tmp.name)/'test.sqlite'), providers=FixtureProviders('100'), secure_cookies=False)
        self.app['server_management_mongo'] = SimpleNamespace(bot_config=self.collection)
        async def broken(request):
            raise RuntimeError('private token: dont-store-this')
        async def rejected(request):
            raise web.HTTPConflict(text='Please check your selection')
        async def index_broken(request):
            values = []
            return values[0]
        async def tuple_broken(request):
            values = ()
            return values[0]
        async def chained(request):
            body = await request.text()
            try:
                raise ValueError(request.query.get('code'))
            except ValueError as cause:
                raise RuntimeError(body) from cause
        async def contextual(request):
            body = await request.text()
            try:
                raise ValueError(request.query.get('code'))
            except ValueError:
                raise RuntimeError(body)
        class HostileError(Exception):
            def __str__(self):
                raise AssertionError('Exception string must not be evaluated')
        async def hostile(request):
            raise HostileError(await request.text())
        self.app.router.add_get('/api/cwl/test/{account}', broken)
        self.app.router.add_post('/api/cwl/reject', rejected)
        self.app.router.add_get('/api/cwl/index/{account}', index_broken)
        self.app.router.add_get('/api/cwl/tuple/{account}', tuple_broken)
        self.app.router.add_post('/api/cwl/chained/{account}', chained)
        self.app.router.add_post('/api/cwl/contextual/{account}', contextual)
        self.app.router.add_post('/api/cwl/hostile/{account}', hostile)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.owner = self.auth('505227988229554179')
        self.member = self.auth('100')

    def auth(self, uid):
        token = 'token'+uid
        with self.app['store'].local.tx() as db:
            db.execute('INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) VALUES (?,?,?,?,?,?)', (hashlib.sha256(token.encode()).hexdigest(),uid,uid,0,'csrf',int(time.time())+1000))
        return {'Cookie':'cwl_session='+token,'X-CSRF-Token':'csrf'}

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def test_sanitized_error_and_owner_only_history(self):
        response = await self.client.get('/api/cwl/test/PRIVATE?code=SECRET', headers=self.member)
        self.assertEqual(response.status,500)
        data = await response.json()
        self.assertEqual(data['issue_reference'],self.collection.items[0]['id'])
        self.assertEqual(self.collection.items[0]['action'],'/api/cwl/test/{account}')
        self.assertNotIn('SECRET',str(self.collection.items))
        self.assertNotIn('private token',str(self.collection.items)+str(data))
        self.assertEqual((await self.client.get('/api/cwl/issues', headers=self.member)).status,403)
        response = await self.client.get('/api/cwl/issues',headers=self.owner)
        self.assertEqual(len((await response.json())['items']),1)

    async def test_failed_mutation_preserves_status_and_reason(self):
        response = await self.client.post('/api/cwl/reject',headers=self.member)
        self.assertEqual(response.status,409)
        data = await response.json()
        self.assertEqual(data['error'],'Please check your selection')
        self.assertTrue(data['issue_reference'])

    async def test_browser_auth_csrf_allowlist_and_limit(self):
        url='/api/cwl/issues/browser'
        self.assertEqual((await self.client.post(url,json={'kind':'browser_error'})).status,401)
        self.assertEqual((await self.client.post(url,headers={'Cookie':self.member['Cookie']},json={'kind':'browser_error'})).status,403)
        self.assertEqual((await self.client.post(url,headers=self.member,json={'kind':'private text'})).status,400)
        response=await self.client.post(url,headers=self.member,json={'kind':'browser_error','message':'secret'})
        self.assertEqual(response.status,200)
        self.assertNotIn('secret',str(self.collection.items))
        self.assertEqual((await self.client.post(url,headers=self.member,json={'kind':'browser_error'})).status,429)

    async def test_storage_failure_does_not_mask_original_failure(self):
        self.collection.fail=True
        response=await self.client.get('/api/cwl/test/account',headers=self.member)
        self.assertEqual(response.status,500)
        self.assertTrue((await response.json())['issue_reference'])

    async def test_500_warning_has_reference_safe_index_message_and_frame_traceback(self):
        for route, message, frame in [('index', 'list index out of range', 'index_broken'),
                                      ('tuple', 'tuple index out of range', 'tuple_broken')]:
            with self.assertLogs('dashboard.issues', level='WARNING') as captured:
                response = await self.client.get(f'/api/cwl/{route}/PRIVATE_PATH?code=QUERY_SECRET', headers=self.member)
            self.assertEqual(response.status, 500)
            result = await response.json()
            warnings = '\n'.join(captured.output)
            traces = [record.getMessage() for record in captured.records if 'Traceback' in record.getMessage()]
            self.assertEqual(len(traces), 1)
            self.assertIn(result['issue_reference'], traces[0])
            self.assertIn(result['issue_reference'], warnings)
            self.assertIn('IndexError', warnings)
            self.assertIn(message, warnings)
            self.assertIn('Traceback', warnings)
            self.assertIn(frame, warnings)
            self.assertNotIn('PRIVATE_PATH', warnings)
            self.assertNotIn('QUERY_SECRET', warnings)
            self.assertNotIn('return values[0]', warnings)
            self.assertTrue(all(record.levelname == 'WARNING' for record in captured.records))

    async def test_500_warning_never_formats_secret_messages_chains_context_or_request_data(self):
        secret = 'unlabelled-private-payload-273'
        for route, kind in [('chained', 'RuntimeError'), ('contextual', 'RuntimeError'), ('hostile', 'HostileError')]:
            with self.assertLogs('dashboard.issues', level='WARNING') as captured:
                response = await self.client.post(f'/api/cwl/{route}/PRIVATE_PATH?code=CHAIN_SECRET',
                                                 data=secret, headers=self.member)
            self.assertEqual(response.status, 500)
            result = await response.json()
            warnings = '\n'.join(captured.output)
            traces = [record.getMessage() for record in captured.records if 'Traceback' in record.getMessage()]
            self.assertEqual(len(traces), 1)
            self.assertIn(result['issue_reference'], traces[0])
            self.assertIn(result['issue_reference'], warnings)
            self.assertIn(kind, warnings)
            self.assertIn('[redacted exception message]', warnings)
            self.assertIn('Traceback', warnings)
            self.assertNotIn(secret, warnings)
            self.assertNotIn('CHAIN_SECRET', warnings)
            self.assertNotIn('PRIVATE_PATH', warnings)
            self.assertNotIn('Exception string must not be evaluated', warnings)
            self.assertNotIn('raise RuntimeError(body)', warnings)
            self.assertNotIn('During handling of the above exception', warnings)
            self.assertNotIn('direct cause of the following exception', warnings)
            self.assertTrue(all(record.exc_info is None for record in captured.records))

    async def test_profiles_only_include_affected_members_and_strip_roles(self):
        uid = '123456789012345678'
        self.collection.items = [{'id': 'abc', 'at': time.time(), 'member': uid}]
        rows = [{'user': {'id': uid, 'username': 'tester', 'global_name': '<Tester>', 'avatar': 'abc'},
                 'roles': ['private-role']},
                {'user': {'id': '223456789012345678', 'username': 'unrelated'}}]
        with patch('cwl_web.manage_roles.searchable_members', new=AsyncMock(return_value=rows)) as lookup:
            response = await self.client.get('/api/cwl/issues', headers=self.member)
            self.assertEqual(response.status, 403)
            lookup.assert_not_awaited()
            response = await self.client.get('/api/cwl/issues', headers=self.owner)
        result = await response.json()
        self.assertEqual(set(result['members']), {uid})
        self.assertEqual(result['members'][uid]['display_name'], '<Tester>')
        self.assertIn('cdn.discordapp.com/avatars/', result['members'][uid]['avatar_url'])
        self.assertEqual(result['members'][uid]['role_ids'], [])
        self.assertTrue(result['profiles_available'])

    async def test_profile_outage_preserves_history_and_cancellation_propagates(self):
        from cwl_web.issues import issue_members
        self.collection.items = [{'id': 'abc', 'at': time.time(), 'member': '123456789012345678'}]
        with patch('cwl_web.manage_roles.searchable_members', new=AsyncMock(side_effect=TimeoutError())):
            response = await self.client.get('/api/cwl/issues', headers=self.owner)
        result = await response.json()
        self.assertEqual(response.status, 200)
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['members'], {})
        self.assertFalse(result['profiles_available'])
        with patch('cwl_web.manage_roles.searchable_members', new=AsyncMock(side_effect=asyncio.CancelledError())):
            with self.assertRaises(asyncio.CancelledError):
                await issue_members(None, self.collection.items)

    async def test_bounded_history_survives_new_repository(self):
        repo=IssueRepository(self.collection)
        for i in range(510):
            await repo.append({'id':str(i),'at':time.time()})
        items=await IssueRepository(self.collection).recent()
        self.assertEqual(len(items),500)
        self.assertEqual(items[0]['id'],'509')
        self.collection.items[0]['at']=0
        self.assertEqual(len(await repo.recent()),499)
