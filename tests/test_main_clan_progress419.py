"""Clan schedule state remains independent from unrelated wars and player order."""
import asyncio
import json
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest

from test_main_approval418 import fixture_case
from test_main_outcomes419 import _paired_outcome, _range_timing_fixture
from test_cwl_main_bonus_preview import detailed_fixture
from utils.cwl_bonus_allowance import AllowanceStore
from utils.cwl_main_bonus_preview import _account, main_outcome


@pytest.mark.parametrize('kind', ['fetch', 'observation', 'score', 'details', 'incomplete_details'])
@pytest.mark.parametrize('own_side', [False, True])
def test_prewar_uses_only_own_saved_clan_evidence(kind, own_side):
    async def check(fixture):
        with fixture.app['store'].tx() as db:
            score = json.loads(db.execute(
                'SELECT evidence_json FROM bonus_allowance_wars WHERE season_id=? LIMIT 1',
                (fixture.sid,)).fetchone()[0])
            details = json.loads(db.execute(
                'SELECT evidence_json FROM bonus_main_war_details WHERE season_id=? LIMIT 1',
                (fixture.sid,)).fetchone()[0])
            for table in ('participation_group_observations', 'participation_war_observations',
                          'participation_war_fetches', 'bonus_allowance_wars', 'bonus_main_war_details'):
                db.execute(f'DELETE FROM {table} WHERE season_id=?', (fixture.sid,))
            db.execute('DELETE FROM participation_source_results WHERE season_id=?', (fixture.sid,))
            db.execute('DELETE FROM participation_records WHERE season_id=?', (fixture.sid,))
            clan = '#C2Y' if own_side else '#G2Y'
            if kind == 'fetch':
                db.execute("INSERT INTO participation_war_fetches VALUES(?,'2027-01','#Y2Y',1,?,'now')",
                           (fixture.sid, json.dumps(['#C2Y', '#G2Y'])))
            elif kind == 'observation':
                db.execute("INSERT INTO participation_war_observations VALUES(?,'2027-01','#Y2Y',?,'ENDED',1,'{}','now')",
                           (fixture.sid, clan))
            elif kind == 'score':
                score['sides'][0]['tag'] = clan
                score['sides'][1]['tag'] = '#J2Y'
                db.execute("INSERT INTO bonus_allowance_wars VALUES(?,'2027-01','#Y2Y',?)",
                           (fixture.sid, json.dumps(score)))
            else:
                details['clan']['tag'] = clan
                details['opponent']['tag'] = '#J2Y'
                if kind == 'incomplete_details':
                    details['clan']['members'] = []
                db.execute("INSERT INTO bonus_main_war_details VALUES(?,'2027-01','#Y2Y',?)",
                           (fixture.sid, json.dumps(details)))
        result = await _paired_outcome(fixture)
        if own_side and kind != 'fetch':
            assert result['state'] == 'missing'
            assert result['reasons']
        else:
            assert result['state'] == 'in_progress'
            assert result['progress_label'] == 'Before the first war'
            assert result['reasons'] == result['failures'] == []
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('failed_tag', ['#P2Y', '#Q2Y'])
def test_clan_progress_does_not_depend_on_first_or_last_player_failure(failed_tag):
    async def check(fixture):
        tags = await _range_timing_fixture(fixture)
        response = await fixture.signup('main', '#Q2Y')
        assert response.status == 200
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')",
                       (fixture.sid,))
            from utils.cwl_working_roster import account_token, working_accounts
            token = account_token(working_accounts(db, fixture.sid)['#Q2Y'])
            db.execute("INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) VALUES (?,'2027-01','#Q2Y',3,9,'in_progress',0,'now',NULL,?)",
                       (fixture.sid, token))
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            for number, tag in enumerate(tags[:3]):
                war = detailed_fixture(tag)
                war['season'] = '2027-01'
                war['clan']['members'][1]['tag'] = '#Q2Y'
                war['opponent']['members'][1]['attacks'][0]['defender_tag'] = '#Q2Y'
                if number == 0:
                    next(row for row in war['clan']['members'] if row['tag'] == failed_tag)['attacks'] = []
                owner.capture_war(tag, war)
                assert tag in owner.saved_war_details()
        forbidden = AsyncMock(side_effect=AssertionError('Status must only read saved evidence'))
        before = fixture.dump()
        with patch.object(fixture.providers, 'league_war', forbidden, create=True), \
                patch.object(fixture.providers, 'league_group', forbidden, create=True):
            state = await fixture.state()
            assert 'main_progress' not in state
            response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
            assert response.status == 200
            status = (await response.json())['pools']['main'][0]
        forbidden.assert_not_awaited()
        assert fixture.dump() == before
        failed = next(row for row in state['accounts'] if row['tag'] == failed_tag)
        assert any(row['code'] == 'missed_attack' for row in failed['main_outcome']['failures'])
        assert status['progress'] == {
            'progress_label': 'CWL in progress · War 4 of 7',
            'completed_wars': 3, 'total_wars': 7, 'results_missing': False,
        }
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('final', [False, True])
@pytest.mark.parametrize('missed', [False, True])
def test_unknown_ended_war_preserves_possible_minimum_only_in_shown_result(final, missed):
    from test_cwl_main_bonus_preview import account, war
    completed = 7 if final else 4
    saved = completed - 1
    tags = [f'#W{number}Y' for number in range(1, completed + 1)]
    wars = {tag: war(attacks=not (missed and index == 0))
            for index, tag in enumerate(tags) if index != 1}
    row = account(attacks=saved - int(missed), stars=3 * (saved - int(missed)),
                  source_complete=final, source_status='complete' if final else 'in_progress')
    observations = {tag: {'ended': True, 'members': {}} for tag in tags}
    strict = _account(row, 7, '#C2Y', tags, wars, observations,
                      {tag: number for number, tag in enumerate(tags, 1)}, set(), [],
                      remaining_wars=None if final else 7 - completed)
    original = deepcopy(strict)
    assert any(reason['code'] == 'below_minimum' for reason in strict['failures'])
    display = _account(row, 7, '#C2Y', tags, wars, observations,
                       {tag: number for number, tag in enumerate(tags, 1)}, set(), [],
                       remaining_wars=None if final else 7 - completed, allow_missing_attacks=True)
    result = main_outcome(display, completed_wars=completed, in_progress=not final)
    assert strict == original
    assert any(reason['code'] == 'missing_war' and reason['war_number'] == 2 for reason in result['reasons'])
    assert result['state'] == ('does_not_meet_rule' if missed else 'missing')
    assert any(reason['code'] == 'missed_attack' for reason in result['failures']) == missed
    assert strict['eligible'] is False


