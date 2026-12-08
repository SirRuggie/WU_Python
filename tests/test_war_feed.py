"""Offline official-war and final Discord payload contract checks."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
import re

import pytest

from utils import war_feed
from utils.discord_components import payload_budget
from utils.war_time import utc, war_identity


def official_war(*, count=0, size=5, cwl=False):
    limit = 1 if cwl else 2
    def side(prefix):
        return NS(tag=f'#{prefix}', name=f'{prefix} Clan', stars=0, destruction=0,
                  attacks_used=0, members=[NS(tag=f'#{prefix}{i}', name=f'Player {i}',
                  map_position=i, town_hall=19, attacks=[]) for i in range(1, size + 1)])
    ours, theirs = side('P'), side('Q')
    for index in range(count):
        member = ours.members[index // limit]
        member.attacks.append(NS(attacker_tag=member.tag,
            defender_tag=theirs.members[index % size].tag, stars=3,
            destruction=100, order=index + 1))
    ours.attacks_used = count
    ours.stars = min(size, count) * 3
    ours.destruction = min(size, count) * 100 / size
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return NS(state='inWar', clan=ours, opponent=theirs, team_size=size,
              attacks_per_member=limit, start_time=NS(time=start),
              end_time=NS(time=start + timedelta(days=1)), is_cwl=cwl,
              war_tag='#WAR' if cwl else None)


def texts(payload):
    result = []
    for component in payload:
        if component['type'] == 10:
            result.append(component['content'])
        result.extend(texts(component.get('components', [])))
    return result


@pytest.mark.parametrize(('count', 'pages'), [(0, 1), (1, 1), (25, 1), (26, 2), (50, 2), (51, 3), (100, 4)])
def test_whole_attacks_page_in_order_and_footer_only_last(count, pages):
    data = war_feed.snapshot(official_war(count=count, size=50), '#P')
    payload = war_feed.serialize_board(war_feed.render_board(data))
    assert len(payload) == pages
    lines = []
    for index, part in enumerate(payload):
        count_components, characters = payload_budget(part)
        assert count_components <= 40 and characters <= 4000
        children = part[0]['components']
        assert any(child['type'] == 12 for child in children) == (index == pages - 1)
        assert any(child['type'] == 1 for child in children) == (index == 0)
        lines.extend(line for text in texts(part) for line in text.splitlines() if ' → ' in line)
    assert len(lines) == count
    assert lines == [war_feed._attack_line(attack) for attack in data['attacks']]
    assert all(len([line for text in texts(part) for line in text.splitlines() if ' → ' in line]) <= 25 for part in payload)


@pytest.mark.parametrize('count', [1, 25, 26, 100])
def test_map_positions_cannot_be_markdown_ordered_lists_in_any_part(count):
    data = war_feed.snapshot(official_war(count=count, size=50), '#P')
    payload = war_feed.serialize_board(war_feed.render_board(data))
    for attack in data['attacks']:
        assert not re.match(r'^\s*\d+[.)]\s', war_feed._attack_line(attack))
    for part in payload:
        for content in texts(part):
            assert all(not re.match(r'^\s*\d+[.)]\s', line) for line in content.splitlines())


def test_repeated_attacker_and_continuation_keep_real_map_positions():
    data = war_feed.snapshot(official_war(count=26, size=50), '#P')
    data['attacks'][0].update(position=8, defender_position=1)
    data['attacks'][1].update(position=8, defender_position=1)
    data['attacks'][25].update(position=23, defender_position=1)
    payload = war_feed.serialize_board(war_feed.render_board(data))
    first = [line for content in texts(payload[0]) for line in content.splitlines() if ' → ' in line]
    continued = [line for content in texts(payload[1]) for line in content.splitlines() if ' → ' in line]
    assert first[0].startswith('#8 ') and first[1].startswith('#8 ')
    assert all(' → #1 ' in line for line in first[:2])
    assert continued[0].startswith('#23 ') and ' → #1 ' in continued[0]


@pytest.mark.parametrize('positions', [[1, 2, 4, 5, 7], [3, 9, 12, 20, 31]])
def test_sparse_official_positions_render_as_map_ranks(positions):
    war = official_war(count=10)
    for side in (war.clan, war.opponent):
        for member, raw_position in zip(side.members, positions):
            member.map_position = raw_position
        side.members.reverse()
    data = war_feed.snapshot(war, '#P')
    assert [member['position'] for member in data['members']] == list(range(1, 6))
    assert [member['tag'] for member in data['members']] == [f'#P{i}' for i in range(1, 6)]
    assert 'raw_position' not in data['members'][0]
    payload = war_feed.serialize_board(war_feed.render_board(data))
    lines = [line for content in texts(payload[0]) for line in content.splitlines() if ' → ' in line]
    assert {int(re.match(r'#(\d+)', line)[1]) for line in lines} == set(range(1, 6))
    for attack, line in zip(data['attacks'], lines):
        assert line.startswith(f"#{attack['position']} ")
        assert f" → #{attack['defender_position']} " in line


@pytest.mark.parametrize('position', [None, True, False, 0, -1, '3', 1.5, []])
@pytest.mark.parametrize('side_name', ['clan', 'opponent'])
def test_invalid_map_positions_still_fail(position, side_name):
    war = official_war()
    getattr(war, side_name).members[2].map_position = position
    with pytest.raises(war_feed.MapPositionError) as caught:
        war_feed.snapshot(war, '#P')
    assert caught.value.side == side_name


def test_bson_map_positions_use_rank_and_reject_duplicates():
    from bson.int64 import Int64
    war = official_war()
    for side in (war.clan, war.opponent):
        for member in side.members:
            member.map_position = Int64(member.map_position * 3)
    assert [member['position'] for member in war_feed.snapshot(war, '#P')['members']] == list(range(1, 6))
    war.clan.members[2].map_position = Int64(3)
    with pytest.raises(ValueError):
        war_feed.snapshot(war, '#P')


@pytest.mark.parametrize(('earned', 'new', 'expected'), [
    (1, 1, '◈★☆'), (0, 3, '★★★'), (2, 1, '◈◈★'),
    (1, 0, '◈☆☆'), (0, 0, '☆☆☆'),
])
def test_attack_stars_show_already_earned_then_new_then_unearned(earned, new, expected):
    attack = war_feed.snapshot(official_war(count=1), '#P')['attacks'][0]
    attack.update(earned_stars=earned, new_stars=new, stars=earned + new)
    assert f' {expected} · ' in war_feed._attack_line(attack)


def test_dashboard_sample_payload_uses_the_same_unambiguous_attack_format():
    from cwl_web.war_feed import sample_messages

    sample = war_feed.sample_snapshot('Fixture Clan', scenario='part2')
    messages = sample_messages({'name': 'Fixture Clan'}, 'part2')
    assert [message['components'] for message in messages] == war_feed.serialize_board(war_feed.render_board(sample))
    lines = [line for message in messages for content in texts(message['components'])
             for line in content.splitlines()]
    attacks = [line for line in lines if ' → ' in line]
    assert len(attacks) == 26
    assert all(line.startswith('#') and ' → #' in line for line in attacks)
    assert '-# Stars: ★ new · ◈ already earned · ☆ not earned' in lines


def test_new_stars_follow_best_previous_hit_not_accumulated_attack_stars():
    war = official_war(count=4)
    for index, member in enumerate(war.clan.members[:2]):
        for offset, attack in enumerate(member.attacks):
            attack.defender_tag = '#Q1'
            attack.stars = [1, 1, 3, 2][index * 2 + offset]
    data = war_feed.snapshot(war, '#P')
    assert [(hit['new_stars'], hit['earned_stars']) for hit in data['attacks']] == [(1, 0), (0, 1), (2, 1), (0, 2)]
    assert data['attacks'][2]['triple'] is True
    assert '◈★★' in war_feed._attack_line(data['attacks'][2])


def test_snapshot_selects_opponent_side_and_keeps_score_totals():
    war = official_war(count=2)
    data = war_feed.snapshot(war, '#Q')
    assert data['tag'] == '#Q' and data['opponent_tag'] == '#P'
    assert data['attacks'] == [] and data['opponent_attacks_used'] == 2
    assert data['opponent_stars'] == 6 and data['opponent_destruction'] == 40


@pytest.mark.parametrize('scenario', ['prep', 'part2', 'end'])
def test_rendered_parts_omit_redundant_defense_line(scenario):
    data = war_feed.sample_snapshot('Fixture Clan', scenario=scenario)
    parts = war_feed.serialize_board(war_feed.render_board(data))
    for part in parts:
        content = '\n'.join(texts(part))
        assert 'given up' not in content
        assert 'triples allowed' not in content


@pytest.mark.parametrize('fault', ['partial', 'count', 'duplicate-position', 'foreign-attacker', 'foreign-defender', 'duplicate-order', 'bad-time', 'nan'])
def test_incomplete_or_malformed_official_response_is_rejected(fault):
    war = official_war(count=2)
    if fault == 'partial': war.clan.members.pop()
    if fault == 'count': war.clan.attacks_used += 1
    if fault == 'duplicate-position': war.clan.members[1].map_position = 1
    if fault == 'foreign-attacker': war.clan.members[0].attacks[0].attacker_tag = '#FOREIGN'
    if fault == 'foreign-defender': war.clan.members[0].attacks[0].defender_tag = '#FOREIGN'
    if fault == 'duplicate-order': war.clan.members[0].attacks[1].order = 1
    if fault == 'bad-time': war.end_time = war.start_time
    if fault == 'nan': war.clan.destruction = float('nan')
    with pytest.raises(ValueError): war_feed.snapshot(war, '#P')


def test_preparation_opponent_details_and_unavailable_card():
    war = official_war()
    war.state = 'preparation'
    card = war_feed.opponent_card(NS(level=25, war_wins=123, war_win_streak=4,
        location=NS(name='International'), war_league=NS(name='Champion I'), public_war_log=False))
    data = war_feed.snapshot(war, '#P')
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data, card))[0]))
    for expected in ['War declared', '5 vs 5', 'Battle day <t:', 'Clan level: 25', 'War wins: 123', 'Win streak: 4', 'International', 'Champion I', 'War log: Private']:
        assert expected in content
    assert 'No attacks yet' not in content
    assert war_feed.opponent_card(None) is None
    assert 'Opponent details not available.' in '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data))[0]))


def test_cwl_round_and_single_attack_allowance():
    war = official_war(count=5, cwl=True)
    data = war_feed.snapshot(war, '#P', round_number=7)
    assert data['limit'] == 1 and data['war_tag'] == '#WAR'
    assert all(member['used'] == 1 for member in data['members'])
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data))[0]))
    assert 'CWL · Round 7 of 7' in content and '5/5' in content
    with pytest.raises(ValueError): war_feed.snapshot(war, '#P', round_number=8)
    war.war_tag = None
    with pytest.raises(ValueError): war_feed.snapshot(war, '#P')


@pytest.mark.parametrize(('stars', 'destruction', 'result'), [(3, 50, 'Win'), (0, 0, 'Loss'), (3, 20, 'Tie')])
def test_final_result_and_missed_attacks(stars, destruction, result):
    data = war_feed.snapshot(official_war(count=1), '#P')
    data.update(state='warEnded', stars=stars, destruction=destruction, opponent_stars=3, opponent_destruction=20)
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data))[0]))
    assert f'**{result} ·' in content
    assert 'Final result' in content and 'Missed attacks' in content
    assert 'Player 1 (1 unused)' in content and 'Player 5 (2 unused)' in content
    assert 'Ends <t:' not in content


def test_external_names_cannot_create_mentions_links_or_multiline_attack_rows():
    war = official_war(count=1)
    war.clan.name = '@everyone <@123> **Clan**'
    war.opponent.name = '<@&456> [link](https://bad.invalid)'
    war.clan.members[0].name = '@here <@123>\n`*_'
    data = war_feed.snapshot(war, '#P')
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data))[0]))
    assert '@' not in content and '<@' not in content
    assert '\\*\\*Clan\\*\\*' in content and '\\[link\\]' in content
    assert '\\`\\*\\_' in content
    assert len([line for line in content.splitlines() if ' → ' in line]) == 1


def test_worst_emoji_and_15_character_names_split_earlier_and_measure_utf16(monkeypatch):
    emoji = '<a:' + 'x' * 32 + ':' + '9' * 20 + '>'
    monkeypatch.setattr(war_feed, 'town_hall_emoji', lambda value: emoji)
    data = war_feed.sample_snapshot(scenario='full')
    for attack in data['attacks']:
        attack['name'] = '*' * 15
    payload = war_feed.serialize_board(war_feed.render_board(data))
    assert len(payload) > 4
    assert sum(line.count(' → ') for part in payload for line in texts(part)) == 100
    assert all(count <= 40 and chars <= 4000 for count, chars in map(payload_budget, payload))
    assert payload_budget([{'type': 10, 'content': '💥'}]) == (1, 2)
    assert payload_budget([{'type': 17, 'components': [{'type': 9, 'components': [{'type': 10, 'content': 'x'}], 'accessory': {'type': 2}}]}]) == (4, 1)


def test_th19_and_unknown_th_fallback_and_direct_datetime():
    war = official_war(count=1)
    war.start_time = war.start_time.time.replace(tzinfo=None, microsecond=123456)
    data = war_feed.snapshot(war, '#P')
    assert data['start'].tzinfo == timezone.utc and data['start'].microsecond == 123000
    assert war_feed._attack_line(data['attacks'][0]).count(war_feed.town_hall_emoji(19) or 'TH19') == 2
    data['attacks'][0]['th'] = 99
    assert 'TH99' in war_feed._attack_line(data['attacks'][0])
    assert utc(war.start_time).tzinfo == timezone.utc
    assert war_identity(war.start_time).microsecond == 123000


@pytest.mark.parametrize('scenario', ['prep', 'battle', 'part2', 'full', 'cwl', 'end'])
def test_shared_sample_is_deterministic_and_serializes_without_mutation(scenario):
    sample = war_feed.sample_snapshot(scenario=scenario)
    prior = deepcopy(sample)
    payload = war_feed.serialize_board(war_feed.render_board(sample))
    assert sample == prior == war_feed.sample_snapshot(scenario=scenario)
    assert sum(member['used'] for member in sample['members']) == sample['attacks_used']
    assert sum(member['used'] for member in sample['opponent_members']) == sample['opponent_attacks_used']
    assert all(count <= 40 and chars <= 4000 for count, chars in map(payload_budget, payload))


def test_no_war_or_unrelated_clan_never_produces_board():
    assert war_feed.snapshot(None, '#P') is None
    assert war_feed.render_board(None) == []
    war = official_war()
    with pytest.raises(ValueError): war_feed.snapshot(war, '#OTHER')
    war.state = 'notInWar'
    assert war_feed.snapshot(war, '#P') is None


def test_extracted_helpers_are_the_existing_public_imports():
    from utils import war_reminders, fwa_war_plan_service
    from utils.discord_components import safe
    assert war_reminders.utc is utc
    assert war_reminders.war_identity is war_identity
    assert fwa_war_plan_service.safe is safe


def sdk_war(state, *, friendly=False, cwl=False):
    """Construct the actual installed SDK from synthetic official wire data."""
    import coc
    def side(tag, prefix):
        return dict(tag=tag, name=f'{prefix} Clan', clanLevel=20, attacks=0,
                    stars=0, destructionPercentage=0, members=[
            dict(tag=f'#{prefix}{index}0', name=f'Player {index}', townhallLevel=19,
                 mapPosition=index) for index in range(1, 6)])
    raw = dict(state=state, teamSize=5, attacksPerMember=2,
               preparationStartTime='20261201T000000.000Z' if friendly else '20261130T130000.000Z',
               startTime='20261201T120000.000Z', endTime='20261202T120000.000Z',
               clan=side('#P0LY', 'P'), opponent=side('#Q0LY', 'Q'))
    if state != 'preparation':
        raw['clan']['members'][0]['attacks'] = [dict(attackerTag='#P10', defenderTag='#Q10',
            stars=3, destructionPercentage=100, order=1, duration=180)]
        raw['clan'].update(attacks=1, stars=3, destructionPercentage=20)
    if cwl:
        raw['tag'] = '#P2Q'
    return coc.ClanWar(data=raw, client=None, clan_tag='#P0LY')


@pytest.mark.parametrize('state', ['preparation', 'inWar', 'warEnded'])
@pytest.mark.parametrize('friendly', [False, True])
def test_actual_sdk_state_type_attacks_and_bson_roundtrip(state, friendly):
    from bson import BSON
    from coc.enums import WarState
    war = sdk_war(state, friendly=friendly)
    assert isinstance(war.state, WarState)
    captured = war_feed.snapshot(war, '#P0LY')
    assert type(captured['state']) is str and captured['state'] == state
    assert captured['type'] == ('friendly' if friendly else 'random')
    stored = BSON(BSON.encode(captured)).decode()
    assert stored['state'] == state and stored['type'] == captured['type']
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(captured))[0]))
    assert ('Friendly war' if friendly else 'Regular war') in content
    if state != 'preparation':
        assert len(captured['attacks']) == 1 and captured['attacks'][0]['new_stars'] == 3
    else:
        assert 'War declared' in content and captured['attacks'] == []


def test_actual_sdk_cwl_and_optional_clan_details_are_serializable():
    import coc
    from bson import BSON
    war = sdk_war('inWar', cwl=True)
    captured = war_feed.snapshot(war, '#P0LY', round_number=2)
    assert captured['type'] == 'cwl' and captured['limit'] == 1
    assert BSON(BSON.encode(captured)).decode()['state'] == 'inWar'
    card = war_feed.opponent_card(coc.Clan(data={'tag': '#Q0LY', 'name': 'Opponent'}, client=None))
    assert BSON(BSON.encode(card)).decode() == card
    assert card['location'] is None and card['war_league'] is None
    prep = war_feed.snapshot(sdk_war('preparation'), '#P0LY')
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(prep, card))[0]))
    assert 'War log: Not available' in content


def test_opponent_zero_wins_and_streak_are_displayed_not_dropped():
    data = war_feed.snapshot(sdk_war('preparation'), '#P0LY')
    card = war_feed.opponent_card(NS(level=1, war_wins=0, war_win_streak=0))
    content = '\n'.join(texts(war_feed.serialize_board(war_feed.render_board(data, card))[0]))
    assert 'War wins: 0' in content and 'Win streak: 0' in content
