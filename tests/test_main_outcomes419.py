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
        def counted(owner, sources=None, **kwargs):
            reads.append(tuple(sorted(sources or {})))
            return original(owner, sources, **kwargs)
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


async def _four_war_round_fixture(fixture, *, total=7, fetched_per_ended=4):
    """Model sync's season-wide scanned set without assigning every war to Main."""
    import json
    tags = (await _range_timing_fixture(fixture))[:total]
    other = [[f'#{letter}{suffix}8' for suffix in 'PYL']
             for letter in 'GRJCUVQ'[:total]]
    rounds = [[tag, *other[index]] for index, tag in enumerate(tags)]
    with fixture.app['store'].tx() as db:
        db.execute("UPDATE participation_group_observations SET war_tags_json=? WHERE season_id=? AND clan_tag='#C2Y'",
                   (json.dumps(rounds), fixture.sid))
        for row in rounds[:3]:
            for tag in row[:fetched_per_ended]:
                db.execute("INSERT OR REPLACE INTO participation_war_fetches VALUES(?,'2027-01',?,1,?,'now')",
                           (fixture.sid, tag, json.dumps(['#C2Y', '#J2Y'])))
    return rounds


@pytest.mark.parametrize('total', [5, 7])
def test_full_rounds_ignore_three_other_wars_and_use_saved_round_count(total):
    async def check(fixture):
        await _four_war_round_fixture(fixture, total=total)
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'in_progress'
        assert outcome['completed_wars'] == 3
        assert outcome['total_wars'] == total
        assert outcome['progress_label'] == f'CWL in progress · War 4 of {total}'
        assert outcome['reasons'] == outcome['failures'] == []
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('ended_count', [1, 4])
def test_unknown_own_round_needs_every_real_war_ended_before_one_numbered_gap(ended_count):
    async def check(fixture):
        import json
        rounds = await _four_war_round_fixture(fixture)
        with fixture.app['store'].tx() as db:
            # No own observation/details exist for round 4. The first end proof
            # belongs to another clan and has the same season-wide scanned set.
            order = [*rounds[3][1:], rounds[3][0]]
            for tag in order[:ended_count]:
                db.execute("INSERT OR REPLACE INTO participation_war_fetches VALUES(?,'2027-01',?,1,?,'now')",
                           (fixture.sid, tag, json.dumps(['#C2Y', '#J2Y'])))
        outcome = await _paired_outcome(fixture)
        if ended_count == 1:
            assert outcome['state'] == 'in_progress'
            assert outcome['reasons'] == []
            assert outcome['completed_wars'] == 3
        else:
            assert outcome['state'] == 'missing'
            assert len(outcome['reasons']) == 1
            assert outcome['reasons'][0]['code'] == 'missing_war'
            assert outcome['reasons'][0]['war_number'] == 4
            assert outcome['completed_wars'] == 4
    asyncio.run(fixture_case(check))


def test_zero_placeholder_is_not_a_real_ended_war_or_capture_gap():
    async def check(fixture):
        import json
        rounds = await _four_war_round_fixture(fixture)
        rounds[3] = ['#0']
        with fixture.app['store'].tx() as db:
            db.execute("UPDATE participation_group_observations SET war_tags_json=? WHERE season_id=? AND clan_tag='#C2Y'",
                       (json.dumps(rounds), fixture.sid))
            db.execute("INSERT OR REPLACE INTO participation_war_fetches VALUES(?,'2027-01','#0',1,'[\"#C2Y\"]','now')",
                       (fixture.sid,))
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'in_progress'
        assert outcome['reasons'] == []
        assert outcome['completed_wars'] == 3
    asyncio.run(fixture_case(check))


