"""Unranked priority and hard ranges use disposable roster stores only."""
from collections import Counter

import pytest

from cwl_web.app import _auto_plan
from test_cwl_auto_place_groups import account, roster


def configure(db, tag, *, minimum=180000, maximum=190000, capacity=15, pool='main'):
    db.execute('UPDATE lineup_rules SET min_weight=?,max_weight=?,capacity=?,pool=? WHERE tag=?',
               (minimum, maximum, capacity, pool, tag))


@pytest.mark.parametrize('heavy,expected', [(23, [15, 8, 0]), (50, [15, 15, 15])])
def test_unranked_fill_before_ranked_any_weight(roster, heavy, expected):
    with roster.tx() as db:
        db.execute('DELETE FROM lineup_rules')
        db.execute('DELETE FROM lineup')
        db.execute('DELETE FROM clans')
        leagues = {}
        for index in range(6):
            tag = f'#C{index}'
            db.execute('INSERT INTO clans(tag,name) VALUES (?,?)', (tag, f'Clan {index}'))
            db.execute('INSERT INTO lineup(season_id,tag) VALUES(1,?)', (tag,))
            db.execute('INSERT INTO lineup_rules(season_id,tag,pool,capacity,min_weight,max_weight) VALUES(1,?,?,?,?,?)',
                       (tag, 'lazy', 30 if index < 3 else 15, None if index < 3 else 180000, None if index < 3 else 190000))
            leagues[tag] = 'Master League II' if index < 3 else 'uNrAnKeD'
        for index in range(70):
            weight = 190000 - index * 100 if index < heavy else 170000 - index * 100
            account(db, f'#P{index:03}', owner=str(index), pool='lazy', weight=weight)
        before = list(db.execute('SELECT * FROM roster_entries'))
        first = _auto_plan(db, 1, leagues=leagues)
        assert first == _auto_plan(db, 1, leagues=leagues)
        plan = {entry['tag']: entry['assigned_clan_tag'] for entry in first[0]}
        counts = Counter(plan.values())
        assert [counts[f'#C{i}'] for i in range(3, 6)] == expected
        assert all(plan[f'#P{i:03}'] == '#C3' for i in range(15))
        assert sum(plan[f'#P{i:03}'] in ('#C0', '#C1', '#C2') for i in range(heavy)) == max(0, heavy - 45)
        assert list(db.execute('SELECT * FROM roster_entries')) == before


def test_member_fitting_siblings_then_weight_split(roster):
    with roster.tx() as db:
        configure(db, '#A')
        for tag, weight in [('#high', 188000), ('#middle', 181000), ('#low', 150000)]:
            account(db, tag, weight=weight)
        plan, skipped, split = _auto_plan(db, 1, leagues={'#A': 'Unranked'})
        assert plan == [{'tag': '#high', 'assigned_clan_tag': '#A'},
                        {'tag': '#middle', 'assigned_clan_tag': '#A'},
                        {'tag': '#low', 'assigned_clan_tag': '#B'}]
        assert skipped == []
        assert split == [{'tag': '#high', 'reason': 'full'}, {'tag': '#low', 'reason': 'weight_rule'},
                         {'tag': '#middle', 'reason': 'full'}]


def test_one_seat_left_then_siblings_move_together(roster):
    with roster.tx() as db:
        configure(db, '#A')
        configure(db, '#B')
        for index in range(14):
            account(db, f'#old{index}', owner=f'old{index}', clan='#A', weight=180000)
        for index, weight in enumerate((188000, 185000, 181000)):
            account(db, f'#new{index}', weight=weight)
        plan = _auto_plan(db, 1, leagues={'#A': 'Unranked', '#B': 'Unranked'})[0]
        assert [item['assigned_clan_tag'] for item in plan] == ['#A', '#B', '#B']


def test_no_minimum_strict_weight_order(roster):
    with roster.tx() as db:
        configure(db, '#A', minimum=None, maximum=None)
        account(db, '#high', owner='one', weight=190000)
        account(db, '#low', owner='one', weight=100000)
        account(db, '#middle', owner='two', weight=180000)
        assert [item['tag'] for item in _auto_plan(db, 1, leagues={'#A': 'Unranked'})[0]] == ['#high', '#middle', '#low']


def test_unranked_over_ranked_anchor_and_reserved_later_anchor(roster):
    with roster.tx() as db:
        configure(db, '#A')
        account(db, '#anchor', clan='#B', weight=180000)
        account(db, '#new', weight=188000)
        assert _auto_plan(db, 1, leagues={'#A': 'Unranked'})[0][0]['assigned_clan_tag'] == '#A'
        configure(db, '#B')
        assert _auto_plan(db, 1, leagues={'#A': 'Unranked', '#B': 'Unranked'})[0][0]['assigned_clan_tag'] == '#B'


def test_anchor_part_a_precedes_heavier_member(roster):
    with roster.tx() as db:
        configure(db, '#A')
        account(db, '#anchor', clan='#A', weight=181000)
        account(db, '#sibling', weight=181000)
        account(db, '#other', owner='other', weight=190000)
        assert [item['tag'] for item in _auto_plan(db, 1, leagues={'#A': 'Unranked'})[0]] == ['#sibling', '#other']


