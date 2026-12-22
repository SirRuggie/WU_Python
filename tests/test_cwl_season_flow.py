"""Season carry-forward and signup concurrency contracts, isolated SQLite only."""
import hashlib
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from aiohttp.test_utils import TestClient, TestServer
from cwl_web import create_app
from tests.test_cwl_web_roster import Providers


class SeasonFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(db_path=str(Path(self.tmp.name) / 'fixture.sqlite'), providers=Providers(), secure_cookies=False)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        raw, csrf = secrets.token_hex(24), secrets.token_hex(24)
        with self.app['store'].local.tx() as db:
            db.execute('INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) VALUES (?,?,?,?,?,?)',
                       (hashlib.sha256(raw.encode()).hexdigest(), '505227988229554179', 'owner', 0, csrf, int(time.time()) + 900))
        self.headers = {'Cookie': 'cwl_session=' + raw, 'X-CSRF-Token': csrf}

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def call(self, method, path, body):
        return await self.client.request(method, '/api/cwl' + path, headers=self.headers, json=body)

    async def create(self, label='First season'):
        return await self.call('POST', '/seasons', {'label': label, 'signup_open': False})

    async def seed(self):
        sid = (await (await self.create()).json())['id']
        with self.app['store'].tx() as db:
            for value, archived in [('#P2Y', 0), ('#Q2Y', 1)]:
                db.execute('INSERT INTO clans(tag,name,archived) VALUES (?,?,?)', (value, value, archived))
                db.execute('INSERT INTO lineup(season_id,tag) VALUES (?,?)', (sid, value))
                db.execute('INSERT INTO lineup_rules(season_id,tag,pool,capacity,min_weight,max_weight,lower_league) VALUES (?,?,?,15,150000,180000,1)', (sid, value, 'main'))
            db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES (?,'#P2Y','100','main',0,'Player',18)", (sid,))
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept,manual_weight) VALUES (?,'#P2Y','#P2Y',1,170000)", (sid,))
        return sid

    async def test_first_season_has_no_copied_clans(self):
        response = await self.create()
        self.assertEqual(response.status, 201)
        self.assertEqual((await response.json())['copied_clan_count'], 0)

    async def test_rules_copied_archived_skipped_and_roster_empty(self):
        sid = await self.seed()
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO seasons(label) VALUES ('Newer empty season')")
        response = await self.create('Next season')
        self.assertEqual(response.status, 201)
        data = await response.json()
        self.assertEqual(data['copied_clan_count'], 1)
        store = self.app['store']
        rules = store.rows('SELECT * FROM lineup_rules WHERE season_id=?', (data['id'],))
        self.assertEqual(len(rules), 1)
        self.assertEqual([rules[0][k] for k in ['tag', 'pool', 'capacity', 'min_weight', 'max_weight', 'lower_league']], ['#P2Y', 'main', 15, 150000, 180000, None])
        self.assertEqual(store.rows('SELECT lower_league FROM lineup_rules WHERE season_id=? AND tag=?', (sid, '#P2Y'))[0]['lower_league'], 1)
        for table in ['signups', 'roster_entries', 'roster_publications', 'roster_meta']:
            self.assertEqual(store.rows(f'SELECT * FROM {table} WHERE season_id=?', (data['id'],)), [])

    async def test_copy_failure_rolls_back_season_and_lineup(self):
        await self.seed()
        store = self.app['store']
        before = {table: store.rows(f'SELECT * FROM {table}') for table in ['seasons', 'lineup', 'lineup_rules']}
        with store.tx() as db:
            db.execute("CREATE TRIGGER fail_copy BEFORE INSERT ON lineup_rules WHEN NEW.season_id > 1 BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
        with self.assertLogs('cwl.seasons', level='ERROR') as captured:
            response = await self.create('Must roll back')
        self.assertIn('IntegrityError', captured.output[0])
        self.assertIn('fixture failure', captured.output[0])
        self.assertEqual(response.status, 500)
        self.assertIn("Could not copy hosting clans; nothing was created.", await response.text())
        self.assertEqual(before, {table: store.rows(f'SELECT * FROM {table}') for table in before})

    async def test_signup_guard_mismatch_is_409_without_any_write(self):
        sid = (await (await self.create()).json())['id']
        store = self.app['store']
        before = {table: store.rows(f'SELECT * FROM {table}') for table in ['seasons', 'roster_meta', 'roster_audit']}
        response = await self.call('PATCH', f'/seasons/{sid}', {'signup_open': True, 'expected_signup_open': True, 'label': 'Must not change'})
        self.assertEqual(response.status, 409)
        self.assertIn('Signups were changed by someone else. Refresh and try again.', await response.text())
        self.assertEqual(before, {table: store.rows(f'SELECT * FROM {table}') for table in before})

    async def test_signup_guard_matches_and_legacy_calls_still_work(self):
        sid = (await (await self.create()).json())['id']
        for body in [{'signup_open': True, 'expected_signup_open': False}, {'signup_open': False, 'expected_signup_open': True}, {'signup_open': True}]:
            response = await self.call('PATCH', f'/seasons/{sid}', body)
            self.assertEqual(response.status, 200)
            self.assertEqual((await response.json())['signup_open'], body['signup_open'])

    async def test_signup_guard_rejects_non_bool(self):
        sid = (await (await self.create()).json())['id']
        for value in [0, 1, None, 'false', [], {}]:
            response = await self.call('PATCH', f'/seasons/{sid}', {'signup_open': True, 'expected_signup_open': value})
            self.assertEqual(response.status, 400)

    async def test_label_status_only_unchanged(self):
        sid = (await (await self.create()).json())['id']
        response = await self.call('PATCH', f'/seasons/{sid}', {'label': 'Renamed season', 'status': 'archived'})
        self.assertEqual(response.status, 200)
        row = await response.json()
        self.assertEqual((row['label'], row['status'], row['signup_open']), ('Renamed season', 'archived', False))

    async def test_clan_lookup_has_no_database_writes(self):
        from unittest.mock import AsyncMock
        provider = self.app['providers']
        provider.clan = AsyncMock(return_value={'tag': '#P2Y', 'name': 'Preview clan', 'extra': 'not returned'})
        with self.app['store'].tx() as db:
            before = list(db.iterdump())
        response = await self.call('GET', '/clans/lookup?tag=%23P2Y', None)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {'tag': '#P2Y', 'name': 'Preview clan'})
        provider.clan.assert_awaited_once_with('#P2Y')
        with self.app['store'].tx() as db:
            self.assertEqual(before, list(db.iterdump()))

    async def test_clan_lookup_invalid_not_found_unavailable_and_unauthorized(self):
        from unittest.mock import AsyncMock
        from cwl_web.providers import ProviderUnavailable
        response = await self.call('GET', '/clans/lookup?tag=invalid', None)
        self.assertEqual(response.status, 400)
        error = ProviderUnavailable('Missing')
        error.status_code = 404
        self.app['providers'].clan = AsyncMock(side_effect=error)
        response = await self.call('GET', '/clans/lookup?tag=%23P2Y', None)
        self.assertEqual(response.status, 404)
        self.app['providers'].clan = AsyncMock(side_effect=ProviderUnavailable('Outage'))
        response = await self.call('GET', '/clans/lookup?tag=%23P2Y', None)
        self.assertEqual(response.status, 503)
        self.client.session.cookie_jar.clear()
        response = await self.client.get('/api/cwl/clans/lookup?tag=%23P2Y')
        self.assertEqual(response.status, 401)

    async def test_duplicate_season_remains_409(self):
        await self.create()
        response = await self.create()
        self.assertEqual(response.status, 409)
        self.assertIn('Season already exists', await response.text())

    async def test_lookup_requires_settings_permission_like_add(self):
        from unittest.mock import AsyncMock
        provider = self.app['providers']
        provider.clan = AsyncMock(return_value={'tag': '#P2Y', 'name': 'Preview'})
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)',
                       ('200', '505227988229554179', '["cwl_roster"]'))
            with self.app['store'].local.tx() as local_db:
                local_db.execute("UPDATE sessions SET user_id='200'")
        response = await self.call('GET', '/clans/lookup?tag=%23P2Y', None)
        self.assertEqual(response.status, 403)
        provider.clan.assert_not_awaited()

    async def test_lookup_allows_settings_staff(self):
        from unittest.mock import AsyncMock
        self.app['providers'].clan = AsyncMock(return_value={'tag': '#P2Y', 'name': 'Preview'})
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)',
                       ('200', '505227988229554179', '["cwl_settings"]'))
            with self.app['store'].local.tx() as local_db:
                local_db.execute("UPDATE sessions SET user_id='200'")
        response = await self.call('GET', '/clans/lookup?tag=%23P2Y', None)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {'tag': '#P2Y', 'name': 'Preview'})

    def capture_row(self, season_id):
        with self.app['store'].tx() as db:
            row = db.execute(
                'SELECT * FROM participation_sync_settings WHERE season_id=?',
                (season_id,),
            ).fetchone()
            return dict(row) if row else None

    def seed_capture(self, season_id, enabled=1):
        with self.app['store'].tx() as db:
            db.execute(
                'INSERT INTO participation_sync_settings('
                'season_id,cycle,enabled,status,warning,last_checked_at,last_success_at,'
                'updated_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                (season_id, '2027-01', enabled, 'success', 'Old warning',
                 '2027-01-02T00:00:00+00:00', '2027-01-01T00:00:00+00:00',
                 'prior-staff', '2027-01-02T00:00:00+00:00'),
            )

    def capture_view(self, season_id):
        from cwl_web.participation_sync import settings_view
        with self.app['store'].tx() as db:
            return settings_view(db, season_id)

    async def test_capture_on_carries_into_new_month_with_fresh_metadata(self):
        from datetime import datetime, timezone
        source = await self.seed()
        self.seed_capture(source)
        started = datetime.now(timezone.utc)
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        season_id = (await response.json())['id']
        row = self.capture_row(season_id)
        self.assertEqual(
            {key: row[key] for key in row if key != 'updated_at'},
            {'season_id': season_id, 'cycle': '2027-02', 'enabled': 1,
             'status': 'never', 'warning': None, 'last_checked_at': None,
             'last_success_at': None, 'updated_by': '505227988229554179'},
        )
        self.assertGreaterEqual(datetime.fromisoformat(row['updated_at']), started)
        self.assertLessEqual(datetime.fromisoformat(row['updated_at']), datetime.now(timezone.utc))
        view = self.capture_view(season_id)
        self.assertTrue(view['enabled'])
        self.assertEqual(view['cycle'], '2027-02')

    async def test_capture_off_carries_forward_as_no_saved_row(self):
        source = await self.seed()
        self.seed_capture(source, enabled=0)
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        season_id = (await response.json())['id']
        self.assertIsNone(self.capture_row(season_id))
        self.assertFalse(self.capture_view(season_id)['enabled'])

    async def test_capture_missing_source_setting_does_not_create_row(self):
        await self.seed()
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        season_id = (await response.json())['id']
        self.assertIsNone(self.capture_row(season_id))
        self.assertFalse(self.capture_view(season_id)['enabled'])

    async def test_capture_first_month_without_source_starts_off(self):
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        self.assertIsNone(self.capture_row((await response.json())['id']))

    async def test_capture_unparseable_label_creates_season_without_setting(self):
        source = await self.seed()
        self.seed_capture(source)
        response = await self.create('Trial season')
        self.assertEqual(response.status, 201)
        self.assertIsNone(self.capture_row((await response.json())['id']))

    async def test_capture_history_source_is_ignored(self):
        source = await self.seed()
        self.seed_capture(source)
        with self.app['store'].tx() as db:
            history_id = db.execute(
                "INSERT INTO seasons(label,history_only) VALUES ('History month',1)"
            ).lastrowid
            db.execute('INSERT INTO lineup(season_id,tag) VALUES (?,?)', (history_id, '#P2Y'))
        self.seed_capture(history_id, enabled=0)
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        self.assertEqual(self.capture_row((await response.json())['id'])['enabled'], 1)

    async def test_capture_uses_newest_empty_season_on_while_hosting_clans_use_older_source(self):
        source = await self.seed()
        self.seed_capture(source, enabled=0)
        with self.app['store'].tx() as db:
            empty_id = db.execute("INSERT INTO seasons(label) VALUES ('January 2027')").lastrowid
        self.seed_capture(empty_id, enabled=1)
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        result = await response.json()
        self.assertEqual(result['copied_clan_count'], 1)
        self.assertEqual(self.capture_row(result['id'])['cycle'], '2027-02')
        self.assertEqual(self.capture_row(result['id'])['enabled'], 1)
        copied = self.app['store'].rows('SELECT tag FROM lineup WHERE season_id=?', (result['id'],))
        self.assertEqual([row['tag'] for row in copied], ['#P2Y'])

    async def test_capture_newest_empty_season_off_overrides_older_on(self):
        source = await self.seed()
        self.seed_capture(source, enabled=1)
        with self.app['store'].tx() as db:
            empty_id = db.execute("INSERT INTO seasons(label) VALUES ('January 2027')").lastrowid
        self.seed_capture(empty_id, enabled=0)
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        result = await response.json()
        self.assertIsNone(self.capture_row(result['id']))
        self.assertEqual(result['copied_clan_count'], 1)
        copied = self.app['store'].rows('SELECT tag FROM lineup WHERE season_id=?', (result['id'],))
        self.assertEqual([row['tag'] for row in copied], ['#P2Y'])

    async def test_capture_existing_rows_and_protected_fixture_counts_preserved(self):
        source = await self.seed()
        self.seed_capture(source)
        store = self.app['store']
        protected = ['signups', 'roster_entries', 'roster_meta', 'roster_publications']
        before = {table: store.rows(f'SELECT * FROM {table}') for table in protected}
        with store.tx() as db:
            capture_before = db.execute('SELECT * FROM participation_sync_settings ORDER BY season_id').fetchall()
            serialized_before = [tuple(row) for row in capture_before]
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        season_id = (await response.json())['id']
        self.assertEqual(before, {table: store.rows(f'SELECT * FROM {table}') for table in protected})
        with store.tx() as db:
            prior_rows = db.execute('SELECT * FROM participation_sync_settings WHERE season_id<>? ORDER BY season_id', (season_id,)).fetchall()
            self.assertEqual(serialized_before, [tuple(row) for row in prior_rows])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM participation_sync_settings').fetchone()[0], len(capture_before) + 1)

    async def test_capture_worker_query_selects_new_draft_and_skips_archived_source(self):
        source = await self.seed()
        self.seed_capture(source)
        with self.app['store'].tx() as db:
            db.execute("UPDATE seasons SET status='archived' WHERE id=?", (source,))
        response = await self.create('February 2027')
        self.assertEqual(response.status, 201)
        season_id = (await response.json())['id']
        with self.app['store'].tx() as db:
            selected = [row['season_id'] for row in db.execute(
                'SELECT s.season_id FROM participation_sync_settings s '
                'JOIN seasons x ON x.id=s.season_id '
                "WHERE s.enabled=1 AND x.status='draft'"
            )]
        self.assertEqual(selected, [season_id])

    async def test_capture_duplicate_label_writes_nothing(self):
        source = await self.seed()
        self.seed_capture(source)
        store = self.app['store']
        tables = ['seasons', 'lineup', 'lineup_rules', 'participation_sync_settings']
        before = {table: store.rows(f'SELECT * FROM {table}') for table in tables}
        response = await self.create('First season')
        self.assertEqual(response.status, 409)
        self.assertEqual(before, {table: store.rows(f'SELECT * FROM {table}') for table in tables})

    async def test_capture_insert_failure_rolls_back_whole_season_transaction(self):
        source = await self.seed()
        self.seed_capture(source)
        store = self.app['store']
        tables = ['seasons', 'lineup', 'lineup_rules', 'participation_sync_settings']
        before = {table: store.rows(f'SELECT * FROM {table}') for table in tables}
        with store.tx() as db:
            db.execute(
                'CREATE TRIGGER fail_capture BEFORE INSERT ON participation_sync_settings '
                "WHEN NEW.season_id > 1 BEGIN SELECT RAISE(ABORT, 'capture fixture failure'); END"
            )
        with self.assertLogs('cwl.seasons', level='ERROR'):
            response = await self.create('February 2027')
        self.assertEqual(response.status, 500)
        self.assertEqual(before, {table: store.rows(f'SELECT * FROM {table}') for table in tables})


    async def test_capture_cycle_year_boundaries_match_supported_month_contract(self):
        source = await self.seed()
        self.seed_capture(source)
        for index, (label, expected_cycle) in enumerate([
            ('January 2000', '2000-01'),
            ('December 2099', '2099-12'),
            ('February 1999', None),
            ('February 2100', None),
            ('February 0001', None),
        ]):
            with self.subTest(label=label):
                with self.app['store'].tx() as db:
                    enabled_source = db.execute(
                        'INSERT INTO seasons(label) VALUES (?)',
                        (f'Boundary source {index}',),
                    ).lastrowid
                self.seed_capture(enabled_source)
                response = await self.create(label)
                self.assertEqual(response.status, 201)
                season_id = (await response.json())['id']
                row = self.capture_row(season_id)
                if expected_cycle is None:
                    self.assertIsNone(row)
                else:
                    self.assertEqual(row['cycle'], expected_cycle)
                    self.assertTrue(self.capture_view(season_id)['enabled'])

    async def test_capture_malformed_formatted_month_does_not_create_setting(self):
        from unittest.mock import patch
        source = await self.seed()
        self.seed_capture(source)
        for index, malformed_cycle in enumerate(['2027-2', '2027-13', '27-02', 'invalid']):
            with self.subTest(cycle=malformed_cycle):
                with self.app['store'].tx() as db:
                    enabled_source = db.execute(
                        'INSERT INTO seasons(label) VALUES (?)',
                        (f'Formatter source {index}',),
                    ).lastrowid
                self.seed_capture(enabled_source)
                with patch('cwl_web.participation_sync.datetime') as clock:
                    clock.strptime.return_value.strftime.return_value = malformed_cycle
                    response = await self.create(f'Formatter fixture {index}')
                self.assertEqual(response.status, 201)
                self.assertIsNone(self.capture_row((await response.json())['id']))