def test_real_sync_with_active_four_war_rounds_has_matching_saved_outcomes():
    async def check(fixture):
        from cwl_web.participation_sync import sync_season
        from test_cwl_main_bonus_preview import detailed_fixture
        import json
        rounds = await _four_war_round_fixture(fixture)
        group = {
            'season': '2027-01', 'state': 'WAR',
            'rounds': [{'war_tags': row} for row in rounds],
            'clans': [{'tag': '#C2Y', 'members': [{'tag': '#P2Y'}]}],
        }
        wars = {}
        for number, row in enumerate(rounds):
            for index, tag in enumerate(row):
                value = detailed_fixture(tag)
                value.update(season='2027-01', state='ENDED' if number < 3 else 'WAR')
                if index:
                    value['clan']['tag'] = '#G2Y'
                    value['opponent']['tag'] = '#R2Y'
                wars[tag] = value
        async def get_war(tag):
            assert tag in wars
            return deepcopy(wars[tag])
        with patch.object(fixture.providers, 'league_group', AsyncMock(return_value=group), create=True), \
                patch.object(fixture.providers, 'league_war', AsyncMock(side_effect=get_war), create=True):
            await sync_season(fixture.app, fixture.sid, force=True)
        with fixture.app['store'].read() as db:
            fetched = db.execute("SELECT scanned_clans_json FROM participation_war_fetches WHERE season_id=? AND war_tag=?",
                                 (fixture.sid, rounds[0][1])).fetchone()
            assert fetched is not None
            assert '#C2Y' in json.loads(fetched['scanned_clans_json'])
        outcome = await _paired_outcome(fixture)
        assert outcome['state'] == 'in_progress'
        assert outcome['reasons'] == []
        assert outcome['completed_wars'] == 3
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('saved_evidence', ['none', 'totals', 'wars'])
def test_absent_group_is_prewar_only_without_month_evidence(saved_evidence):
    async def check(fixture):
        with fixture.app['store'].tx() as db:
            db.execute('DELETE FROM participation_group_observations WHERE season_id=?', (fixture.sid,))
            if saved_evidence != 'wars':
                for table in ('bonus_allowance_wars', 'bonus_main_war_details',
                              'participation_war_observations', 'participation_war_fetches'):
                    db.execute(f'DELETE FROM {table} WHERE season_id=?', (fixture.sid,))
            if saved_evidence != 'totals':
                db.execute('DELETE FROM participation_source_results WHERE season_id=?', (fixture.sid,))
                db.execute('DELETE FROM participation_records WHERE season_id=?', (fixture.sid,))
        outcome = await _paired_outcome(fixture)
        if saved_evidence == 'none':
            assert outcome['state'] == 'in_progress'
            assert outcome['progress_label'] == 'Before the first war'
            assert outcome['completed_wars'] == 0
            assert outcome['reasons'] == outcome['failures'] == []
        else:
            assert outcome['state'] == 'missing'
            assert outcome['reasons']
    asyncio.run(fixture_case(check))


