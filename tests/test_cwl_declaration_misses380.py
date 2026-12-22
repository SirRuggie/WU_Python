"""Forward-only declaration persistence, account ownership and revision guards."""
import json
import sqlite3
from datetime import datetime, timezone
from unittest.mock import patch
import pytest
from utils.cwl_declaration_misses import SCHEMA, DeclarationConflict, DeclarationMissStore
from cwl_web.participation_sync import _declaration_group_eligible


@pytest.fixture
def db():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    connection.execute('CREATE TABLE seasons(id INTEGER PRIMARY KEY)')
    connection.executemany('INSERT INTO seasons VALUES (?)', [(1,), (2,)])
    connection.executescript(SCHEMA)
    yield connection
    connection.close()


def identity(tag='#P2Y', pool='main'):
    return dict(tag=tag, player_name='Player', pool=pool, assigned_clan_tag='#C2Y', assigned_clan_name='Main')


def test_record_repeat_removal_and_restart_do_not_readd(db):
    owner = DeclarationMissStore(db)
    assert owner.record(1, '2027-01', identity(), '2027-01-12T00:00:00+00:00')
    assert not owner.record(2, '2027-01', identity(pool='lazy'), 'later')
    assert owner.summaries(['#P2Y'])['#P2Y']['count'] == 1
    owner.remove('2027-01', '#P2Y', 1, 'Staff approved leave', 'staff')
    assert not DeclarationMissStore(db).record(1, '2027-01', identity(), 'later')
    assert owner.summaries(['#P2Y'])['#P2Y']['count'] == 0
    row = owner.summaries(['#P2Y'], history=True)['#P2Y']['items'][0]
    assert row['revision'] == 2 and row['removed_at'] and row['remove_reason'] == 'Staff approved leave'
    assert 'removed_by' not in row


def test_next_cycle_warning_is_batched_and_account_scoped(db):
    owner = DeclarationMissStore(db)
    owner.record(1, '2027-01', identity(), 'now')
    owner.record(2, '2027-02', identity(), 'now')
    owner.record(1, '2027-01', identity('#P2L', 'lazy'), 'now')
    values = owner.summaries(['#P2Y', '#P2L', '#P2Q'], before_cycle='2027-02')
    assert values['#P2Y']['months'] == ['2027-01']
    assert values['#P2L']['count'] == 1
    assert values['#P2Q']['count'] == 0
    assert owner.summaries(['#P2Y'], before_cycle='2027-01')['#P2Y']['count'] == 0


@pytest.mark.parametrize('revision,reason', [(True,'valid'), (0,'valid'), (1,''), (1,' '), (1,'x'*501)])
def test_remove_validates_revision_and_reason(db, revision, reason):
    owner = DeclarationMissStore(db)
    owner.record(1, '2027-01', identity(), 'now')
    with pytest.raises(ValueError):
        owner.remove('2027-01', '#P2Y', revision, reason, 'staff')
    assert owner.summaries(['#P2Y'])['#P2Y']['count'] == 1


def test_remove_stale_revision_or_wrong_account_conflicts(db):
    owner = DeclarationMissStore(db)
    owner.record(1, '2027-01', identity(), 'now')
    for tag, revision in [('#P2Y',2),('#P2Q',1)]:
        with pytest.raises(DeclarationConflict):
            owner.remove('2027-01', tag, revision, 'reason', 'staff')


def evidence():
    group = dict(state='ENDED', war_tags_json=json.dumps([['#Y2Y']]), members_json=json.dumps(['#P2Q'] + ['#Q2'+suffix for suffix in ('00','02','08','09','20','22','28','29','80','82','88','89','90','92')]))
    wars = {('#Y2Y','#C2Y'): dict(state='ENDED', ended=1, war_tag='#Y2Y', attacks_json=json.dumps({'#P2Q':dict(attacks=1,stars=3)}))}
    fetched = [('#Y2Y',dict(state='ENDED',end_time='20270112T000000.000Z',clan={'tag':'#C2Y'},opponent={'tag':'#C2L'}),None)]
    return group,wars,fetched


@pytest.mark.parametrize('cutoff,expected', [('2027-01-11T00:00:00+00:00',True),('2027-01-12T00:00:00+00:00',False),('bad',False),('',False)])
def test_rollout_uses_war_end_not_capture_clock(cutoff,expected):
    group,wars,fetched=evidence()
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':cutoff}):
        assert _declaration_group_eligible('#C2Y',group,wars,{'#C2Y'},fetched,{}) is expected


def test_partial_unknown_and_historical_group_fail_closed():
    group,wars,fetched=evidence()
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2027-01-11T00:00:00+00:00'}):
        assert not _declaration_group_eligible('#C2Y',group,{}, {'#C2Y'},fetched,{})
        assert not _declaration_group_eligible('#C2Y',group,wars,set(),fetched,{})
        assert not _declaration_group_eligible('#C2Y',group,wars,{'#C2Y'},[],{})
        assert not _declaration_group_eligible('#C2Y',group,wars,{'#C2Y'},[],{'#C2Y':dict(state='ENDED',observed_at='2027-01-13T00:00:00+00:00')})
        assert _declaration_group_eligible('#C2Y',group,wars,{'#C2Y'},[],{'#C2Y':dict(state='WAR',observed_at='2027-01-13T00:00:00+00:00')})
