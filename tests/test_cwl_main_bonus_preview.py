"""Read-only December preview and the range/miss boundary rules."""

from copy import deepcopy
from unittest.mock import patch
import json
import unittest

import test_cwl_web_bonuses as bonus_fixtures
from cwl_web.providers import ProviderUnavailable
from utils.cwl_bonus_allowance import AllowanceStore
from utils.cwl_bonus_raffle_store import RaffleStore
from utils.cwl_working_roster import account_token, working_accounts
from utils.cwl_main_bonus_preview import preview_main_rules


def account(tag='#P2Y', **changes):
    return {'tag': tag, 'player_name': tag, 'pool': 'main', 'assigned_clan_tag': '#C2Y',
            'in_current_roster': True, 'roster_changed': False, 'source_no_show': False,
            'source_complete': True, 'source_status': 'complete', 'attacks': 1, 'stars': 3,
            **changes}


def war(*, own=8, target=5, attacks=True, player='#P2Y'):
    attack = {'stars': 3, 'destruction_percentage': 100, 'defender_tag': '#Q2Y',
              'defender_map_position': target}
    alphabet = '0289PYLQGRJCUV'
    tags = [a + b for a in alphabet for b in alphabet][:15]
    members = [{'tag': '#U' + tags[index - 1], 'map_position': index, 'attacks': []}
               for index in range(1, 16)]
    members[own - 1] = {'tag': player, 'map_position': own, 'attacks': [attack] if attacks else []}
    return {'state': 'ENDED', 'team_size': 15,
            'clan': {'tag': '#C2Y', 'members': members},
            'opponent': {'tag': '#C2P', 'members': []}}


def evaluate(accounts=None, wars=None, **changes):
    view = {'clans': [{'tag': '#C2Y', 'name': 'Fixture', 'slots': 4}],
            'policies': {'main': 1}, 'accounts': accounts or [account()], 'allowances': {}}
    data = {'season_id': 1, 'view': view, 'clan_tag': '#C2Y',
            'war_tags': ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G'],
            'wars': wars if wars is not None else {'#Y2Y': war(), **{
                tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}},
            'observations': {}, 'expected_wars': 5, 'unavailable_wars': []}
    data.update(changes)
    return preview_main_rules(**data)