def test_ranked_range_before_any_and_any_anchor_is_retained(roster):
    with roster.tx() as db:
        configure(db, '#B')
        account(db, '#high', weight=188000)
        assert _auto_plan(db, 1, leagues={'#B': 'Gold'})[0][0]['assigned_clan_tag'] == '#B'
        account(db, '#anchor', clan='#A', weight=150000)
        assert _auto_plan(db, 1, leagues={'#B': 'Gold'})[0][0]['assigned_clan_tag'] == '#A'


def test_leaders_and_exclusions_remain_hard_rules(roster):
    with roster.tx() as db:
        configure(db, '#A')
        account(db, '#leader', weight=None)
        account(db, '#ranked-leader', owner='ranked', weight=100000)
        account(db, '#held', owner='held', kept=1, weight=189000)
        account(db, '#filler', owner='filler', weight=189000)
        from utils import roster_player_marks
        roster_player_marks.save(db, '#filler', True, 0, 'fixture')
        plan, skipped, _, _ = _auto_plan(db, 1, leagues={'#A': 'Unranked'},
                                        leaders={'#leader': '#A', '#ranked-leader': '#B'})
        assert plan == [{'tag': '#ranked-leader', 'assigned_clan_tag': '#B', 'leader': True},
                        {'tag': '#leader', 'assigned_clan_tag': '#A', 'leader': True}]
        assert skipped == [{'tag': '#held', 'reason': 'kept'}]
        excluded = _auto_plan(db, 1, excluded_clan_tags={'#A'}, leagues={'#A': 'Unranked'})[0]
        assert all(item['assigned_clan_tag'] != '#A' for item in excluded)


def test_three_fitting_accounts_stay_together(roster):
    with roster.tx() as db:
        configure(db, '#A')
        for index, weight in enumerate((188000, 185000, 181000)):
            account(db, f'#new{index}', weight=weight)
        assert {item['assigned_clan_tag'] for item in _auto_plan(db, 1, leagues={'#A': 'Unranked'})[0]} == {'#A'}


def test_part_a_uses_global_weight_order_for_different_anchored_members(roster):
    with roster.tx() as db:
        configure(db, '#A')
        for index in range(13):
            account(db, f'#old{index}', owner='one' if index == 0 else 'two' if index == 1 else f'old{index}',
                    clan='#A', weight=180000)
        account(db, '#A188', owner='one', weight=188000)
        account(db, '#A181', owner='one', weight=181000)
        account(db, '#B185', owner='two', weight=185000)
        plan = _auto_plan(db, 1, leagues={'#A': 'Unranked'})[0]
        assert [item['tag'] for item in plan if item['assigned_clan_tag'] == '#A'] == ['#A188', '#B185']


def test_later_anchor_reservations_are_bounded_by_available_seats(roster):
    with roster.tx() as db:
        configure(db, '#A')
        configure(db, '#B')
        configure(db, '#L', pool='main')
        for index in range(14):
            account(db, f'#old{index}', owner='one' if index == 0 else f'old{index}',
                    clan='#B', weight=180000)
        for index, weight in enumerate((188000, 187000, 186000)):
            account(db, f'#new{index}', weight=weight)
        plan = _auto_plan(db, 1, leagues={'#A': 'Unranked', '#B': 'Unranked', '#L': 'Master'})[0]
        assert plan == [{'tag': '#new1', 'assigned_clan_tag': '#A'},
                        {'tag': '#new2', 'assigned_clan_tag': '#A'},
                        {'tag': '#new0', 'assigned_clan_tag': '#B'}]


def test_later_reservations_across_members_use_the_highest_fitting_accounts(roster):
    with roster.tx() as db:
        configure(db, '#A')
        configure(db, '#B')
        for index in range(13):
            account(db, f'#old{index}', owner='one' if index == 0 else 'two' if index == 1 else f'old{index}',
                    clan='#B', weight=180000)
        for tag, owner, weight in [('#A188', 'one', 188000), ('#A181', 'one', 181000), ('#B185', 'two', 185000)]:
            account(db, tag, owner=owner, weight=weight)
        plan = _auto_plan(db, 1, leagues={'#A': 'Unranked', '#B': 'Unranked'})[0]
        assert plan == [{'tag': '#A181', 'assigned_clan_tag': '#A'},
                        {'tag': '#A188', 'assigned_clan_tag': '#B'},
                        {'tag': '#B185', 'assigned_clan_tag': '#B'}]


def test_later_no_minimum_host_does_not_reserve_an_anchored_lower_account(roster):
    with roster.tx() as db:
        configure(db, '#A', minimum=180000, maximum=185000)
        configure(db, '#B', minimum=None, maximum=190000)
        configure(db, '#L', minimum=180000, maximum=190000, pool='main')
        for index in range(14):
            account(db, f'#old{index}', owner='one' if index == 0 else f'old{index}',
                    clan='#B', weight=180000)
        account(db, '#anchored180', owner='one', weight=180000)
        account(db, '#other190', owner='other', weight=190000)
        plan = _auto_plan(db, 1, leagues={'#A': 'Unranked', '#B': 'Unranked', '#L': 'Master'})[0]
        assert plan == [{'tag': '#anchored180', 'assigned_clan_tag': '#A'},
                        {'tag': '#other190', 'assigned_clan_tag': '#B'}]