def test_duplicate_missing_reasons_of_one_war_allow_at_most_one_attack():
    from test_cwl_main_bonus_preview import account, war
    tags = [f'#W{number}Y' for number in range(1, 8)]
    wars = {tag: war(player='#P2Y' if number <= 5 else '#R2Y')
            for number, tag in enumerate(tags, 1) if number != 2}
    row = account(attacks=4, stars=12)
    display = _account(row, 6, '#C2Y', tags, wars, {},
                       {tag: number for number, tag in enumerate(tags, 1)}, set(), [2],
                       allow_missing_attacks=True)
    assert any(reason['code'] == 'below_minimum' for reason in display['failures'])


def test_known_attack_with_unknown_star_and_destruction_is_not_counted_twice():
    from test_cwl_main_bonus_preview import account, war
    tags = [f'#W{number}Y' for number in range(1, 8)]
    wars = {tag: war(player='#P2Y' if number <= 6 else '#R2Y')
            for number, tag in enumerate(tags, 1)}
    attack = wars[tags[1]]['clan']['members'][7]['attacks'][0]
    attack.update(stars=None, destruction_percentage=None)
    row = account(attacks=6, stars=15)
    display = _account(row, 7, '#C2Y', tags, wars, {},
                       {tag: number for number, tag in enumerate(tags, 1)}, set(), [],
                       allow_missing_attacks=True)
    assert any(reason['code'] == 'attack_data_incomplete' for reason in display['reasons'])
    assert any(reason['code'] == 'below_minimum' for reason in display['failures'])