class PreviewRulesTests(unittest.TestCase):
    def test_range_edges_and_map_extremes(self):
        for own, target, passes in [(8, 5, True), (8, 11, True), (8, 4, False),
                                    (8, 12, False), (1, 4, True), (15, 12, True)]:
            with self.subTest(own=own, target=target):
                first_war = war(own=own, target=target)
                result = evaluate(wars={'#Y2Y': first_war, **{
                    tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}})
                self.assertEqual(bool(result['top_three']), passes)
                if not passes:
                    failure = result['failed_accounts'][0]['failures'][0]
                    self.assertEqual(failure['code'], 'out_of_range')
                    self.assertEqual(failure['war_tag'], '#Y2Y')
                    self.assertEqual((failure['attacker_position'], failure['defender_position']), (own, target))

    def test_bench_is_not_a_missed_attack_but_zero_attacks_is(self):
        self.assertTrue(evaluate()['top_three'])
        wars = {'#Y2Y': war(attacks=False), **{
            tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}}
        result = evaluate(accounts=[account(attacks=0, stars=0)], wars=wars)
        self.assertIn('missed_attack', [f['code'] for f in result['failed_accounts'][0]['failures']])
        self.assertIn('below_minimum', [f['code'] for f in result['failed_accounts'][0]['failures']])

    def test_missing_destruction_and_unknown_range_never_rank(self):
        for field in ('destruction_percentage', 'defender_map_position', 'defender_tag'):
            wars = {'#Y2Y': war(), **{tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}}
            wars['#Y2Y']['clan']['members'][7]['attacks'][0][field] = None
            result = evaluate(wars=wars)
            self.assertFalse(result['complete'])
            self.assertEqual(result['top_three'], [])
            self.assertTrue(result['incomplete_accounts'][0]['reasons'])
            self.assertNotIn('Results are not complete', [f['message'] for f in result['incomplete_accounts'][0]['reasons']])

    def test_unavailable_war_retains_saved_miss_and_minimum_checks(self):
        result = evaluate(accounts=[account(attacks=0, stars=0)], wars={},
                          observations={'#Y2Y': {'ended': True, 'members': {'#P2Y': {'attacks': 0, 'stars': 0}}}},
                          unavailable_wars=[{'war_tag': '#Y2Y', 'message': 'War data no longer available'}])
        self.assertFalse(result['complete'])
        failures = result['failed_accounts'][0]['failures']
        self.assertIn('missed_attack', [f['code'] for f in failures])
        self.assertIn('below_minimum', [f['code'] for f in failures])
        self.assertEqual(result['unavailable_wars'][0]['message'], 'War data no longer available')

    def test_boundary_tie_never_draws_or_mutates_inputs(self):
        accounts = [account(tag) for tag in ('#P2Y', '#P2P', '#P2L', '#P2Q')]
        wars = {'#Y2Y': war(), **{tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}}
        for number, row in enumerate(accounts):
            wars['#Y2Y']['clan']['members'][number] = {
                **deepcopy(wars['#Y2Y']['clan']['members'][7]),
                'map_position': number + 1, 'tag': row['tag']}
            wars['#Y2Y']['clan']['members'][number]['attacks'][0]['defender_map_position'] = number + 1
        wars['#Y2Y']['clan']['members'][7] = {'tag': '#U2P', 'map_position': 8, 'attacks': []}
        before = deepcopy((accounts, wars))
        result = evaluate(accounts=accounts, wars=wars)
        self.assertTrue(result['complete'])
        self.assertEqual(result['top_three'], [])
        self.assertEqual(result['top_ties'][0]['spots'], 3)
        self.assertEqual(len(result['top_ties'][0]['accounts']), 4)
        self.assertEqual(result, evaluate(accounts=accounts, wars=wars))
        self.assertEqual((accounts, wars), before)

    def test_absence_from_partial_lineup_is_unknown_even_with_matching_totals(self):
        wars = {tag: {'complete': False, 'team_size': 15,
                      'clan': {'tag': '#C2Y', 'members': []},
                      'opponent': {'tag': '#J2Y', 'members': []}}
                for tag in ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']}
        view = {'clans': [{'tag': '#C2Y', 'slots': 4}], 'policies': {'main': 0},
                'accounts': [account(attacks=0, stars=0)], 'allowances': {}}
        result = evaluate(wars=wars, view=view)
        self.assertFalse(result['complete'])
        self.assertEqual(result['top_three'], [])
        self.assertIn('lineup data is incomplete', result['incomplete_accounts'][0]['reasons'][0]['message'])

    def test_final_no_show_does_not_block_eligible_neighbor(self):
        result = evaluate(accounts=[account(), account('#G2Y', attacks=None, stars=None,
                                                     source_complete=False, source_no_show=True)])
        self.assertTrue(result['complete'], result)
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P2Y'])
        self.assertEqual(len(result['failed_accounts']), 1)

    def test_decimal_destruction_totals_preserve_full_ties_in_any_attack_order(self):
        tags = ['#P2Y', '#P2P', '#P2L', '#P2Q']
        accounts = [account(tag, attacks=3, stars=9) for tag in tags]
        wars = {tag: war(player='#R2Y') for tag in ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']}
        for number, war_tag in enumerate(['#Y2Y', '#Y2P', '#Y2L']):
            for player_number, tag in enumerate(tags):
                destruction = ([0.1, 0.2, 0.3] if player_number % 2 else [0.3, 0.2, 0.1])[number]
                wars[war_tag]['clan']['members'][player_number] = {
                    'tag': tag, 'map_position': player_number + 1,
                    'attacks': [{'stars': 3, 'destruction_percentage': destruction,
                                 'defender_tag': '#Q2Y', 'defender_map_position': player_number + 1}]}
        result = evaluate(accounts=accounts, wars=wars)
        self.assertTrue(result['complete'], result)
        self.assertEqual(result['top_three'], [])
        self.assertEqual(len(result['top_ties'][0]['accounts']), 4)
        self.assertEqual({row['destruction'] for row in result['top_ties'][0]['accounts']}, {0.6})

    def test_prior_winner_retains_known_range_failure(self):
        wars = {'#Y2Y': war(own=8, target=12), **{
            tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}}
        result = evaluate(accounts=[account(already_confirmed_this_cycle=True)], wars=wars)
        messages = [failure['message'] for failure in result['failed_accounts'][0]['failures']]
        self.assertNotIn('Already selected for a bonus this CWL month', messages)
        self.assertIn('Out of range: #8 attacked #12', messages)

    def test_recorded_award_does_not_change_the_retrospective(self):
        result = evaluate(accounts=[account(already_confirmed_this_cycle=True)])
        self.assertTrue(result['complete'])
        self.assertEqual(result['bonus_count'], 4)
        self.assertNotIn('available_slots', result)
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P2Y'])
        self.assertEqual(result['failed_accounts'], [])

    def test_unique_current_main_assignments_keep_clan_previews_isolated(self):
        view = {'clans': [{'tag': '#C2Y', 'slots': 4}, {'tag': '#C2P', 'slots': 4}],
                'policies': {'main': 1}, 'allowances': {},
                'accounts': [account(), account('#Q2Y', assigned_clan_tag='#C2P')]}
        result = evaluate(view=view)
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P2Y'])
        self.assertFalse(any(row['tag'] == '#Q2Y' for row in result['failed_accounts']))
        other = evaluate(view=view, clan_tag='#C2P')
        self.assertFalse(any(row['tag'] == '#P2Y' for row in other['top_three'] + other['failed_accounts']))
        # A corrupt dual ownership claim cannot place a tag in either clan.
        view['accounts'].append(account(assigned_clan_tag='#C2P'))
        for clan_tag in ('#C2Y', '#C2P'):
            result = evaluate(view=view, clan_tag=clan_tag)
            self.assertFalse(result['complete'])
            self.assertEqual(result['top_three'], [])
            self.assertIn('conflicting clan assignments', result['blocking_reasons'][0])

    def test_main_manual_candidate_is_never_a_preview_candidate(self):
        result = evaluate(accounts=[account(manual_candidate=True)])
        self.assertFalse(result['complete'])
        self.assertEqual(result['top_three'], [])
        self.assertIn('Main preview uses current signup assignments only', result['blocking_reasons'])

    def test_different_decimal_totals_are_ranked_before_json_rounding(self):
        tags = ['#P2Y', '#P2P', '#P2L', '#P2Q']
        accounts = [account(tag, attacks=3, stars=9) for tag in tags]
        wars = {tag: war(player='#R2Y') for tag in ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']}
        for number, war_tag in enumerate(['#Y2Y', '#Y2P', '#Y2L']):
            for player_number, tag in enumerate(tags):
                destruction = [0.1, 0.2, 0.30000000000000004 if player_number == 0 else 0.3][number]
                wars[war_tag]['clan']['members'][player_number] = {
                    'tag': tag, 'map_position': player_number + 1,
                    'attacks': [{'stars': 3, 'destruction_percentage': destruction,
                                 'defender_tag': '#Q2Y', 'defender_map_position': player_number + 1}]}
        result = evaluate(accounts=accounts, wars=wars)
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P2Y'])
        self.assertEqual(result['top_ties'][0]['spots'], 2)
        self.assertEqual(len(result['top_ties'][0]['accounts']), 3)
        json.dumps(result, allow_nan=False)

    def test_saved_zero_bonus_count_stays_numeric_and_has_no_winners(self):
        view = {'clans': [{'tag': '#C2Y', 'slots': 0}], 'policies': {'main': 1},
                'accounts': [account()], 'allowances': {}}
        result = evaluate(view=view)
        self.assertEqual(result['bonus_count'], 0)
        self.assertEqual(result['bonus_count_source'], 'staff')
        self.assertNotIn('available_slots', result)
        self.assertTrue(result['complete'])
        self.assertEqual(result['top_three'], [])
        self.assertEqual(result['draw_pool'], [])

    def test_existing_checks_and_missing_rounds_block(self):
        for changes in ({'roster_changed': True}, {'source_no_show': True},
                        {'source_complete': False}):
            result = evaluate(accounts=[account(**changes)])
            self.assertEqual(result['top_three'], [])
            self.assertTrue(result['failed_accounts'] or result['incomplete_accounts'])
        result = evaluate(expected_wars=7)
        self.assertFalse(result['complete'])


    def test_partial_evidence_ranks_reliable_neighbor_and_names_the_cause(self):
        wars = {'#Y2Y': war(), **{tag: war(player='#R2Y') for tag in ['#Y2P', '#Y2L', '#Y2Q', '#Y2G']}}
        wars['#Y2Y']['clan']['members'][0] = {
            'tag': '#P2P', 'map_position': 1,
            'attacks': [{'stars': 3, 'destruction_percentage': None,
                         'defender_tag': '#Q2Y', 'defender_map_position': 1}],
        }
        result = evaluate(accounts=[account(), account('#P2P')], wars=wars)
        self.assertTrue(result['partial'])
        self.assertFalse(result['complete'])
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P2Y'])
        self.assertEqual(result['blocking_reasons'], [])
        omitted = result['incomplete_accounts'][0]
        self.assertEqual(omitted['tag'], '#P2P')
        self.assertEqual(omitted['reasons'][0]['message'], 'War 1 destruction percentage was not captured')

    def test_roster_and_totals_diagnostics_include_the_actual_values(self):
        changed = evaluate(accounts=[account(roster_changed=True)])
        self.assertEqual(changed['incomplete_accounts'][0]['reasons'][0]['message'],
                         'Roster changed after results were captured')
        totals = evaluate(accounts=[account(attacks=2, stars=5)])
        reason = totals['incomplete_accounts'][0]['reasons'][0]
        self.assertEqual(reason['code'], 'totals_changed')
        self.assertIn('captured 1 attacks and 3 stars; saved 2 attacks and 5 stars', reason['message'])
        self.assertEqual((reason['captured_attacks'], reason['saved_stars']), (1, 5))

    def test_missing_round_and_unavailable_round_keep_original_war_numbers(self):
        result = evaluate(wars={}, war_numbers={'#Y2Y': 3, '#Y2P': 4, '#Y2L': 5, '#Y2Q': 6, '#Y2G': 7},
                          missing_rounds=[1, 2], expected_wars=7,
                          unavailable_wars=[{'war_tag': '#Y2Y', 'message': 'War data no longer available'}])
        reasons = result['incomplete_accounts'][0]['reasons']
        self.assertIn('War 1 results were not captured', [row['message'] for row in reasons])
        self.assertIn('War 3 data no longer available from Clash', [row['message'] for row in reasons])

    def test_unset_minimum_has_one_top_level_message_and_no_account_minimum_error(self):
        view = {'clans': [{'tag': '#C2Y', 'slots': 4}], 'policies': {'main': None},
                'accounts': [account()], 'allowances': {}}
        result = evaluate(view=view)
        self.assertEqual(result['blocking_reasons'], ['Enter a minimum attacks number above to see the result.'])
        self.assertEqual(result['failed_accounts'], [])
        self.assertEqual(result['incomplete_accounts'], [])
        self.assertEqual(result['top_three'], [])

    def test_refresh_failure_warning_is_the_recorded_season_warning(self):
        view = {'clans': [{'tag': '#C2Y', 'slots': 4}], 'policies': {'main': 1},
                'accounts': [account()], 'allowances': {},
                'sync': {'status': 'partial', 'warning': '1 clan could not refresh'}}
        result = evaluate(view=view)
        self.assertEqual(result['refresh_warning'], '1 clan could not refresh')


    def test_ambiguous_round_evidence_is_explained_without_inventing_a_war_number(self):
        result = evaluate(war_numbers={})
        self.assertTrue(result['partial'])
        reasons = result['incomplete_accounts'][0]['reasons']
        self.assertEqual(reasons[0]['message'], 'Saved war #Y2Y has no unique CWL round')
        self.assertNotIn('war_number', reasons[0])
        self.assertEqual(result['top_three'], [])


def detailed_fixture(war_tag):
    value = {'tag': war_tag, 'state': 'ENDED', 'season': '2026-12', 'team_size': 15}
    alphabet = '0289PYLQGRJCUV'
    tags = [a + b for a in alphabet for b in alphabet][:15]
    for key, prefix, other_prefix in [('clan', 'P', 'Q'), ('opponent', 'Q', 'P')]:
        value[key] = {
            'tag': '#C2Y' if key == 'clan' else '#J2Y', 'name': 'Fixture ' + key,
            'stars': 45 if key == 'clan' else 40, 'destruction': 100 if key == 'clan' else 90,
            'members': [{'tag': '#' + prefix + suffix, 'name': 'Fixture',
                         'map_position': number,
                         'attacks': [{'stars': 3, 'destruction_percentage': 100,
                                      'defender_tag': '#' + other_prefix + suffix}]}
                        for number, suffix in enumerate(tags, 1)],
        }
    value['clan']['members'][0]['tag'] = '#P2Y'
    value['opponent']['members'][0]['attacks'][0]['defender_tag'] = '#P2Y'
    return value


async def _inactive_home_roster_worker(app):
    # Preview dump assertions cover the GET itself. The unrelated periodic
    # publication snapshot worker has its own lifecycle regression suite.
    yield


class PreviewRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        with patch('cwl_web.home_roster.lifecycle', _inactive_home_roster_worker):
            await bonus_fixtures.BonusTests.asyncSetUp(self)
    asyncTearDown = bonus_fixtures.BonusTests.asyncTearDown
    auth = bonus_fixtures.BonusTests.auth
    call = bonus_fixtures.BonusTests.call
    revision = bonus_fixtures.BonusTests.revision
    signup = bonus_fixtures.BonusTests.signup
    setup_published = bonus_fixtures.BonusTests.setup_published
    tags = ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']

    @property
    def preview_path(self):
        return f'/seasons/{self.sid}/bonus-raffle/main-rules-preview?clan_tag=%23C2Y'

    async def ready(self, *, saved_details=False):
        await self.setup_published()
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_sync_settings SET cycle='2026-12' WHERE season_id=?", (self.sid,))
            token = account_token(working_accounts(db, self.sid)['#P2Y'])
            db.execute('INSERT INTO participation_source_results('
                       'season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) '
                       'VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (self.sid, '2026-12', '#P2Y', 5, 15, 'complete', 1, 'now', None, token))
            db.execute('INSERT INTO participation_group_observations VALUES (?,?,?,?,?,?,?,?)',
                       (self.sid, '2026-12', '#C2Y', '2026-12', 'ENDED',
                        json.dumps([[tag] for tag in self.tags]), '[]', 'now'))
            owner = AllowanceStore(db, self.sid, '2026-12')
            owner.capture_league('#C2Y', 'Crystal League I', 'now')
            for tag in self.tags:
                owner.capture_war(tag, detailed_fixture(tag))
                db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                           (self.sid, '2026-12', tag, '#C2Y', 'ENDED', 1,
                            json.dumps({'#P2Y': {'attacks': 1, 'stars': 3}}), 'now'))
            if not saved_details:
                db.execute('DELETE FROM bonus_main_war_details')
            RaffleStore(db, self.sid).save_policy('main', 5)
        self.fetched = []

        async def league_war(tag):
            self.fetched.append(tag)
            return detailed_fixture(tag)
        self.providers.league_war = league_war

    def dump(self):
        with self.app['store'].read() as db:
            return '\n'.join(db.iterdump())

    async def test_route_rereads_only_saved_clan_tags_without_any_database_writes(self):
        await self.ready()
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertEqual(result['label'], 'Preview · new rules from January 2027')
        self.assertTrue(result['complete'], result)
        self.assertEqual(result['top_three'][0]['tag'], '#P2Y')
        self.assertEqual(result['top_three'][0]['destruction'], 500)
        self.assertEqual(result['bonus_count'], 7)
        self.assertCountEqual(self.fetched, self.tags)
        self.assertEqual(self.dump(), before)

    async def test_route_requires_bonus_grant_and_december_main_clan_before_fetch(self):
        await self.ready()
        self.assertEqual((await self.call('GET', self.preview_path)).status, 401)
        self.assertEqual((await self.call('GET', self.preview_path, self.member)).status, 403)
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)',
                       ('100', 'fixture', json.dumps(['cwl_roster'])))
        self.assertEqual((await self.call('GET', self.preview_path, self.member)).status, 403)
        for path in (self.preview_path.replace('%23C2Y', '%23J2Y'),
                     self.preview_path + '&extra=1', self.preview_path + '&clan_tag=%23C2Y'):
            self.assertEqual((await self.call('GET', path, self.owner)).status, 400)
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_sync_settings SET cycle='2027-01' WHERE season_id=?", (self.sid,))
        self.assertEqual((await self.call('GET', self.preview_path, self.owner)).status, 400)
        self.assertEqual(self.fetched, [])

    async def test_unavailable_uses_legacy_miss_evidence_without_ranking_or_writes(self):
        await self.ready()
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_war_observations SET attacks_json=? WHERE war_tag='#Y2Y'",
                       (json.dumps({'#P2Y': {'attacks': 0, 'stars': 0}}),))
            db.execute('UPDATE participation_source_results SET attacks=4,stars=12 WHERE season_id=?', (self.sid,))
        async def unavailable(tag):
            raise ProviderUnavailable('fixture unavailable')
        self.providers.league_war = unavailable
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertFalse(result['complete'])
        self.assertEqual(result['top_three'], [])
        self.assertEqual(len(result['unavailable_wars']), 5)
        codes = [f['code'] for f in result['failed_accounts'][0]['failures']]
        self.assertIn('missed_attack', codes)
        self.assertIn('below_minimum', codes)
        self.assertEqual(self.dump(), before)

    async def test_unavailable_and_partial_fetch_reuse_saved_complete_details(self):
        await self.ready(saved_details=True)
        for mode in ('unavailable', 'partial', 'malformed'):
            async def partial(tag):
                value = detailed_fixture(tag)
                if mode == 'unavailable':
                    raise ProviderUnavailable('fixture unavailable')
                if mode == 'malformed':
                    value['clan'] = None
                else:
                    value['clan']['members'][0]['map_position'] = None
                return value
            self.providers.league_war = partial
            before = self.dump()
            response = await self.call('GET', self.preview_path, self.owner)
            self.assertEqual(response.status, 200, await response.text())
            result = await response.json()
            self.assertTrue(result['complete'], result)
            self.assertEqual(result['top_three'][0]['destruction'], 500)
            self.assertEqual(self.dump(), before)

    async def test_cached_details_skip_clash_entirely_when_unavailable(self):
        await self.ready(saved_details=True)
        async def forbidden(tag):
            self.fail('Saved war details must be read before calling Clash')
        self.providers.league_war = forbidden
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertTrue(result['complete'])
        self.assertEqual(result['unavailable_wars'], [])
        self.assertEqual(result['top_three'][0]['destruction'], 500)
        self.assertEqual(self.dump(), before)

    async def test_only_unsaved_war_is_fetched_and_saved_result_stays_immutable(self):
        await self.ready(saved_details=True)
        with self.app['store'].tx() as db:
            db.execute('DELETE FROM bonus_main_war_details WHERE war_tag=?', (self.tags[-1],))
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        self.assertTrue((await response.json())['complete'])
        self.assertEqual(self.fetched, [self.tags[-1]])
        self.assertEqual(self.dump(), before)

    async def test_mismatched_cached_side_is_ignored_and_wrong_provider_side_is_unavailable(self):
        await self.ready(saved_details=True)
        wrong = detailed_fixture(self.tags[0])
        wrong['opponent']['tag'] = '#G2Y'
        with self.app['store'].tx() as db:
            # Keep allowance provenance, but inject an inconsistent cached body.
            from utils.cwl_bonus_allowance import final_war_details
            db.execute('UPDATE bonus_main_war_details SET evidence_json=? WHERE war_tag=?',
                       (json.dumps(final_war_details(wrong)), self.tags[0]))
        async def mismatched(tag):
            self.fetched.append(tag)
            return wrong
        self.providers.league_war = mismatched
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertFalse(result['complete'])
        self.assertEqual(self.fetched, [self.tags[0]])
        self.assertEqual(result['unavailable_wars'][0]['war_tag'], self.tags[0])
        self.assertEqual(self.dump(), before)

    async def test_fetch_racing_a_staff_edit_returns_conflict(self):
        await self.ready()
        edited = False
        async def changing(tag):
            nonlocal edited
            if not edited:
                edited = True
                with self.app['store'].tx() as db:
                    RaffleStore(db, self.sid).save_policy('main', 4)
            return detailed_fixture(tag)
        self.providers.league_war = changing
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 409, await response.text())

    async def test_filled_recorded_awards_and_reservations_do_not_change_repeated_preview(self):
        await self.ready()
        base = f'/seasons/{self.sid}/bonus-raffle'
        selection = {'pool': 'main', 'clan_tag': '#C2Y', 'slots': 7}
        response = await self.call('POST', base + '/preview', self.owner, json=selection)
        self.assertEqual(response.status, 200, await response.text())
        fingerprint = (await response.json())['fingerprint']
        response = await self.call('POST', base + '/draw', self.owner,
                                   json={**selection, 'fingerprint': fingerprint})
        self.assertEqual(response.status, 200, await response.text())
        draw_id = (await response.json())['draws'][0]['id']
        # The pending reservation must not alter the retrospective.
        pending_before = self.dump()
        pending_response = await self.call('GET', self.preview_path, self.owner)
        pending = await pending_response.json()
        self.assertEqual(pending['top_three'][0]['tag'], '#P2Y')
        self.assertEqual(self.dump(), pending_before)
        response = await self.call('POST', base + f'/{draw_id}/approve', self.owner, json={})
        self.assertEqual(response.status, 200, await response.text())
        with self.app['store'].tx() as db:
            original = dict(db.execute('SELECT * FROM bonus_confirmations WHERE season_id=?', (self.sid,)).fetchone())
            original.pop('id')
            columns = ','.join(original)
            placeholders = ','.join('?' for _ in original)
            for tag in ('#P2P', '#P2L', '#P2Q', '#P2G', '#P2R', '#P2J'):
                db.execute(f'INSERT INTO bonus_confirmations ({columns}) VALUES ({placeholders})',
                           tuple({**original, 'tag': tag}.values()))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM bonus_confirmations WHERE season_id=?',
                                        (self.sid,)).fetchone()[0], 7)
        before = self.dump()
        responses = []
        for _ in range(2):
            response = await self.call('GET', self.preview_path, self.owner)
            self.assertEqual(response.status, 200, await response.text())
            result = await response.json()
            self.assertEqual(result['bonus_count'], 7)
            self.assertNotIn('available_slots', result)
            self.assertEqual(result['top_three'][0]['tag'], '#P2Y')
            self.assertEqual(result['failed_accounts'], [])
            self.assertEqual(self.dump(), before)
            responses.append(result)
        self.assertEqual(responses[0], responses[1])

    async def test_bonus_grant_can_read_and_unrelated_saved_wars_are_never_fetched(self):
        await self.ready()
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)',
                       ('100', 'fixture', json.dumps(['cwl_bonuses'])))
            unrelated = detailed_fixture('#Y2R')
            unrelated['clan']['tag'] = '#C2P'
            AllowanceStore(db, self.sid, '2026-12').capture_war('#Y2R', unrelated)
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.member)
        self.assertEqual(response.status, 200, await response.text())
        self.assertNotIn('#Y2R', self.fetched)
        self.assertEqual(self.dump(), before)


    async def test_preview_minimum_query_is_read_only_and_explicit_empty_blocks_once(self):
        await self.ready(saved_details=True)
        before = self.dump()
        for value in ('0', '7', ''):
            response = await self.call('GET', self.preview_path + '&minimum=' + value, self.owner)
            self.assertEqual(response.status, 200, await response.text())
            result = await response.json()
            self.assertEqual(result['minimum'], int(value) if value else None)
            self.assertEqual(self.dump(), before)
            if value == '':
                self.assertEqual(result['blocking_reasons'], ['Enter a minimum attacks number above to see the result.'])
                self.assertFalse(any('minimum' in failure['message'].lower()
                                     for row in result['failed_accounts'] for failure in row['failures']))
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual((await response.json())['minimum'], 5)
        self.assertEqual(self.dump(), before)

    async def test_invalid_preview_minimum_is_rejected_before_provider_fetch(self):
        await self.ready()
        before = self.dump()
        for value in ('-1', '8', '1.5', 'true', '00', '%20', '1&minimum=2'):
            response = await self.call('GET', self.preview_path + '&minimum=' + value, self.owner)
            self.assertEqual(response.status, 400, value)
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.dump(), before)

    async def test_partial_route_ranks_neighbor_and_preserves_specific_totals_and_refresh_warning(self):
        await self.ready(saved_details=True)
        with self.app['store'].tx() as db:
            for table in ('signups', 'roster_entries'):
                row = dict(db.execute(f"SELECT * FROM {table} WHERE season_id=? AND tag='#P2Y'", (self.sid,)).fetchone())
                row['tag'] = '#P02'
                if 'player_name' in row:
                    row['player_name'] = 'Reliable neighbor'
                db.execute(f'INSERT INTO {table} ({",".join(row)}) VALUES ({",".join("?" for _ in row)})',
                           tuple(row.values()))
            token = account_token(working_accounts(db, self.sid)['#P02'])
            db.execute('INSERT INTO participation_source_results('
                       'season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) '
                       "VALUES (?,?,'#P02',5,15,'complete',1,'now',NULL,?)",
                       (self.sid, '2026-12', token))
            db.execute("UPDATE participation_source_results SET attacks=4,stars=12 WHERE tag='#P2Y'")
            db.execute("UPDATE participation_sync_settings SET status='partial',warning='1 clan could not refresh' WHERE season_id=?", (self.sid,))
        before = self.dump()
        response = await self.call('GET', self.preview_path + '&minimum=3', self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertTrue(result['partial'])
        self.assertEqual([row['tag'] for row in result['top_three']], ['#P02'])
        self.assertEqual(result['incomplete_accounts'][0]['tag'], '#P2Y')
        self.assertIn('captured 5 attacks and 15 stars; saved 4 attacks and 12 stars',
                      result['incomplete_accounts'][0]['reasons'][0]['message'])
        self.assertEqual(result['refresh_warning'], '1 clan could not refresh')
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.dump(), before)


    async def test_repeated_saved_war_cannot_fill_two_cwl_rounds(self):
        await self.ready(saved_details=True)
        with self.app['store'].tx() as db:
            db.execute('UPDATE participation_group_observations SET war_tags_json=? WHERE season_id=?',
                       (json.dumps([[self.tags[0]], [self.tags[0]], *[[tag] for tag in self.tags[2:]]]), self.sid))
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        result = await response.json()
        self.assertFalse(result['complete'], result)
        self.assertTrue(result['partial'])
        self.assertEqual(result['top_three'], [])
        self.assertEqual(result['draw_pool'], [])
        reasons = result['incomplete_accounts'][0]['reasons']
        self.assertIn('War 1 results were not captured', [row['message'] for row in reasons])
        self.assertIn('War 2 results were not captured', [row['message'] for row in reasons])
        self.assertTrue(all(row.get('war_number') not in (1, 2)
                            for row in reasons if row['code'] == 'missing_round_number'))
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.dump(), before)


    async def test_persisted_failed_refresh_survives_age_stale_display_rewrite(self):
        await self.ready(saved_details=True)
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_sync_settings SET status='partial',warning=?,"
                       "last_success_at='2026-01-01T00:00:00+00:00' WHERE season_id=?",
                       ('1 clan could not refresh', self.sid))
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual((await response.json())['refresh_warning'], '1 clan could not refresh')
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.fetched, [])
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_sync_settings SET status='complete',warning=NULL WHERE season_id=?",
                       (self.sid,))
        before = self.dump()
        response = await self.call('GET', self.preview_path, self.owner)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIsNone((await response.json())['refresh_warning'])
        self.assertEqual(self.dump(), before)
