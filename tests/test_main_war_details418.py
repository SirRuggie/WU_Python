"""Main-only detail capture and bounded normal refreshes use synthetic wars."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock, patch

from cwl_web.providers import ProviderUnavailable
from cwl_web.store import Store
import test_main_bonus_capture355 as capture_fixtures
from test_main_bonus_capture355 import detailed_war, gapped_detailed_war
from utils.cwl_bonus_allowance import AllowanceStore, final_war_details
from utils.cwl_dashboard_state import encode


class MainDetailSyncTests(capture_fixtures.CaptureSyncTests):
    async def prepare_mixed(self):
        await self.setup_published()
        await self.signup('lazy', '#Q2Y')
        response = await self.call('POST', '/clans', self.owner, json={'tag': '#J2Y'})
        self.assertEqual(response.status, 201)
        response = await self.call('PATCH', f'/seasons/{self.sid}/roster/%23Q2Y', self.owner,
            json={'revision': await self.revision(), 'assigned_clan_tag': '#J2Y', 'kept': True})
        self.assertEqual(response.status, 200)
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES(?,'#J2Y','lazy') "
                       "ON CONFLICT(season_id,tag) DO UPDATE SET pool='lazy'", (self.sid,))
        self.set_group([['#Y2Y']])
        self.league.groups['#J2Y'] = {
            'tag': '#J2Y', 'season': '2026-10', 'state': 'ENDED',
            'rounds': [{'war_tags': ['#Y2Y']}],
            'clans': [{'tag': '#J2Y', 'members': [{'tag': '#Q2Y'}]}],
        }
        complete = detailed_war()
        complete['season'] = '2026-10'
        for side, player, defender in (('clan', '#P2Y', '#Q2Y'), ('opponent', '#Q2Y', '#P2Y')):
            complete[side]['members'][0]['tag'] = player
            complete[side]['members'][0]['attacks'][0]['defender_tag'] = defender
        partial = deepcopy(complete)
        partial['clan']['members'][0]['attacks'][0].pop('destruction_percentage')
        self.league.wars['#Y2Y'] = partial
        self.assertEqual((await self.sync()).status, 200)
        return complete

    def saved_mixed_results(self):
        with self.app['store'].read() as db:
            return {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]
                    for table in ('bonus_allowance_wars', 'participation_war_observations',
                                  'participation_war_fetches')}

    async def mixed_statistics(self):
        response = await self.call('GET', self.base, self.owner)
        self.assertEqual(response.status, 200)
        return {row['tag']: {key: row[key] for key in
                ('pool', 'source_attacks', 'source_stars', 'source_complete', 'attacks', 'stars')}
                for row in (await response.json())['accounts']}

    async def test_detail_only_retries_preserve_main_lazy_scores_and_observations(self):
        complete = await self.prepare_mixed()
        saved = self.saved_mixed_results()
        statistics = await self.mixed_statistics()
        protected = self.protected_counts()
        self.assertEqual(statistics['#Q2Y']['pool'], 'lazy')
        self.assertEqual((statistics['#Q2Y']['source_attacks'], statistics['#Q2Y']['source_stars']), (1, 3))
        for variant in ('partial', 'nonended', 'wrongside', 'wrongsize', 'complete'):
            with self.subTest(variant=variant):
                changed = deepcopy(complete)
                changed['clan']['stars'] = 1
                changed['opponent']['stars'] = 2
                changed['opponent']['members'][0]['attacks'][0]['stars'] = 1
                if variant == 'partial':
                    changed['opponent']['members'][0]['attacks'] = None
                elif variant == 'nonended':
                    changed['state'] = 'WAR'
                elif variant == 'wrongside':
                    changed['opponent']['tag'] = '#G2Y'
                elif variant == 'wrongsize':
                    changed = gapped_detailed_war()
                    changed['season'] = '2026-10'
                self.league.wars['#Y2Y'] = changed
                self.assertEqual((await self.sync()).status, 200)
                self.assertEqual(self.saved_mixed_results(), saved)
                self.assertEqual(await self.mixed_statistics(), statistics)
                self.assertEqual(self.protected_counts(), protected)
                self.assertEqual(self.counts(), (1, int(variant == 'complete')))
        self.assertEqual(len(self.league.war_calls), 6)
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(len(self.league.war_calls), 6)

    async def test_unscanned_host_keeps_normal_score_and_lazy_result_update(self):
        complete = await self.prepare_mixed()
        saved = self.saved_mixed_results()
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_war_fetches SET scanned_clans_json='[\"#C2Y\"]'")
        complete['opponent']['stars'] = 2
        complete['opponent']['members'][0]['attacks'][0]['stars'] = 1
        self.league.wars['#Y2Y'] = complete
        self.assertEqual((await self.sync()).status, 200)
        self.assertNotEqual(self.saved_mixed_results()['bonus_allowance_wars'], saved['bonus_allowance_wars'])
        self.assertNotEqual(self.saved_mixed_results()['participation_war_observations'],
                            saved['participation_war_observations'])
        statistics = await self.mixed_statistics()
        self.assertEqual((statistics['#Q2Y']['source_attacks'], statistics['#Q2Y']['source_stars']), (1, 1))

    async def test_untagged_detail_reply_keeps_requested_identity(self):
        complete = await self.prepare_mixed()
        saved = self.saved_mixed_results()
        complete['tag'] = '#G2Y'
        self.league.wars['#Y2Y'] = complete
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (1, 0))
        del complete['tag']
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.saved_mixed_results(), saved)

    async def prepare(self, *, main=True, partial=False):
        await self.setup_published()
        self.set_group([['#Y2Y']])
        self.league.wars['#Y2Y'] = {**detailed_war(), 'season': '2026-10'}
        self.league.wars['#Y2Y']['clan']['members'][0]['tag'] = '#P2Y'
        self.league.wars['#Y2Y']['opponent']['members'][0]['attacks'][0]['defender_tag'] = '#P2Y'
        if partial:
            self.league.wars['#Y2Y']['clan']['members'][0]['attacks'][0].pop('destruction_percentage')
        if not main:
            with self.app['store'].tx() as db:
                db.execute("UPDATE signups SET pool='lazy' WHERE season_id=?", (self.sid,))
                db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES(?,'#C2Y','lazy') "
                           "ON CONFLICT(season_id,tag) DO UPDATE SET pool='lazy'", (self.sid,))
        self.assertEqual((await self.sync()).status, 200)

    def counts(self):
        with self.app['store'].read() as db:
            return tuple(db.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                         for name in ('bonus_allowance_wars', 'bonus_main_war_details'))

    def protected_counts(self):
        with self.app['store'].read() as db:
            return {pool: dict(db.execute(
                'SELECT COUNT(*) signups,COUNT(r.assigned_clan_tag) assigned,'
                'COALESCE(SUM(r.kept),0) locks FROM signups s '
                'LEFT JOIN roster_entries r ON r.season_id=s.season_id AND r.tag=s.tag '
                'WHERE s.season_id=? AND s.pool=?', (self.sid, pool)).fetchone())
                for pool in ('main', 'lazy')}

    async def test_group_four_wars_per_round_only_retries_seven_actual_main_wars(self):
        await self.setup_published()
        protected_before = self.protected_counts()
        alphabet = '0289PYLQGRJCUV'
        tags = ['#Y' + a + b for a in alphabet for b in alphabet][:28]
        self.set_group([tags[index:index + 4] for index in range(0, 28, 4)])
        main_tags = set(tags[::4])
        for index, tag in enumerate(tags):
            war = detailed_war()
            war.update(tag=tag, season='2026-10')
            if tag not in main_tags:
                war['clan']['tag'] = '#G2Y'
            elif index % 8:
                war['clan'], war['opponent'] = war['opponent'], war['clan']
            self.league.wars[tag] = war
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (28, 7))
        with self.app['store'].tx() as db:
            saved_scores = [tuple(row) for row in db.execute('SELECT * FROM bonus_allowance_wars ORDER BY war_tag')]
            db.execute('DELETE FROM bonus_main_war_details')
        self.league.war_calls.clear()
        self.assertEqual((await self.sync()).status, 200)
        self.assertCountEqual(self.league.war_calls, main_tags)
        self.assertEqual(self.counts(), (28, 7))
        with self.app['store'].read() as db:
            self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM bonus_allowance_wars ORDER BY war_tag')], saved_scores)
        self.league.war_calls.clear()
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.league.war_calls, [])
        protected_after = self.protected_counts()
        self.assertEqual(protected_before, protected_after)
        print(json.dumps({'fixture_counts_before': protected_before,
                          'fixture_counts_after': protected_after}, sort_keys=True))

    async def test_pool_changed_during_fetch_uses_commit_host_rule(self):
        await self.prepare(partial=True)
        async def changed_pool(tag):
            with self.app['store'].tx() as db:
                db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES(?,'#C2Y','lazy') "
                           "ON CONFLICT(season_id,tag) DO UPDATE SET pool='lazy'", (self.sid,))
            return {**detailed_war(), 'season': '2026-10'}
        with patch.object(self.providers, 'league_war', changed_pool):
            self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (1, 0))

    async def test_partial_main_is_read_each_check_until_complete(self):
        await self.prepare(partial=True)
        self.assertEqual(self.counts(), (1, 0))
        for expected in (2, 3):
            self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(len(self.league.war_calls), expected)
            self.assertEqual(self.counts(), (1, 0))
        self.league.wars['#Y2Y'] = {**detailed_war(), 'season': '2026-10'}
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(len(self.league.war_calls), 4)

    async def test_lazy_final_stays_cached_then_late_main_host_gets_details(self):
        await self.prepare(main=False)
        self.assertEqual(self.counts(), (1, 0))
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(len(self.league.war_calls), 1)
        with self.app['store'].tx() as db:
            scores = [tuple(row) for row in db.execute('SELECT * FROM bonus_allowance_wars')]
            db.execute("UPDATE lineup_rules SET pool='main' WHERE season_id=?", (self.sid,))
            db.execute("UPDATE signups SET pool='main' WHERE season_id=?", (self.sid,))
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(len(self.league.war_calls), 2)

        with self.app['store'].tx() as db:
            details = [tuple(row) for row in db.execute('SELECT * FROM bonus_main_war_details')]
            self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM bonus_allowance_wars')], scores)
            db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES(?,'#C2Y','lazy') "
                           "ON CONFLICT(season_id,tag) DO UPDATE SET pool='lazy'", (self.sid,))
        self.assertEqual((await self.sync()).status, 200)
        with self.app['store'].read() as db:
            self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM bonus_main_war_details')], details)
        self.assertEqual(len(self.league.war_calls), 2)


    async def test_lazy_statistics_and_roster_counts_survive_cached_refresh(self):
        await self.prepare(main=False)
        async def statistics():
            response = await self.call('GET', self.base, self.owner)
            self.assertEqual(response.status, 200)
            account = next(row for row in (await response.json())['accounts'] if row['tag'] == '#P2Y')
            return {key: account[key] for key in
                    ('tag', 'pool', 'source_attacks', 'source_stars', 'source_complete')}
        before = await statistics()
        protected = self.protected_counts()
        self.assertEqual(before['pool'], 'lazy')
        self.assertEqual((before['source_attacks'], before['source_stars']), (1, 3))
        for _ in range(2):
            self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(await statistics(), before)
            self.assertEqual(self.protected_counts(), protected)
        self.assertEqual(self.league.war_calls, ['#Y2Y'])
        self.assertEqual(self.counts(), (1, 0))
    async def test_bad_saved_identity_is_repaired_by_normal_read(self):
        await self.prepare()
        for field in ('side', 'size', 'partial'):
            bad = detailed_war()
            if field == 'side':
                bad['opponent']['tag'] = '#G2Y'
            elif field == 'size':
                bad = gapped_detailed_war()
                self.assertTrue(final_war_details(bad)['complete'])
            else:
                bad['clan']['members'][0]['attacks'] = None
            with self.app['store'].tx() as db:
                db.execute('UPDATE bonus_main_war_details SET evidence_json=?',
                           (json.dumps(final_war_details(bad)),))
            self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(len(self.league.war_calls), 4)

    async def test_only_definitive_detail_retry_404_stops_within_process(self):
        await self.prepare(partial=True)
        for status in (403, 429, 503, None):
            error = ProviderUnavailable('Synthetic unavailable')
            error.status_code = status
            with patch.object(self.providers, 'league_war', AsyncMock(side_effect=error)) as fetch:
                for _ in range(2):
                    self.assertEqual((await self.sync()).status, 200)
                self.assertEqual(fetch.await_count, 2)
        invalid = ValueError('Synthetic invalid reply')
        invalid.status_code = 404
        with patch.object(self.providers, 'league_war', AsyncMock(side_effect=invalid)) as fetch:
            for _ in range(2):
                self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(fetch.await_count, 2)
        error = ProviderUnavailable('Synthetic missing')
        error.status_code = 404
        with patch.object(self.providers, 'league_war', AsyncMock(side_effect=error)) as fetch:
            for _ in range(3):
                self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(fetch.await_count, 1)
            self.app['participation_missing_main_details'].clear()
            self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(fetch.await_count, 2)
        self.assertEqual(self.counts(), (1, 0))

    async def test_initial_score_failure_404_keeps_retrying(self):
        await self.prepare(partial=True)
        with self.app['store'].tx() as db:
            db.execute('DELETE FROM bonus_allowance_wars')
        error = ProviderUnavailable('Synthetic missing')
        error.status_code = 404
        with patch.object(self.providers, 'league_war', AsyncMock(side_effect=error)) as fetch:
            for _ in range(2):
                self.assertEqual((await self.sync()).status, 200)
            self.assertEqual(fetch.await_count, 2)

    async def test_removed_completed_group_stops_missing_detail_reads(self):
        await self.prepare(partial=True)
        error = ProviderUnavailable('Synthetic removed group')
        error.status_code = 404
        with patch.object(self.providers, 'league_group', AsyncMock(side_effect=error)):
            for _ in range(2):
                self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.league.war_calls, ['#Y2Y'])
        self.assertEqual(self.counts(), (1, 0))


def test_eight_group_image_saves_all_scores_and_only_seven_main_details(tmp_path):
    alphabet = '0289PYLQGRJCUV'
    tags = ['#Y' + a + b for a in alphabet for b in alphabet]
    tags += ['#Q' + a + b for a in alphabet for b in alphabet]
    measurements = {}
    for previous in (True, False):
        store = Store(tmp_path / ('previous.sqlite' if previous else 'candidate.sqlite'))
        with store.tx() as db:
            db.execute("INSERT INTO seasons(id,label,status) VALUES(1,'December 2026','draft')")
            hosts = []
            for group in range(8):
                host = '#C2Y' if group == 0 else '#C' + alphabet[group + 2] + 'Y'
                hosts.append(host)
                db.execute('INSERT INTO clans(tag,name,pool) VALUES(?,?,?)',
                           (host, host, 'main' if group == 0 else 'lazy'))
                db.execute('INSERT INTO lineup VALUES(1,?)', (host,))
                group_tags = tags[group * 28:(group + 1) * 28]
                db.execute('INSERT INTO participation_group_observations VALUES(1,?,?,?,?,?,?,?)',
                           ('2026-12', host, '2026-12', 'ENDED',
                            json.dumps([group_tags[index:index + 4] for index in range(0, 28, 4)]), '[]', 'now'))
            owner = AllowanceStore(db, 1, '2026-12')
            for index, tag in enumerate(tags[:224]):
                war = detailed_war()
                war['tag'] = tag
                war['clan']['tag'] = hosts[index // 28] if index % 28 < 7 else '#G2Y'
                owner.capture_war(tag, war,
                                  main_hosts=set(hosts) | {'#G2Y'} if previous else None)
            counts = tuple(db.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                           for name in ('bonus_allowance_wars', 'bonus_main_war_details'))
            measurements['previous' if previous else 'candidate'] = {
                'image_bytes': len(encode(db)['payload']),
                'sql_dump_bytes': encode(db)['raw_bytes'], 'scores': counts[0], 'details': counts[1]}
    assert measurements['previous']['scores'] == measurements['candidate']['scores'] == 224
    assert measurements['previous']['details'] == 224
    assert measurements['candidate']['details'] == 7
    assert measurements['candidate']['image_bytes'] < measurements['previous']['image_bytes']
    print(json.dumps(measurements, sort_keys=True))
