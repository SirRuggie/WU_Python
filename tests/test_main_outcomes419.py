"""Shared January outcomes use saved fixtures without changing roster state."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock, patch
import pytest
from test_cwl_main_bonus_preview import account, war
from test_main_approval418 import fixture_case
from utils.cwl_main_bonus_preview import _account, main_outcome


def evaluate(*, played=3, missed=False, missing=False, minimum=6):
    tags = [f'#W{i}Y' for i in range(played)]
    wars = {tag: war(attacks=not (missed and i == 1)) for i, tag in enumerate(tags)}
    if missing and tags:
        wars.pop(tags[-1])
    row = account(attacks=played - int(missed), stars=3 * (played - int(missed)),
                  source_complete=False, source_status='in_progress')
    observations = {tag: {'ended': True, 'members': {}} for tag in tags}
    result = _account(row, minimum, '#C2Y', tags, wars, observations,
                      {tag: i + 1 for i, tag in enumerate(tags)}, set(), [],
                      remaining_wars=7 - played)
    return main_outcome(result, completed_wars=played, in_progress=True)


@pytest.mark.parametrize('played', [0, 3, 6])
def test_future_wars_do_not_become_failures_or_missing_results(played):
    result = evaluate(played=played)
    assert result['state'] == 'in_progress'
    assert result['failures'] == result['reasons'] == []
    assert result['progress_label'] == ('Before the first war' if played == 0 else
                                         f'CWL in progress · War {played + 1} of 7')


def test_ended_missed_attack_is_visible_before_group_ends():
    result = evaluate(missed=True)
    assert result['state'] == 'does_not_meet_rule'
    assert any(row['code'] == 'missed_attack' for row in result['failures'])


def test_ended_missing_results_remain_visible():
    result = evaluate(missing=True)
    assert result['state'] == 'missing'
    assert any(row['code'] == 'missing_war' for row in result['reasons'])


def test_minimum_fails_only_when_remaining_wars_cannot_reach_it():
    result = evaluate(missed=True, minimum=7)
    assert any(row['code'] == 'below_minimum' for row in result['failures'])
    assert not any(row['code'] == 'below_minimum' for row in evaluate(minimum=7)['failures'])


def test_real_participation_and_bonus_reply_share_outcome_and_keep_roster():
    async def check(fixture):
        before = fixture.dump()
        bonus = await fixture.state()
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
        assert response.status == 200, await response.text()
        participation = await response.json()
        expected = {row['tag']: row['main_outcome'] for row in bonus['accounts'] if row['pool'] == 'main'}
        assert expected
        assert {row['tag']: row['main_outcome'] for row in participation['accounts'] if row['pool'] == 'main'} == expected
        assert fixture.dump() == before
    asyncio.run(fixture_case(check))


def test_one_detail_load_per_main_clan_and_meets_count_survives_approval():
    async def check(fixture):
        from utils.cwl_bonus_allowance import AllowanceStore
        original = AllowanceStore.saved_war_details
        reads = []
        def counted(owner, sources=None):
            reads.append(tuple(sorted(sources or {})))
            return original(owner, sources)
        with patch.object(AllowanceStore, 'saved_war_details', counted):
            response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
            assert response.status == 200
            await response.read()
        assert len(reads) == 1
        before = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        before = (await before.json())['pools']['main'][0]
        draw = await fixture.saved_draw()
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        after = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        after = (await after.json())['pools']['main'][0]
        assert before['meets_rule'] == after['meets_rule']
        assert after['eligible'] < before['eligible']
        assert after['winners'] > before['winners']
    asyncio.run(fixture_case(check))


def test_outcome_only_attaches_to_new_rule_main_accounts():
    async def check(fixture):
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
        assert response.status == 200
        data = await response.json()
        assert all('main_outcome' not in row for row in data['accounts'] if row['pool'] == 'lazy')
        with fixture.app['store'].tx() as db:
            db.execute("UPDATE participation_sync_settings SET cycle='2026-12' WHERE season_id=?", (fixture.sid,))
        before = fixture.dump()
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
        assert response.status == 200
        assert all('main_outcome' not in row for row in (await response.json())['accounts'])
        assert fixture.dump() == before
    asyncio.run(fixture_case(check))


def test_known_ended_fetch_without_details_is_missing_during_active_group():
    async def check(fixture):
        import json
        with fixture.app['store'].tx() as db:
            group = db.execute('SELECT war_tags_json FROM participation_group_observations WHERE season_id=? AND clan_tag=?',
                               (fixture.sid, '#C2Y')).fetchone()
            tag = json.loads(group['war_tags_json'])[0][0]
            db.execute("UPDATE participation_group_observations SET state='WAR' WHERE season_id=?", (fixture.sid,))
            db.execute('DELETE FROM bonus_main_war_details WHERE season_id=? AND war_tag=?', (fixture.sid, tag))
            db.execute('DELETE FROM participation_war_observations WHERE season_id=? AND war_tag=?', (fixture.sid, tag))
            db.execute("INSERT OR REPLACE INTO participation_war_fetches VALUES(?,'2027-01',?,1,'[\"#C2Y\"]','now')", (fixture.sid, tag))
        data = await fixture.state()
        outcomes = [row['main_outcome'] for row in data['accounts'] if row['pool'] == 'main']
        assert outcomes
        assert all(any(issue['code'] == 'missing_war' for issue in row['reasons']) for row in outcomes)
        assert all(row['progress_label'] for row in outcomes)
    asyncio.run(fixture_case(check))


async def _range_timing_fixture(fixture):
    import json
    tags = [*fixture.tags, '#Y2R', '#Y2J']
    with fixture.app['store'].tx() as db:
        db.execute("UPDATE participation_group_observations SET state='WAR',war_tags_json=? WHERE season_id=? AND clan_tag='#C2Y'",
                   (json.dumps([[tag] for tag in tags]), fixture.sid))
        for table in ('bonus_allowance_wars', 'bonus_main_war_details', 'participation_war_observations', 'participation_war_fetches'):
            for tag in tags[3:]:
                db.execute(f'DELETE FROM {table} WHERE season_id=? AND war_tag=?', (fixture.sid, tag))
        db.execute("UPDATE participation_source_results SET attacks=3,stars=9,complete=0,status='in_progress' WHERE season_id=? AND tag='#P2Y'", (fixture.sid,))
    return tags


def _out_of_range_war(tag, *, state):
    from test_cwl_main_bonus_preview import detailed_fixture
    value = detailed_fixture(tag)
    value.update(season='2027-01', state=state)
    value['clan']['members'][0]['attacks'][0]['defender_tag'] = value['opponent']['members'][-1]['tag']
    return value


async def _paired_outcome(fixture):
    before = fixture.dump()
    forbidden = AsyncMock(side_effect=AssertionError('GET must use saved war evidence'))
    with patch.object(fixture.providers, 'league_war', forbidden, create=True), \
            patch.object(fixture.providers, 'league_group', forbidden, create=True):
        bonus = await fixture.state()
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/participation', fixture.owner)
        assert response.status == 200, await response.text()
        participation = await response.json()
    forbidden.assert_not_awaited()
    left = next(row['main_outcome'] for row in bonus['accounts'] if row['tag'] == '#P2Y')
    right = next(row['main_outcome'] for row in participation['accounts'] if row['tag'] == '#P2Y')
    assert left == right
    assert fixture.dump() == before
    return left


def test_ended_war_two_range_failure_shows_during_war_four_in_both_replies():
    async def check(fixture):
        from utils.cwl_bonus_allowance import AllowanceStore
        tags = await _range_timing_fixture(fixture)
        with fixture.app['store'].tx() as db:
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            owner.capture_war(tags[1], _out_of_range_war(tags[1], state='ENDED'))
            assert tags[1] in owner.saved_war_details()
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'does_not_meet_rule'
        assert outcome['completed_wars'] == 3
        assert outcome['progress_label'] == 'CWL in progress · War 4 of 7'
        assert any(row['code'] == 'out_of_range' and row['war_number'] == 2 for row in outcome['failures'])
        assert outcome['reasons'] == []
    asyncio.run(fixture_case(check))


def test_live_war_four_range_hit_waits_for_saved_final_evidence_in_both_replies():
    async def check(fixture):
        from utils.cwl_bonus_allowance import AllowanceStore
        tags = await _range_timing_fixture(fixture)
        live = _out_of_range_war(tags[3], state='WAR')
        before = fixture.dump()
        with fixture.app['store'].tx() as db:
            assert not AllowanceStore(db, fixture.sid, '2027-01').capture_war(tags[3], live)
        assert fixture.dump() == before
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'in_progress'
        assert outcome['progress_label'] == 'CWL in progress · War 4 of 7'
        assert outcome['failures'] == outcome['reasons'] == []
        final = deepcopy(live)
        final['state'] = 'ENDED'
        with fixture.app['store'].tx() as db:
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            owner.capture_war(tags[3], final)
            assert tags[3] in owner.saved_war_details()
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'does_not_meet_rule'
        assert outcome['completed_wars'] == 4
        assert any(row['code'] == 'out_of_range' and row['war_number'] == 4 for row in outcome['failures'])
        assert outcome['reasons'] == []
    asyncio.run(fixture_case(check))