@pytest.mark.parametrize('final', [False, True])
def test_two_players_with_unknown_war_keep_missing_and_proven_failure_in_both_replies(final):
    async def check(fixture):
        from utils.cwl_working_roster import account_token, working_accounts
        tags = await _range_timing_fixture(fixture)
        response = await fixture.signup('main', '#Q2Y')
        assert response.status == 200
        completed = 7 if final else 4
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')",
                       (fixture.sid,))
            db.execute("UPDATE bonus_raffle_policy SET minimum=7 WHERE season_id=? AND pool='main'",
                       (fixture.sid,))
            db.execute("UPDATE participation_group_observations SET state=? WHERE season_id=? AND clan_tag='#C2Y'",
                       ('ENDED' if final else 'WAR', fixture.sid))
            accounts = working_accounts(db, fixture.sid)
            for tag, saved in (('#P2Y', completed - 1), ('#Q2Y', completed - 2)):
                db.execute('DELETE FROM participation_source_results WHERE season_id=? AND tag=?',
                           (fixture.sid, tag))
                db.execute("INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) VALUES (?,'2027-01',?,?,?, ?,?,'now',NULL,?)",
                           (fixture.sid, tag, saved, saved * 3,
                            'complete' if final else 'in_progress', int(final), account_token(accounts[tag])))
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            for number, tag in enumerate(tags[:completed], 1):
                if number == 2:
                    for table in ('bonus_allowance_wars', 'bonus_main_war_details', 'participation_war_observations'):
                        db.execute(f'DELETE FROM {table} WHERE season_id=? AND war_tag=?', (fixture.sid, tag))
                else:
                    war = detailed_fixture(tag)
                    war['season'] = '2027-01'
                    war['clan']['members'][1]['tag'] = '#Q2Y'
                    war['opponent']['members'][1]['attacks'][0]['defender_tag'] = '#Q2Y'
                    if number == 1:
                        war['clan']['members'][1]['attacks'] = []
                    owner.capture_war(tag, war)
                    assert tag in owner.saved_war_details()
                db.execute("INSERT OR REPLACE INTO participation_war_fetches VALUES(?,'2027-01',?,1,'[\"#C2Y\"]','now')",
                           (fixture.sid, tag))
        before = fixture.dump()
        bonus = await fixture.state()
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
        assert response.status == 200
        participation = await response.json()
        for payload in (bonus, participation):
            rows = {row['tag']: row for row in payload['accounts']}
            clean = rows['#P2Y']['main_outcome']
            missed = rows['#Q2Y']['main_outcome']
            assert clean['state'] == 'missing'
            assert any(row['code'] == 'missing_war' and row['war_number'] == 2 for row in clean['reasons'])
            assert not any(row['code'] == 'below_minimum' for row in clean['failures'])
            assert missed['state'] == 'does_not_meet_rule'
            assert any(row['code'] == 'missed_attack' for row in missed['failures'])
        # Actual draw eligibility stays strict even when display knows a missing
        # war could supply the final attack.
        assert not next(row for row in bonus['accounts'] if row['tag'] == '#P2Y')['main_rules']['eligible']
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        assert response.status == 200
        progress = (await response.json())['pools']['main'][0]['progress']
        if final:
            assert progress is None
        else:
            assert progress['results_missing'] is True
            assert progress['completed_wars'] == 4
        assert fixture.dump() == before
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('final', [False, True])
@pytest.mark.parametrize('observed_attacks', [0, 1])
def test_missing_details_do_not_recount_an_attack_in_saved_observation(final, observed_attacks):
    from test_cwl_main_bonus_preview import account, war
    completed = 7 if final else 4
    tags = [f'#W{number}Y' for number in range(1, completed + 1)]
    wars = {tag: war(player='#P2Y' if number < completed else '#R2Y')
            for number, tag in enumerate(tags, 1) if number != 2}
    saved = completed - 2 + observed_attacks
    minimum = 7 if observed_attacks else 6
    row = account(attacks=saved, stars=saved * 3,
                  source_complete=final, source_status='complete' if final else 'in_progress')
    observations = {tags[1]: {'ended': True, 'members': {
        '#P2Y': {'attacks': observed_attacks, 'stars': observed_attacks * 3},
    }}}
    display = _account(row, minimum, '#C2Y', tags, wars, observations,
                       {tag: number for number, tag in enumerate(tags, 1)}, set(), [],
                       remaining_wars=None if final else 7 - completed, allow_missing_attacks=True)
    outcome = main_outcome(display, completed_wars=completed, in_progress=not final)
    assert any(reason['code'] == 'missing_war' and reason['war_number'] == 2 for reason in outcome['reasons'])
    assert any(reason['code'] == 'below_minimum' for reason in outcome['failures'])
    assert any(reason['code'] == 'missed_attack' for reason in outcome['failures']) == (observed_attacks == 0)
    assert outcome['state'] == 'does_not_meet_rule'
