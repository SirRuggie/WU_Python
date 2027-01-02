"""Display evidence leaves persisted capture and bonus policy inputs intact."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import sqlite3
from unittest.mock import patch

from cwl_web.participation_display import (
    participation_evidence, decorate_participation_accounts,
)

NOW = datetime(2026, 11, 4, 11, tzinfo=timezone.utc)
STAMP = NOW.isoformat()
OLD = '2026-11-03T11:00:00+00:00'


def fixture():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript('''
    CREATE TABLE participation_sync_settings(season_id,cycle,last_checked_at);
    CREATE TABLE participation_group_observations(season_id,cycle,clan_tag,state,war_tags_json,observed_at);
    CREATE TABLE participation_war_observations(season_id,cycle,war_tag,clan_tag,state,ended,observed_at);
    CREATE TABLE participation_war_fetches(season_id,cycle,war_tag,ended,scanned_clans_json,observed_at);
    CREATE TABLE bonus_allowance_wars(season_id,cycle,war_tag);
    ''')
    db.execute('INSERT INTO participation_sync_settings VALUES(1,?,?)', ('2026-11', STAMP))
    for clan in ('#A', '#B'):
        db.execute('INSERT INTO participation_group_observations VALUES(1,?,?,?,?,?)',
                   ('2026-11', clan, 'WAR', json.dumps([['#END'], ['#LIVE'], ['#PREP']]), STAMP))
        for tag, state, ended in (('#END', 'ENDED', 1), ('#LIVE', 'WAR', 0), ('#PREP', 'PREPARATION', 0)):
            db.execute('INSERT INTO participation_war_observations VALUES(1,?,?,?,?,?,?)',
                       ('2026-11', tag, clan, state, ended, OLD if ended else STAMP))
    for tag, ended in (('#END', 1), ('#LIVE', 0), ('#PREP', 0)):
        db.execute('INSERT INTO participation_war_fetches VALUES(1,?,?,?,?,?)',
                   ('2026-11', tag, ended, json.dumps(['#A', '#B']), OLD if ended else STAMP))
    db.execute('INSERT INTO bonus_allowance_wars VALUES(1,?,?)', ('2026-11', '#END'))
    return db


def accounts():
    return [{'tag': '#P', 'assigned_clan_tag': '#A', 'source_status': 'stale',
             'source_complete': False, 'source_attacks': 1, 'source_stars': 3,
             'attacks': 1, 'stars': 3, 'revision': 2}]


def test_sealed_final_war_is_healthy_display_without_changing_raw_inputs_or_database():
    db = fixture()
    before = list(db.iterdump())
    rows = accounts()
    original = deepcopy(rows)
    writes = db.total_changes
    evidence = participation_evidence(db, 1, '2026-11', now=NOW)
    output = decorate_participation_accounts(rows, evidence)
    assert output[0]['display_status'] == {
        'code': 'in_progress', 'label': 'CWL in progress', 'warning': None,
        'failed_clan': False, 'round': 2,
    }
    assert rows == original
    assert {k: v for k, v in output[0].items() if k not in ('display_status', 'did_not_join')} == original[0]
    assert db.total_changes == writes
    assert list(db.iterdump()) == before


def test_active_failure_is_attributed_without_treating_old_check_as_new_failure():
    db = fixture()
    db.execute("UPDATE participation_war_fetches SET observed_at=? WHERE war_tag='#LIVE'", (OLD,))
    evidence = participation_evidence(db, 1, '2026-11', now=NOW)
    assert decorate_participation_accounts(accounts(), evidence)[0]['display_status']['failed_clan'] is True
    later = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
    status = decorate_participation_accounts(accounts(), participation_evidence(db, 1, '2026-11', now=later))[0]['display_status']
    assert status['code'] == 'not_recent'
    assert status['failed_clan'] is False
    assert status['last_check_failed'] is True


def test_old_failure_fact_stays_clan_scoped_without_changing_raw_statuses():
    db = fixture()
    db.execute("UPDATE participation_war_fetches SET observed_at=? WHERE war_tag='#LIVE'", (OLD,))
    later = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
    rows = accounts() + [{**accounts()[0], 'tag': '#NEW', 'source_status': 'never'}]
    before = deepcopy(rows)
    writes = db.total_changes
    result = decorate_participation_accounts(rows, participation_evidence(db, 1, '2026-11', now=later))
    assert result[0]['display_status']['last_check_failed'] is True
    assert result[0]['display_status']['failed_clan'] is False
    assert 'last_check_failed' not in result[1]['display_status']
    assert rows == before
    assert db.total_changes == writes
    healthy = fixture()
    result = decorate_participation_accounts(accounts(), participation_evidence(healthy, 1, '2026-11', now=later))
    assert 'last_check_failed' not in result[0]['display_status']


def test_unsealed_final_result_does_not_fabricate_success():
    db = fixture()
    db.execute('DELETE FROM bonus_allowance_wars')
    status = decorate_participation_accounts(accounts(), participation_evidence(db, 1, '2026-11', now=NOW))[0]['display_status']
    assert status['code'] == 'not_recent'
    assert status['failed_clan'] is False


def test_other_clans_failed_war_does_not_mark_known_healthy_side_failed():
    db = fixture()
    rounds = json.dumps([['#END'], ['#LIVE', '#OTHER'], ['#PREP']])
    db.execute('UPDATE participation_group_observations SET war_tags_json=?', (rounds,))
    db.execute("DELETE FROM participation_war_observations WHERE clan_tag='#B' AND war_tag='#LIVE'")
    db.execute('INSERT INTO participation_war_observations VALUES(1,?,?,?,?,?,?)',
               ('2026-11', '#OTHER', '#B', 'WAR', 0, OLD))
    db.execute('INSERT INTO participation_war_fetches VALUES(1,?,?,?,?,?)',
               ('2026-11', '#OTHER', 0, json.dumps(['#A', '#B']), OLD))
    evidence = participation_evidence(db, 1, '2026-11', now=NOW)
    assert evidence['#A'].failure_reason is None
    assert evidence['#A'].active_wars_current is True
    assert evidence['#B'].failure_reason == 'war_unavailable'
    assert evidence['#B'].active_wars_current is False


def test_final_payload_decoration_preserves_policy_fingerprint_and_saved_snapshot():
    from cwl_web.participation_display import decorate_participation_payload
    from cwl_web.bonuses import _fingerprint
    from utils.cwl_bonus_raffle import eligibility, lazy_eligibility

    db = fixture()
    row = {**accounts()[0], 'source_complete': True, 'attacks': 7, 'stars': 21,
           'in_current_roster': True, 'pool': 'lazy'}
    payload = {'cycle': '2026-11', 'accounts': [row], 'fingerprint': 'existing-reviewed-token',
               'draws': [{'snapshot': {'cycle': '2026-10', 'winners': [row]}}]}
    before = deepcopy(payload)
    fingerprint = _fingerprint(payload)
    changes = db.total_changes
    output = decorate_participation_payload(db, 1, payload, now=NOW)
    assert payload == before
    assert payload['accounts'][0] is row
    assert payload['draws'][0]['snapshot']['winners'][0] is row
    assert output['accounts'][0] is not row
    assert output['accounts'][0] is not output['draws'][0]['snapshot']['winners'][0]
    assert _fingerprint(payload) == fingerprint
    assert output['fingerprint'] == 'existing-reviewed-token'
    assert output['accounts'][0]['display_status']['code'] == 'in_progress'
    assert {k: v for k, v in output['accounts'][0].items() if k not in ('display_status', 'did_not_join')} == row
    assert eligibility(output['accounts'][0], 4) == eligibility(row, 4) is None
    assert lazy_eligibility(output['accounts'][0]) == lazy_eligibility(row) is None
    old = output['draws'][0]['snapshot']['winners'][0]
    assert old['display_status']['code'] == 'not_recent'
    assert {k: v for k, v in old.items() if k not in ('display_status', 'did_not_join')} == row
    assert db.total_changes == changes


def test_fresh_ended_to_active_regression_is_a_named_failure_not_an_old_check():
    db = fixture()
    db.execute("UPDATE participation_war_fetches SET ended=0,observed_at=? WHERE war_tag='#END'", (STAMP,))
    facts = participation_evidence(db, 1, '2026-11', now=NOW)
    assert facts['#A'].failure_reason == 'war_state_regression'
    status = decorate_participation_accounts(accounts(), facts)[0]['display_status']
    assert status['failed_clan'] is True
    assert status['code'] == 'stale'


def test_initial_group_failure_names_only_captured_accounts_not_new_signups():
    db = fixture()
    db.execute("DELETE FROM participation_group_observations WHERE clan_tag='#A'")
    captured = {**accounts()[0], 'source_status': 'unavailable', 'source_attacks': None, 'source_stars': None}
    fresh_signup = {**captured, 'tag': '#NEW', 'source_status': 'never'}
    rows = [captured, fresh_signup]
    facts = participation_evidence(db, 1, '2026-11', now=NOW, accounts=rows)
    output = decorate_participation_accounts(rows, facts)
    assert output[0]['display_status']['failed_clan'] is True
    assert output[0]['display_status']['code'] == 'unavailable'
    assert output[1]['display_status']['failed_clan'] is False
    assert output[1]['display_status']['code'] == 'never'


def test_export_prefixed_status_preserves_columns_nulling_values_and_scope():
    from cwl_web.participation_display import decorate_participation_payload
    db = fixture()
    row = {'tag': '#P', 'assigned_clan_tag': '#A', 'participation_source_status': 'stale',
           'participation_source_complete': False, 'participation_source_attacks': 1,
           'participation_source_stars': 3, 'participation_attacks': 1}
    nulled = {**row, 'tag': '#OLD', 'participation_source_status': None, 'participation_attacks': None}
    payload = {'summary': {'cwl_month': '2026-11'}, 'rows': [row, nulled],
               'columns': ['tag', 'participation_attacks', 'participation_source_status'], 'counts': {'rows': 2}}
    original = deepcopy(payload)
    output = decorate_participation_payload(db, 1, payload, now=NOW)
    assert payload == original
    assert output['rows'][0]['participation_display_status']['code'] == 'in_progress'
    assert 'participation_display_status' not in output['rows'][1]
    assert output['rows'][1] == nulled
    assert output['columns'] == payload['columns'] and output['counts'] == {'rows': 2}
    assert {k: v for k, v in output['rows'][0].items() if k != 'participation_display_status'} == row


def test_accounts_projection_uses_participation_clan_and_consumes_private_raw_evidence():
    from cwl_web.participation_display import decorate_participation_payload
    db = fixture()
    db.execute("UPDATE participation_group_observations SET observed_at=? WHERE clan_tag='#B'", (OLD,))
    row = {'tag': '#P', 'assigned_clan_tag': '#A', 'source_status': 'current',
           'participation_assigned_clan_tag': '#B', 'participation_source_status': 'stale',
           'participation_source_complete': False, 'participation_attacks': None, 'participation_stars': None,
           '_participation_display_source': {'source_attacks': 2, 'source_stars': 5}}
    before = deepcopy(row)
    writes = db.total_changes
    result = decorate_participation_payload(db, 1, {'cycle': '2026-11', 'rows': [row]}, now=NOW)['rows'][0]
    assert result['participation_display_status']['code'] == 'stale'
    assert result['participation_display_status']['failed_clan'] is True
    assert result['assigned_clan_tag'] == '#A'
    assert result['participation_assigned_clan_tag'] == '#B'
    assert result['source_status'] == 'current'
    assert result['participation_attacks'] is None and result['participation_stars'] is None
    assert '_participation_display_source' not in result
    assert row == before
    assert db.total_changes == writes


def test_manual_bonus_warning_words_change_after_policy_without_removing_reason_gate():
    from cwl_web.participation_display import decorate_participation_payload
    db = fixture()
    row = {**accounts()[0], 'player_name': 'Fixture', 'eligibility_reason': 'Meets configured rules'}
    warning = '#P Fixture: Meets configured rules; source stale / incomplete'
    payload = {'cycle': '2026-11', 'selected': [row], 'warnings': [warning],
               'blocking_reasons': ['Add a reason for Fixture'], 'can_confirm': False,
               'fingerprint': 'raw-policy-fingerprint'}
    before = deepcopy(payload)
    output = decorate_participation_payload(db, 1, payload, now=NOW)
    assert payload == before
    assert output['warnings'] == ['#P Fixture: Meets configured rules; CWL in progress']
    assert len(output['warnings']) == len(payload['warnings'])
    assert output['blocking_reasons'] == payload['blocking_reasons']
    assert output['can_confirm'] is False
    assert output['fingerprint'] == payload['fingerprint']


def test_weight_source_fields_are_not_participation_accounts():
    from cwl_web.participation_display import decorate_participation_payload
    for weight_status in ('missing', 'current', 'unavailable'):
        db = fixture()
        row = {'tag': '#WEIGHT', 'assigned_clan_tag': '#MISSING',
               'source_status': weight_status, 'source_checked_at': OLD,
               'effective_weight': 123}
        before = deepcopy(row)
        payload = {'cycle': '2026-11', 'rows': [row]}
        writes = db.total_changes
        output = decorate_participation_payload(db, 1, payload, now=NOW)
        assert output == payload
        assert row == before
        assert 'display_status' not in output['rows'][0]
        assert db.total_changes == writes


def test_mixed_export_only_decorates_prefixed_participation_fields():
    from cwl_web.participation_display import decorate_participation_payload
    db = fixture()
    row = {'tag': '#P', 'assigned_clan_tag': '#A', 'source_status': 'unavailable',
           'source_checked_at': OLD, 'effective_weight': None,
           'participation_source_status': 'stale', 'participation_source_complete': False,
           'participation_source_attacks': 1, 'participation_source_stars': 3}
    original = deepcopy(row)
    output = decorate_participation_payload(db, 1, {'cycle': '2026-11', 'rows': [row]}, now=NOW)['rows'][0]
    assert output['source_status'] == 'unavailable'
    assert 'display_status' not in output
    assert output['participation_display_status']['code'] == 'in_progress'
    assert {key: value for key, value in output.items() if key != 'participation_display_status'} == original
    assert row == original


def test_sync_month_mismatch_precedes_saved_failure_and_unchecked_status():
    from cwl_web.participation_display import decorate_participation_payload
    for saved in (True, False):
        db = fixture()
        db.execute("UPDATE participation_war_fetches SET observed_at=? WHERE war_tag='#LIVE'", (OLD,))
        row = accounts()[0]
        row.update(source_status='stale' if saved else 'never',
                   source_attacks=1 if saved else None, source_stars=3 if saved else None)
        original = deepcopy(row)
        output = decorate_participation_payload(db, 1, {
            'cycle': '2026-11', 'sync': {'status': 'season_mismatch'}, 'accounts': [row],
        }, now=NOW)['accounts'][0]
        assert output['display_status']['code'] == 'season_mismatch'
        assert output['display_status']['failed_clan'] is False
        assert output['display_status']['warning'] == 'The CWL month from Clash does not match this month.'
        assert {key: value for key, value in output.items() if key not in ('display_status', 'did_not_join')} == original
        assert row == original


def test_removed_group_score_evidence_is_one_bounded_shared_read():
    db = fixture()
    db.execute('ALTER TABLE participation_group_observations ADD COLUMN season')
    db.execute("UPDATE participation_group_observations SET season='2026-11'")
    db.execute('ALTER TABLE bonus_allowance_wars ADD COLUMN evidence_json')
    db.execute("UPDATE bonus_allowance_wars SET evidence_json='{}'")
    db.execute("INSERT INTO bonus_allowance_wars VALUES(1,'2026-11','#UNRELATED','malformed')")
    rows = [{**accounts()[0], 'assigned_clan_tag': clan,
             'source_warning': 'Final results saved', 'source_complete': True}
            for clan in ('#A', '#B')]
    db.commit()
    db.execute('PRAGMA query_only=ON')
    before = list(db.iterdump())
    statements = []
    mappings = []
    db.set_trace_callback(statements.append)

    def removed(db, sid, cycle, clan, *, score_evidence):
        mappings.append(score_evidence)
        assert score_evidence == {'#END': '{}'}
        return frozenset({'#END'})

    with patch('cwl_web.participation_display.saved_final_group_wars', return_value=frozenset()), patch(
        'cwl_web.participation_display.saved_removed_group_wars', side_effect=removed
    ):
        result = participation_evidence(db, 1, '2026-11', now=NOW, accounts=rows)
    score_reads = [sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json')]
    assert len(score_reads) == 1
    assert 'war_tag IN (' in score_reads[0]
    assert '#UNRELATED' not in score_reads[0]
    assert mappings[0] is mappings[1]
    assert result['#A'].final_results_saved and result['#B'].final_results_saved
    assert list(db.iterdump()) == before


def test_score_payloads_stay_unread_without_a_removed_group_proof():
    for marker, direct in ((False, frozenset()), (True, frozenset({'#END'}))):
        db = fixture()
        db.execute('ALTER TABLE participation_group_observations ADD COLUMN season')
        db.execute("UPDATE participation_group_observations SET season='2026-11'")
        rows = [{**accounts()[0], 'source_complete': True,
                 'source_warning': 'Final results saved' if marker else None}]
        statements = []
        db.set_trace_callback(statements.append)
        with patch('cwl_web.participation_display.saved_final_group_wars', return_value=direct), patch(
            'cwl_web.participation_display.saved_removed_group_wars'
        ) as removed:
            participation_evidence(db, 1, '2026-11', now=NOW, accounts=rows)
        assert not any('evidence_json' in sql for sql in statements)
        removed.assert_not_called()
