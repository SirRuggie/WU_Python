"""Gapped CWL map positions become per-side ranks before rule evaluation."""

from copy import deepcopy

import pytest

from utils.cwl_bonus_allowance import final_war_details
from utils.cwl_main_bonus_preview import preview_main_rules
from utils.cwl_map_spots import cwl_map_spots


CLAN_RAW = [*range(1, 20), 21, 22, 23, 25, 26, 32, 33, 35, 38, 40, 41]
OPPONENT_RAW = [*range(1, 25), 26, 28, 31, 34, 36, 39]
ALPHABET = '0289PYLQGRJCUV'
SUFFIXES = [a + b for a in ALPHABET for b in ALPHABET][:30]


def gapped_war(*, defender_spot=25):
    result = {'tag': '#Y2Y', 'state': 'ENDED', 'season': '2026-12', 'team_size': 30}
    for side, prefix, other, raw_values in (
            ('clan', 'P', 'Q', CLAN_RAW), ('opponent', 'Q', 'P', OPPONENT_RAW)):
        result[side] = {
            'tag': '#C2Y' if side == 'clan' else '#J2Y', 'name': side,
            'stars': 90, 'destruction': 100,
            'members': [
                {'tag': '#' + prefix + suffix, 'name': f'{side} player {spot}',
                 'map_position': raw,
                 'attacks': [{'stars': 3, 'destruction_percentage': 100,
                              'defender_tag': '#' + other + suffix}]}
                for spot, (suffix, raw) in enumerate(zip(SUFFIXES, raw_values, strict=True), 1)
            ],
        }
    result['clan']['members'][24]['attacks'][0]['defender_tag'] = '#Q' + SUFFIXES[defender_spot - 1]
    return result


def test_gapped_lineups_rank_each_side_and_resolve_defender_by_rank():
    war = gapped_war(defender_spot=28)
    original = deepcopy(war)
    war['opponent']['members'].reverse()
    details = final_war_details(war)
    assert details['complete'] is True
    for side in ('clan', 'opponent'):
        by_tag = {member['tag']: member for member in details[side]['members']}
        prefix = 'P' if side == 'clan' else 'Q'
        assert [by_tag['#' + prefix + suffix]['map_position'] for suffix in SUFFIXES] == list(range(1, 31))
        assert all('map_position_raw' not in member for member in by_tag.values())
    attacker = next(member for member in details['clan']['members'] if member['tag'] == '#P' + SUFFIXES[24])
    assert attacker['map_position'] == 25
    assert attacker['attacks'][0]['defender_map_position'] == 28
    assert war['clan'] == original['clan']
    assert final_war_details(details) == details


def test_tied_raw_positions_use_tag_order_independent_of_input_order():
    war = gapped_war()
    members = war['clan']['members']
    members[0]['map_position'] = members[1]['map_position']
    forward = final_war_details(war)
    members.reverse()
    reverse = final_war_details(war)
    assert forward['complete'] is True
    assert reverse['complete'] is True
    first_tags = sorted([members[-1]['tag'], members[-2]['tag']])
    for result in (forward, reverse):
        ranks = {member['tag']: member['map_position'] for member in result['clan']['members']}
        assert [ranks[tag] for tag in first_tags] == [1, 2]


@pytest.mark.parametrize('raw', [None, True, 0, -1, 1.5, '41'])
def test_explicit_invalid_raw_never_falls_back_to_a_saved_rank(raw):
    war = gapped_war()
    war['clan']['members'][0].update(map_position_raw=raw, map_position=1)
    details = final_war_details(war)
    assert details['complete'] is False
    assert all(member['map_position'] is None for member in details['clan']['members'])
    assert all(attack['defender_map_position'] is None
               for member in details['opponent']['members'] for attack in member['attacks'])


def test_incomplete_side_cannot_supply_ranks():
    war = gapped_war()
    war['clan']['members'].pop()
    assert cwl_map_spots(war['clan']['members'], 30) == {}
    details = final_war_details(war)
    assert details['complete'] is False
    assert all(member['map_position'] is None for member in details['clan']['members'])


@pytest.mark.parametrize('target,passes', [(22, True), (28, True), (21, False), (29, False)])
def test_preview_range_and_failure_text_use_spots_with_gapped_positions(target, passes):
    player = '#P' + SUFFIXES[24]
    tags = ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']
    wars = {tag: final_war_details(gapped_war(defender_spot=target if index == 0 else 25))
            for index, tag in enumerate(tags)}
    view = {
        'clans': [{'tag': '#C2Y', 'name': 'Fixture Main', 'slots': 4}],
        'policies': {'main': 1}, 'allowances': {},
        'accounts': [{'tag': player, 'player_name': 'Fixture player', 'pool': 'main',
                      'assigned_clan_tag': '#C2Y', 'in_current_roster': True,
                      'source_complete': True, 'source_status': 'complete',
                      'attacks': 5, 'stars': 15}],
    }
    result = preview_main_rules(
        season_id=1, view=view, clan_tag='#C2Y', war_tags=tags, wars=wars,
        observations={}, expected_wars=5, unavailable_wars=[],
    )
    assert result['complete'] is True
    assert bool(result['top_three']) is passes
    if not passes:
        failure, = result['failed_accounts'][0]['failures']
        assert failure['message'] == f'Out of range: #25 attacked #{target}'
        assert failure['attacker_position'] == 25
        assert failure['defender_position'] == target


def test_rank_only_legacy_fixture_remains_complete_and_idempotent():
    war = gapped_war()
    for side in ('clan', 'opponent'):
        for spot, member in enumerate(war[side]['members'], 1):
            member['map_position'] = spot
    details = final_war_details(war)
    assert details['complete'] is True
    assert final_war_details(details) == details
