"""Synthetic final-group proof and identity-safe recovery after an official 404."""
import json
import unittest
from unittest.mock import patch

import pytest

import test_cwl_final_group361 as fixtures
from utils.cwl_participation_status import saved_final_group_wars
from utils.cwl_working_roster import account_token, working_accounts


TAGS = ['#Y20', '#Y22', '#Y28', '#Y29', '#Y2P', '#Y2L', '#Y2Q']
MEMBERS = ['#P2Y'] + ['#P' + a + b for a in '0289' for b in '0289'][:14]


def full_members(attacks=1, stars=3):
    return {tag: {'attacks': attacks if i == 0 else 0, 'stars': stars if i == 0 else 0}
            for i, tag in enumerate(MEMBERS)}


def saved_scores():
    return {tag: json.dumps({'team_size': 15, 'sides': [
        {'tag': '#C2Y', 'stars': 30, 'destruction': 90},
        {'tag': '#J2Y', 'stars': 30, 'destruction': 90}]}) for tag in TAGS}


def fill_war(war):
    for side in ('clan', 'opponent'):
        first = war[side]['members'][0]
        filler = [{'tag': tag, 'attacks': []} for tag in MEMBERS if tag != first['tag']][:14]
        war[side]['members'] = [first, *filler]



def saved_group(state='WAR'):
    return {'state': state, 'war_tags_json': json.dumps([[tag] for tag in TAGS])}


def saved_wars():
    return {(tag, '#C2Y'): {'war_tag': tag, 'state': 'ENDED', 'ended': 1,
            'attacks_json': json.dumps(full_members())}
            for tag in TAGS}


def test_non_ended_rounds_need_explicit_removed_group_proof():
    assert not saved_final_group_wars(saved_group(), saved_wars(), '#C2Y')
    assert saved_final_group_wars(saved_group(), saved_wars(), '#C2Y', group_removed=True, score_evidence=saved_scores()) == frozenset(TAGS)


@pytest.mark.parametrize('bad', ['missing_round', 'empty_round', 'placeholder', 'duplicate',
                                'eighth_round', 'not_ended', 'unknown_member', 'bad_member', 'unknown_state'])
def test_removed_group_requires_every_real_round_and_complete_ended_side(bad):
    group, wars = saved_group(), saved_wars()
    rounds = json.loads(group['war_tags_json'])
    if bad == 'missing_round':
        rounds.pop()
    elif bad == 'empty_round':
        rounds[-1] = []
    elif bad == 'placeholder':
        rounds[-1] = ['#0']
    elif bad == 'duplicate':
        rounds[-1] = rounds[0]
    elif bad == 'eighth_round':
        rounds.append(['#Y2G'])
    elif bad == 'not_ended':
        wars[(TAGS[-1], '#C2Y')]['ended'] = 0
    elif bad == 'unknown_state':
        group['state'] = 'unrecognized'
    elif bad == 'unknown_member':
        wars[(TAGS[-1], '#C2Y')]['attacks_json'] = json.dumps({'#P2Y': {'attacks': None, 'stars': None}})
    else:
        wars[(TAGS[-1], '#C2Y')]['attacks_json'] = '[]'
    group['war_tags_json'] = json.dumps(rounds)
    assert not saved_final_group_wars(group, wars, '#C2Y', group_removed=True, score_evidence=saved_scores())


def test_ended_saved_reduced_round_group_keeps_prior_behavior():
    group = saved_group('ENDED')
    group['war_tags_json'] = json.dumps([[TAGS[0]], [TAGS[1]]])
    assert saved_final_group_wars(group, saved_wars(), '#C2Y') == frozenset(TAGS[:2])


class RemovedGroupTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.FinalGroupTests.asyncSetUp
    asyncTearDown = fixtures.FinalGroupTests.asyncTearDown
    auth = fixtures.FinalGroupTests.auth
    call = fixtures.FinalGroupTests.call
    revision = fixtures.FinalGroupTests.revision
    signup = fixtures.FinalGroupTests.signup
    base = fixtures.FinalGroupTests.base
    setup_published = fixtures.FinalGroupTests.setup_published
    set_group = fixtures.FinalGroupTests.set_group
    set_war = fixtures.FinalGroupTests.set_war
    sync = fixtures.FinalGroupTests.sync
    account = fixtures.FinalGroupTests.account
    refresh_error = fixtures.FinalGroupTests.refresh_error
    unavailable = staticmethod(fixtures.FinalGroupTests.unavailable)

    async def prepare(self):
        await self.setup_published()
        self.set_group([[tag] for tag in TAGS], state='WAR')
        for tag in TAGS:
            self.set_war(tag)
            fill_war(self.league.wars[tag])
        with patch('cwl_web.participation_sync.datetime', fixtures.CapturedOctober):
            self.assertEqual((await self.sync()).status, 200)
        self.league.war_calls.clear()

    def source(self):
        with self.app['store'].read() as db:
            return dict(db.execute('SELECT * FROM participation_source_results WHERE tag="#P2Y"').fetchone())

    def protected_counts(self):
        with self.app['store'].read() as db:
            return {pool: dict(db.execute(
                "SELECT COUNT(*) AS signups, "
                "COALESCE(SUM(r.assigned_clan_tag IS NOT NULL),0) AS assigned, "
                "COALESCE(SUM(r.kept),0) AS locks FROM signups s "
                "LEFT JOIN roster_entries r ON r.season_id=s.season_id AND r.tag=s.tag "
                "WHERE s.season_id=? AND s.pool=?", (self.sid, pool),
            ).fetchone()) for pool in ('main', 'lazy')}

    async def test_404_recovers_complete_results_without_rewriting_original_observations(self):
        await self.prepare()
        protected = self.protected_counts()
        self.assertFalse(self.source()['complete'])
        with self.app['store'].read() as db:
            before = {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table)]
                      for table in ('participation_group_observations', 'participation_war_observations',
                                    'participation_war_fetches', 'bonus_allowance_wars')}
        row, data, result = await self.refresh_error(self.unavailable())
        self.assertEqual(row['display_status']['label'], 'Final results saved')
        self.assertEqual(result['failures'], [])
        self.assertEqual(data['sync']['status'], 'complete')
        source = self.source()
        self.assertEqual((source['attacks'], source['stars'], source['status'], source['complete']), (7, 21, 'complete', 1))
        self.assertEqual(source['warning'], 'Final results saved')
        self.assertEqual(self.league.war_calls, [])
        with self.app['store'].read() as db:
            self.assertEqual(before, {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table)] for table in before})
        self.assertEqual(self.protected_counts(), protected)
        print(json.dumps({'protected_counts_before': protected,
                          'protected_counts_after': self.protected_counts()}, sort_keys=True))

    async def test_changed_assignment_recalculates_from_new_clans_saved_wars(self):
        await self.prepare()
        old = self.source()
        with self.app['store'].tx() as db:
            db.execute("UPDATE roster_entries SET assigned_clan_tag='#J2Y' WHERE season_id=? AND tag='#P2Y'", (self.sid,))
            group = dict(db.execute("SELECT * FROM participation_group_observations WHERE clan_tag='#C2Y'").fetchone())
            db.execute('INSERT INTO participation_group_observations VALUES (?,?,?,?,?,?,?,?)',
                       (self.sid, '2026-10', '#J2Y', '2026-10', 'WAR', group['war_tags_json'],
                        json.dumps(['#P2Y']), group['observed_at']))
            for tag in TAGS:
                db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                           (self.sid, '2026-10', tag, '#J2Y', 'ENDED', 1,
                            json.dumps(full_members(0, 0)), group['observed_at']))
        _, data, result = await self.refresh_error(self.unavailable())
        self.assertEqual(result['failures'], [])
        self.assertEqual(data['sync']['status'], 'complete')
        source = self.source()
        self.assertEqual((source['attacks'], source['stars'], source['complete']), (0, 0, 1))
        self.assertNotEqual(source['roster_token'], old['roster_token'])
        with self.app['store'].read() as db:
            self.assertEqual(source['roster_token'], account_token(working_accounts(db, self.sid)['#P2Y']))
        self.assertEqual(self.league.war_calls, [])

    async def test_non_404_and_wrong_saved_month_do_not_upgrade_early_group(self):
        await self.prepare()
        for status in (403, 429, 503, None):
            with self.subTest(status=status):
                _, _, result = await self.refresh_error(self.unavailable(status))
                self.assertTrue(result['failures'])
                self.assertFalse(self.source()['complete'])
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_group_observations SET season='2026-09'")
        _, _, result = await self.refresh_error(self.unavailable())
        self.assertTrue(result['failures'])
        self.assertFalse(self.source()['complete'])