def test_january_lazy_meets_uses_totals_separately_from_draw_restrictions():
    from cwl_web import bonus_raffle
    from cwl_web.store import SCHEMA
    from utils.cwl_bonus_raffle_store import SCHEMA as RAFFLE_SCHEMA, RaffleStore
    from utils.cwl_bonus_raffle import lazy_eligibility
    from contextlib import closing
    import sqlite3
    base = dict(pool='lazy', assigned_clan_tag='#C2Y', in_current_roster=True,
                source_complete=True, source_status='complete', host_valid=True,
                attacks=4, stars=9, player_name='Synthetic')
    accounts = [
        dict(base, tag='#P2Y', bonus_review={'flags': ['lingering'], 'override_reason': ''}),
        dict(base, tag='#P2P', three_cycle_cooldown=True),
        dict(base, tag='#P2L', already_confirmed_this_cycle=True),
        dict(base, tag='#P2Q'),
        dict(base, tag='#P2G', attacks=None, stars=None, source_complete=False,
             bonus_review={'flags': [], 'override_reason': 'Staff checked missing results'}),
    ]
    state = dict(accounts=accounts, cycle='2027-01', policies={'main': 6}, draws=[],
                 allowances={}, clans=[{'tag': '#C2Y', 'name': 'Synthetic'}],
                 season_status='draft')
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        db.executescript(RAFFLE_SCHEMA)
        with patch.object(bonus_raffle, '_state', return_value=state):
            row = bonus_raffle._bonus_status(db, 1)['pools']['lazy'][0]
        assert row['meets_rule'] == 4
        assert row['eligible'] == sum(lazy_eligibility(account) is None for account in accounts)
        assert row['eligible'] == 2
        for account in accounts:
            single = {**state, 'accounts': [account]}
            with patch.object(bonus_raffle, '_state', return_value=single):
                value = bonus_raffle._bonus_status(db, 1)['pools']['lazy'][0]
            assert value['meets_rule'] == int(account['attacks'] is not None), account
        mixed = deepcopy(accounts[:3] + [accounts[4]])
        mixed[0].update(attacks=4, stars=0)
        mixed[1].update(attacks=3, stars=8)
        mixed[2].update(attacks=2, stars=4, already_confirmed_this_cycle=False, three_cycle_cooldown=True)
        with patch.object(bonus_raffle, '_state', return_value={**state, 'accounts': mixed}):
            value = bonus_raffle._bonus_status(db, 1)['pools']['lazy'][0]
        assert value['meets_rule'] == 2
        older = deepcopy(state)
        older['cycle'] = '2026-12'
        with patch.object(bonus_raffle, '_state', return_value=older):
            old = bonus_raffle._bonus_status(db, 1)['pools']['lazy'][0]
        assert old['meets_rule'] == sum(lazy_eligibility(account) is None for account in accounts)
        assert 'eligible' not in old


def test_main_no_show_never_increases_meets_or_eligible_count():
    async def check(fixture):
        from utils.cwl_working_roster import account_token, working_accounts
        from datetime import datetime, timezone
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        before = (await response.json())['pools']['main'][0]
        await fixture.signup('main', '#Q2Y')
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')", (fixture.sid,))
            token = account_token(working_accounts(db, fixture.sid)['#Q2Y'])
            db.execute("INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) VALUES (?,'2027-01','#Q2Y',NULL,NULL,'no_data',0,?,NULL,?)",
                       (fixture.sid, datetime.now(timezone.utc).isoformat(), token))
        await _paired_outcome(fixture)
        state = await fixture.state()
        no_show = next(row for row in state['accounts'] if row['tag'] == '#Q2Y')
        assert no_show['source_no_show']
        assert no_show.get('main_outcome', {}).get('state') != 'meets_rule'
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        after = (await response.json())['pools']['main'][0]
        assert after['meets_rule'] == before['meets_rule']
        assert after['eligible'] == before['eligible']
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('attacks,stars,complete', [
    (4, 9, False),
    (True, 3, True),
    ('4', 9, True),
    (8, 9, True),
    (4, 22, True),
    (2, 9, True),
])
def test_january_lazy_partial_or_invalid_totals_never_count_as_meeting_rule(attacks, stars, complete):
    from contextlib import closing
    import sqlite3
    from cwl_web import bonus_raffle
    from cwl_web.store import SCHEMA
    from utils.cwl_bonus_raffle_store import SCHEMA as RAFFLE_SCHEMA
    account = dict(tag='#P2Y', pool='lazy', assigned_clan_tag='#C2Y',
                   in_current_roster=True, source_complete=complete,
                   source_status='complete' if complete else 'partial',
                   host_valid=True, attacks=attacks, stars=stars)
    state = dict(accounts=[account], cycle='2027-01', policies={'main': 6},
                 draws=[], allowances={}, clans=[{'tag': '#C2Y', 'name': 'Synthetic'}],
                 season_status='draft')
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        db.executescript(RAFFLE_SCHEMA)
        with patch.object(bonus_raffle, '_state', return_value=state):
            row = bonus_raffle._bonus_status(db, 1)['pools']['lazy'][0]
        assert row['meets_rule'] == 0
        assert row['eligible'] == 0
        if not complete:
            assert row['results_state'] == 'not_checked'
