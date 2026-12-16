"""Main minimum inheritance is a read fallback with saved-draw isolation."""

from contextlib import closing
import sqlite3

import pytest

from utils.cwl_bonus_raffle_store import RaffleStore


@pytest.fixture
def database():
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript('''
            CREATE TABLE seasons(id INTEGER PRIMARY KEY,status TEXT,history_only INTEGER DEFAULT 0);
            CREATE TABLE participation_sync_settings(season_id INTEGER PRIMARY KEY,cycle TEXT);
            CREATE TABLE manage_campaign_bindings(season_id INTEGER PRIMARY KEY,cycle TEXT);
            CREATE TABLE bonus_raffle_policy(season_id INTEGER,pool TEXT,minimum INTEGER,
                PRIMARY KEY(season_id,pool));
        ''')
        yield db


def season(db, sid, cycle=None, *, minimum=None, status='draft', history_only=0, binding=None):
    db.execute('INSERT INTO seasons VALUES(?,?,?)', (sid, status, history_only))
    if cycle is not None:
        db.execute('INSERT INTO participation_sync_settings VALUES(?,?)', (sid, cycle))
    if binding is not None:
        db.execute('INSERT INTO manage_campaign_bindings VALUES(?,?)', (sid, binding))
    if minimum is not None:
        RaffleStore(db, sid).save_policy('main', minimum)


def test_draft_uses_latest_earlier_month_across_year_rollover(database):
    season(database, 20, '2026-11', minimum=4)
    season(database, 10, '2026-12', minimum=6, status='archived')
    season(database, 1, '2027-01')
    season(database, 30, '2027-02', minimum=2)
    before = '\n'.join(database.iterdump())
    owner = RaffleStore(database, 1)
    assert owner.policies() == {'main': 6, 'lazy': None}
    assert owner.policy_sources() == {'main': '2026-12', 'lazy': None}
    assert '\n'.join(database.iterdump()) == before
    assert database.execute('SELECT COUNT(*) FROM bonus_raffle_policy WHERE season_id=1').fetchone()[0] == 0


def test_target_explicit_zero_wins_and_save_stays_local(database):
    season(database, 1, '2026-12', minimum=6)
    season(database, 2, '2027-01')
    season(database, 3, '2027-02')
    owner = RaffleStore(database, 2)
    assert owner.policies()['main'] == 6
    owner.save_policy('main', 0)
    assert owner.policies()['main'] == 0
    assert owner.policy_sources()['main'] is None
    assert RaffleStore(database, 3).policies()['main'] == 0
    assert RaffleStore(database, 3).policy_sources()['main'] == '2027-01'
    assert [tuple(row) for row in database.execute(
        "SELECT season_id,minimum FROM bonus_raffle_policy WHERE pool='main' ORDER BY season_id"
    )] == [(1, 6), (2, 0)]


def test_no_saved_main_policy_keeps_minimum_unset(database):
    season(database, 1, '2026-12')
    season(database, 2, '2027-01')
    RaffleStore(database, 1).save_policy('lazy', 5)
    assert RaffleStore(database, 2).policies() == {'main': None, 'lazy': None}
    assert RaffleStore(database, 2).policy_sources() == {'main': None, 'lazy': None}


@pytest.mark.parametrize('own', [None, 0, 7])
def test_archived_target_keeps_only_its_own_policy(database, own):
    season(database, 1, '2026-12', minimum=6)
    season(database, 2, '2027-01', minimum=own, status='archived')
    before = '\n'.join(database.iterdump())
    owner = RaffleStore(database, 2)
    assert owner.policies()['main'] == own
    assert owner.policy_sources()['main'] is None
    assert '\n'.join(database.iterdump()) == before


def test_results_month_precedes_campaign_binding_for_target_and_source(database):
    season(database, 1, '2026-10', minimum=4, binding='2026-12')
    season(database, 2, '2026-11', minimum=5)
    season(database, 3, '2026-12', binding='2026-09')
    season(database, 4, binding='2027-01')
    assert RaffleStore(database, 3).policies()['main'] == 5
    assert RaffleStore(database, 3).policy_sources()['main'] == '2026-11'
    assert RaffleStore(database, 4).policies()['main'] == 5
    database.execute("UPDATE participation_sync_settings SET cycle='unknown' WHERE season_id=3")
    assert RaffleStore(database, 3).policies()['main'] is None


def test_unknown_and_same_month_sources_are_not_earlier(database):
    season(database, 1, 'unknown', minimum=4)
    season(database, 2, '2027-01', minimum=5)
    season(database, 3, '2027-01')
    season(database, 4)
    assert RaffleStore(database, 3).policies()['main'] is None
    assert RaffleStore(database, 4).policies()['main'] is None


def test_latest_id_breaks_same_source_month_tie_and_history_only_is_ignored(database):
    season(database, 1, '2026-11', minimum=3)
    season(database, 2, '2026-11', minimum=4)
    season(database, 3, '2026-12', minimum=7, status='archived', history_only=1)
    season(database, 4, '2027-01')
    assert RaffleStore(database, 4).policies()['main'] == 4
    assert RaffleStore(database, 4).policy_sources()['main'] == '2026-11'


def test_lazy_policy_remains_per_season(database):
    season(database, 1, '2026-12', minimum=6)
    season(database, 2, '2027-01')
    RaffleStore(database, 1).save_policy('lazy', 7)
    RaffleStore(database, 2).save_policy('lazy', 4)
    assert RaffleStore(database, 2).policies() == {'main': 6, 'lazy': 4}
    assert RaffleStore(database, 2).policy_sources()['lazy'] is None