class ExcludedIncompleteStatusTests(unittest.IsolatedAsyncioTestCase):
    # Reuse the synthetic January setup without inheriting its unrelated tests.
    from test_cwl_main_bonus356 import JanuaryRouteTests as _fixture
    asyncSetUp = _fixture.asyncSetUp
    asyncTearDown = _fixture.asyncTearDown
    auth = _fixture.auth
    call = _fixture.call
    revision = _fixture.revision
    signup = _fixture.signup
    setup_published = _fixture.setup_published
    tags = _fixture.tags
    ready = _fixture.ready
    dump = _fixture.dump
    base = _fixture.base
    january = _fixture.january
    state = _fixture.state
    preview = _fixture.preview
    del _fixture

    async def test_persisted_exclusion_releases_the_only_incomplete_account(self):
        await self.january()
        with self.app['store'].tx() as db:
            db.execute('DELETE FROM bonus_main_war_details WHERE season_id=?', (self.sid,))
        before = await self.state()
        self.assertTrue(before['accounts'][0]['main_rules']['reasons'])
        response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
        self.assertNotEqual((await response.json())['pools']['main'][0]['results_state'], 'captured')
        response = await self.call('PATCH', self.base + '/main-exclusion', self.owner,
                                   json={'tag': '#P2Y', 'reason': 'Reviewed missing final evidence',
                                         'revision': before['revision']})
        self.assertEqual(response.status, 200, await response.text())
        saved = await response.json()
        self.assertEqual(saved['accounts'][0]['main_exclusion']['reason'], 'Reviewed missing final evidence')
        snapshot = self.dump()
        response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual((await response.json())['pools']['main'][0]['results_state'], 'captured')
        self.assertEqual(self.dump(), snapshot)
        response = await self.call('PATCH', self.base + '/main-exclusion', self.owner,
                                   json={'tag': '#P2Y', 'reason': '', 'revision': saved['revision']})
        self.assertEqual(response.status, 200, await response.text())
        response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
        self.assertNotEqual((await response.json())['pools']['main'][0]['results_state'], 'captured')


class December(fixtures.October):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 20, tzinfo=fixtures.timezone.utc)


class MainRemovedPreviewTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = RemovedGroupTests.asyncSetUp
    asyncTearDown = RemovedGroupTests.asyncTearDown
    auth = RemovedGroupTests.auth
    call = RemovedGroupTests.call
    revision = RemovedGroupTests.revision
    signup = RemovedGroupTests.signup
    base = RemovedGroupTests.base
    setup_published = RemovedGroupTests.setup_published
    set_group = RemovedGroupTests.set_group
    set_war = RemovedGroupTests.set_war
    sync = RemovedGroupTests.sync
    account = RemovedGroupTests.account
    refresh_error = RemovedGroupTests.refresh_error
    unavailable = staticmethod(RemovedGroupTests.unavailable)

    async def prepare(self):
        from test_main_bonus_capture355 import detailed_war
        from utils.cwl_bonus_allowance import AllowanceStore
        await self.setup_published()
        response = await self.call('POST', self.base + '/sync-settings', self.owner,
                                   json={'cycle': '2026-12', 'enabled': False})
        self.assertEqual(response.status, 200, await response.text())
        self.set_group([[tag] for tag in TAGS], state='WAR', season='2026-12')
        for tag in TAGS:
            self.set_war(tag)
            fill_war(self.league.wars[tag])
            self.league.wars[tag]['season'] = '2026-12'
        with patch('cwl_web.participation_sync.datetime', December):
            self.assertEqual((await self.sync()).status, 200)
        with self.app['store'].tx() as db:
            owner = AllowanceStore(db, self.sid, '2026-12')
            owner.capture_league('#C2Y', 'Crystal League I', 'fixture')
            for tag in TAGS:
                war = detailed_war()
                war.update(tag=tag, season='2026-12')
                war['clan']['members'][0]['tag'] = '#P2Y'
                war['opponent']['members'][0]['attacks'][0]['defender_tag'] = '#P2Y'
                owner.insert_war_details(tag, war, expected_side_tags=('#C2Y', '#J2Y'))

    async def test_typed_404_unlocks_retrospective_rounds_and_main_automatic_allowance(self):
        from cwl_web.bonus_raffle import _main_rules_context
        from utils.cwl_bonus_allowance import AllowanceStore
        await self.prepare()
        with self.app['store'].read() as db:
            self.assertEqual(_main_rules_context(db, self.sid, '#C2Y')['expected_wars'], 0)
            self.assertEqual(AllowanceStore(db, self.sid, '2026-12').view('#C2Y')['status'], 'pending')
        _, _, result = await self.refresh_error(self.unavailable(), December)
        self.assertEqual(result['failures'], [])
        with self.app['store'].read() as db:
            snapshot = '\n'.join(db.iterdump())
            context = _main_rules_context(db, self.sid, '#C2Y')
            allowance = AllowanceStore(db, self.sid, '2026-12').view('#C2Y')
            self.assertEqual(context['expected_wars'], 7)
            self.assertEqual(context['missing_rounds'], [])
            self.assertEqual((allowance['status'], allowance['total']), ('ready', 2))
            self.assertEqual('\n'.join(db.iterdump()), snapshot)

    async def test_wrong_or_missing_main_proof_cannot_unlock_read_adapters(self):
        from cwl_web.bonus_raffle import _main_rules_context
        from utils.cwl_bonus_allowance import AllowanceStore
        await self.prepare()
        await self.refresh_error(self.unavailable(), December)
        with self.app['store'].read() as db:
            original = dict(db.execute('SELECT * FROM participation_source_results WHERE tag="#P2Y"').fetchone())
        for column, value in (('warning', None), ('complete', 0), ('roster_token', 'old-assignment')):
            with self.subTest(column=column):
                with self.app['store'].tx() as db:
                    db.execute('UPDATE participation_source_results SET warning=?,complete=?,roster_token=?',
                               (original['warning'], original['complete'], original['roster_token']))
                    db.execute(f'UPDATE participation_source_results SET {column}=?', (value,))
                with self.app['store'].read() as db:
                    self.assertEqual(_main_rules_context(db, self.sid, '#C2Y')['expected_wars'], 0)
                    self.assertEqual(AllowanceStore(db, self.sid, '2026-12').view('#C2Y')['status'], 'pending')
        with self.app['store'].tx() as db:
            db.execute('UPDATE participation_source_results SET warning=?,complete=?,roster_token=?',
                       (original['warning'], original['complete'], original['roster_token']))
            db.execute("UPDATE signups SET pool='lazy'")
            identity = working_accounts(db, self.sid)['#P2Y']
            db.execute('UPDATE participation_source_results SET roster_token=?', (account_token(identity),))
            db.execute("UPDATE lineup_rules SET pool='lazy' WHERE tag='#C2Y'")
        with self.app['store'].read() as db:
            self.assertEqual(AllowanceStore(db, self.sid, '2026-12').view('#C2Y')['status'], 'pending')
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_group_observations SET state='ENDED'")
        with self.app['store'].read() as db:
            # Lazy allowance follows the pre-existing group-end rule.
            self.assertEqual(AllowanceStore(db, self.sid, '2026-12').view('#C2Y')['status'], 'ready')


    async def test_truncated_saved_side_cannot_keep_final_source_or_allowance(self):
        from cwl_web.bonus_raffle import _main_rules_context
        from utils.cwl_bonus_allowance import AllowanceStore
        await self.prepare()
        await self.refresh_error(self.unavailable(), December)
        with self.app['store'].tx() as db:
            db.execute('UPDATE participation_war_observations SET attacks_json=? WHERE war_tag=? AND clan_tag=?',
                       (json.dumps({'#P2Y': {'attacks': 1, 'stars': 3}}), TAGS[-1], '#C2Y'))
        _, _, result = await self.refresh_error(self.unavailable(), December)
        self.assertTrue(result['failures'])
        with self.app['store'].read() as db:
            source = db.execute('SELECT complete FROM participation_source_results WHERE tag="#P2Y"').fetchone()
            self.assertFalse(source['complete'])
            self.assertEqual(_main_rules_context(db, self.sid, '#C2Y')['expected_wars'], 0)
            self.assertEqual(AllowanceStore(db, self.sid, '2026-12').view('#C2Y')['status'], 'pending')


@pytest.mark.parametrize('bad', ['absent', 'malformed', 'unknown_size', 'wrong_clan', 'truncated_side'])
def test_early_final_requires_trusted_score_size_and_complete_saved_side(bad):
    scores, wars = saved_scores(), saved_wars()
    if bad == 'absent':
        scores.pop(TAGS[-1])
    elif bad == 'malformed':
        scores[TAGS[-1]] = '{'
    elif bad == 'truncated_side':
        wars[(TAGS[-1], '#C2Y')]['attacks_json'] = json.dumps({'#P2Y': {'attacks': 1, 'stars': 3}})
    else:
        score = json.loads(scores[TAGS[-1]])
        if bad == 'unknown_size':
            score.pop('team_size')
        else:
            score['sides'][0]['tag'] = '#G2Y'
        scores[TAGS[-1]] = json.dumps(score)
    assert not saved_final_group_wars(saved_group(), wars, '#C2Y', group_removed=True, score_evidence=scores)
