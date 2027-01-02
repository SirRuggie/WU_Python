"""Completed CWL evidence survives an expected group 404 without hiding outages."""
import asyncio
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import AsyncMock, patch

from cwl_web.providers import ProviderUnavailable
import test_cwl_web_participation_sync as sync_fixtures


class October(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 20, tzinfo=timezone.utc)


class CapturedOctober(October):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 19, tzinfo=timezone.utc)


class September(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 9, 20, tzinfo=timezone.utc)


class FinalGroupTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = sync_fixtures.SyncTests.asyncSetUp
    asyncTearDown = sync_fixtures.SyncTests.asyncTearDown
    auth = sync_fixtures.SyncTests.auth
    call = sync_fixtures.SyncTests.call
    revision = sync_fixtures.SyncTests.revision
    signup = sync_fixtures.SyncTests.signup
    base = sync_fixtures.SyncTests.base
    setup_published = sync_fixtures.SyncTests.setup_published
    set_group = sync_fixtures.SyncTests.set_group
    set_war = sync_fixtures.SyncTests.set_war
    save_complete_main_details = sync_fixtures.SyncTests.save_complete_main_details
    sync = sync_fixtures.SyncTests.sync
    account = sync_fixtures.SyncTests.account

    async def prepare(self, pool='main'):
        await self.setup_published()
        if pool == 'lazy':
            with self.app['store'].tx() as db:
                db.execute("UPDATE signups SET pool='lazy' WHERE season_id=?", (self.sid,))
                db.execute("UPDATE lineup_rules SET pool='lazy' WHERE season_id=? AND tag='#C2Y'", (self.sid,))
        self.set_group([['#Y2Y'], ['#Y2Q']])
        self.set_war('#Y2Y')
        self.set_war('#Y2Q', clan_side='opponent', attacks=(2,))
        with patch('cwl_web.participation_sync.datetime', CapturedOctober):
            self.assertEqual((await self.sync()).status, 200)
        if pool == 'main':
            self.save_complete_main_details(['#Y2Y', '#Y2Q'])
        self.league.group_calls.clear()
        self.league.war_calls.clear()

    def evidence(self):
        tables = ('participation_group_observations', 'participation_war_observations',
                  'participation_war_fetches', 'bonus_allowance_wars',
                  'bonus_main_war_details', 'participation_records')
        with self.app['store'].read() as db:
            saved = {name: [tuple(row) for row in db.execute(f'SELECT * FROM {name} ORDER BY rowid')]
                     for name in tables}
            source = [dict(row) for row in db.execute(
                'SELECT * FROM participation_source_results ORDER BY rowid')]
        return saved, [{key: value for key, value in row.items() if key != 'warning'}
                       for row in source]

    async def refresh_error(self, error, clock=October):
        with patch.object(self.providers, 'league_group', AsyncMock(side_effect=error)):
            with patch('cwl_web.participation_sync.datetime', clock):
                response = await self.sync()
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        with patch('cwl_web.participation_display.datetime', clock), \
                patch('cwl_web.participation_sync.datetime', clock):
            row, data = await self.account()
        return row, data, result

    @staticmethod
    def unavailable(status=404):
        error = ProviderUnavailable('Synthetic group unavailable')
        if status is not None:
            error.status_code = status
        return error

    async def test_completed_main_and_lazy_group_404_preserves_saved_evidence(self):
        for pool in ('main', 'lazy'):
            with self.subTest(pool=pool):
                if pool == 'main':
                    await self.prepare()
                else:
                    with self.app['store'].tx() as db:
                        db.execute("UPDATE signups SET pool='lazy' WHERE season_id=?", (self.sid,))
                        db.execute("UPDATE lineup_rules SET pool='lazy' WHERE season_id=? AND tag='#C2Y'", (self.sid,))
                        # A preceding normal capture binds the changed assignment.
                    self.assertEqual((await self.sync()).status, 200)
                    self.league.war_calls.clear()
                before = self.evidence()
                row, data, result = await self.refresh_error(self.unavailable())
                self.assertEqual(result['failures'], [])
                self.assertEqual(data['sync']['status'], 'complete')
                self.assertIsNone(data['sync']['warning'])
                self.assertIn(row['source_status'], ('complete', 'stale'))
                self.assertEqual(row['source_warning'], 'Final results saved')
                self.assertEqual(row['display_status']['label'], 'Final results saved')
                self.assertEqual(row['display_status']['code'], 'complete')
                self.assertIsNone(row['display_status']['warning'])
                self.assertFalse(row['display_status']['failed_clan'])
                self.assertNotIn('last_check_failed', row['display_status'])
                self.assertEqual(self.evidence(), before)
                self.assertEqual(self.league.war_calls, [])

    async def test_missing_war_does_not_finalize(self):
        await self.prepare()
        with self.app['store'].tx() as db:
            db.execute("DELETE FROM participation_war_observations WHERE war_tag='#Y2Q'")
        row, _, result = await self.refresh_error(self.unavailable())
        self.assertTrue(result['failures'])
        self.assertNotEqual(row['display_status']['label'], 'Final results saved')
        self.assertTrue(row['display_status']['failed_clan'])

    async def test_non_ended_duplicate_round_and_wrong_cycle_do_not_finalize(self):
        for update, values in (
            ("state=?", ('WAR',)),
            ("war_tags_json=?", (json.dumps([['#Y2Y'], ['#Y2Y']]),)),
            ("season=?", ('2026-09',)),
        ):
            with self.subTest(update=update):
                if not hasattr(self, 'league'):
                    await self.prepare()
                with self.app['store'].tx() as db:
                    db.execute(f'UPDATE participation_group_observations SET {update}', values)
                row, _, result = await self.refresh_error(self.unavailable())
                self.assertTrue(result['failures'])
                self.assertNotEqual(row['display_status']['label'], 'Final results saved')
                self.set_group([['#Y2Y'], ['#Y2Q']])
                self.assertEqual((await self.sync()).status, 200)

    async def test_other_errors_still_warn_after_prior_final_status(self):
        await self.prepare()
        for error in (self.unavailable(403), self.unavailable(429), self.unavailable(503),
                      self.unavailable(None), asyncio.TimeoutError(), ValueError('bad response')):
            with self.subTest(error=type(error).__name__, code=getattr(error, 'status_code', None)):
                row, _, result = await self.refresh_error(self.unavailable())
                self.assertEqual(row['display_status']['label'], 'Final results saved')
                row, _, result = await self.refresh_error(error)
                self.assertTrue(result['failures'])
                self.assertTrue(row['display_status']['failed_clan'])
                self.assertNotEqual(row['display_status']['label'], 'Final results saved')

    async def test_non_404_no_group_and_upcoming_keep_existing_behavior(self):
        await self.prepare()
        with patch.object(self.providers, 'league_group', AsyncMock(return_value={
                'state': 'NOT_IN_WAR', 'clans': [], 'rounds': []})):
            response = await self.sync()
        self.assertEqual(response.status, 200)
        self.assertTrue((await response.json())['failures'])
        row, _, result = await self.refresh_error(self.unavailable(), September)
        self.assertTrue(result['failures'])
        self.assertNotEqual(row['display_status']['label'], 'Final results saved')

    async def test_no_new_source_result_is_created_to_signal_final(self):
        await self.prepare()
        with self.app['store'].tx() as db:
            db.execute('DELETE FROM participation_source_results WHERE season_id=?', (self.sid,))
        before = self.evidence()
        row, _, result = await self.refresh_error(self.unavailable())
        self.assertEqual(result['failures'], [])
        self.assertEqual(self.evidence(), before)
        self.assertNotEqual(row['display_status']['label'], 'Final results saved')

    async def test_final_clan_does_not_borrow_another_clans_failure(self):
        await self.prepare()
        await self.signup('main', '#Q2Y')
        response = await self.call('POST', '/clans', self.owner, json={'tag': '#J2Y'})
        self.assertEqual(response.status, 201)
        response = await self.call('PATCH', f'/seasons/{self.sid}/roster/%23Q2Y', self.owner,
            json={'revision': await self.revision(), 'assigned_clan_tag': '#J2Y', 'kept': True})
        self.assertEqual(response.status, 200)
        self.league.groups['#J2Y'] = {
            'tag': '#J2Y', 'season': '2026-10', 'state': 'ENDED',
            'rounds': [{'war_tags': ['#Y2Y']}, {'war_tags': ['#Y2Q']}],
            'clans': [{'tag': '#J2Y', 'members': [{'tag': '#Q2Y'}]}],
        }
        with patch('cwl_web.participation_sync.datetime', CapturedOctober):
            self.assertEqual((await self.sync()).status, 200)
        async def fetch(tag):
            raise self.unavailable(404 if tag == '#C2Y' else 503)
        with patch.object(self.providers, 'league_group', fetch):
            with patch('cwl_web.participation_sync.datetime', October):
                response = await self.sync()
        self.assertEqual(response.status, 200)
        result = await response.json()
        self.assertEqual({item['clan_tag'] for item in result['failures']}, {'#J2Y'})
        with patch('cwl_web.participation_display.datetime', October), \
                patch('cwl_web.participation_sync.datetime', October):
            _, data = await self.account()
        rows = {row['tag']: row for row in data['accounts']}
        self.assertEqual(rows['#P2Y']['display_status']['label'], 'Final results saved')
        self.assertFalse(rows['#P2Y']['display_status']['failed_clan'])
        self.assertNotIn('last_check_failed', rows['#P2Y']['display_status'])
        self.assertTrue(rows['#Q2Y']['display_status']['failed_clan'])

    async def test_malformed_and_incomplete_saved_members_are_never_final(self):
        await self.prepare()
        with self.app['store'].read() as db:
            original = db.execute(
                "SELECT attacks_json FROM participation_war_observations WHERE clan_tag='#C2Y' AND war_tag='#Y2Y'"
            ).fetchone()['attacks_json']
        for malformed in (
            '[', '[]', json.dumps({'#P2Y': 'invalid member'}),
            json.dumps({'#P2Y': {'attacks': True, 'stars': 3}}),
            json.dumps({'#P2Y': {'attacks': 1, 'stars': 4}}),
            json.dumps({'#P2Y': {'attacks': None, 'stars': None}}),
        ):
            with self.subTest(malformed=malformed):
                with self.app['store'].tx() as db:
                    db.execute(
                        "UPDATE participation_war_observations SET attacks_json=? WHERE clan_tag='#C2Y' AND war_tag='#Y2Y'",
                        (original,),
                    )
                with patch('cwl_web.participation_sync.datetime', CapturedOctober):
                    self.assertEqual((await self.sync()).status, 200)
                row, _, result = await self.refresh_error(self.unavailable())
                self.assertEqual(row['display_status']['label'], 'Final results saved')
                with self.app['store'].tx() as db:
                    db.execute(
                        "UPDATE participation_war_observations SET attacks_json=? WHERE clan_tag='#C2Y' AND war_tag='#Y2Y'",
                        (malformed,),
                    )
                with patch('cwl_web.participation_display.datetime', October):
                    before, _ = await self.account()
                self.assertNotEqual(before['display_status']['label'], 'Final results saved')
                row, _, result = await self.refresh_error(self.unavailable())
                self.assertTrue(result['failures'])
                self.assertNotEqual(row['display_status']['label'], 'Final results saved')
                self.assertTrue(row['display_status']['failed_clan'])
                with self.app['store'].read() as db:
                    self.assertEqual(db.execute(
                        "SELECT attacks_json FROM participation_war_observations WHERE clan_tag='#C2Y' AND war_tag='#Y2Y'"
                    ).fetchone()['attacks_json'], malformed)


    async def test_final_marker_cannot_outlive_its_saved_group_month(self):
        await self.prepare()
        row, _, _ = await self.refresh_error(self.unavailable())
        self.assertEqual(row['display_status']['label'], 'Final results saved')
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_group_observations SET season='2026-09'")
        with patch('cwl_web.participation_display.datetime', October):
            row, _ = await self.account()
        self.assertNotEqual(row['display_status']['label'], 'Final results saved')
        self.assertTrue(row['display_status']['failed_clan'])
        row, _, result = await self.refresh_error(self.unavailable())
        self.assertTrue(result['failures'])
        self.assertNotEqual(row['display_status']['label'], 'Final results saved')
