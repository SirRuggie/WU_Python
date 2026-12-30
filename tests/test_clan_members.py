"""Membership formatting and deterministic sorting using synthetic inputs only."""
from enum import Enum

import pytest

from utils import clan_members, war_lineup


def player(name, hall=17, weight=145000, role='member', tag=None):
    return dict(name=name, town_hall=hall, weight=weight, role=role, tag=tag or '#' + name)


def render(players, sort='th', owners=None, names=None, **kwargs):
    return '\n'.join(map(str, clan_members.render_parts('Clan', players, sort, owners or {}, names or {}, **kwargs)))


def ordered(text, *names):
    positions = [text.index('**' + name + '**') for name in names]
    assert positions == sorted(positions)


def test_th_sort_high_hall_then_weight_then_name_then_tag():
    rows = [player('low', 16, 200000), player('missing', weight=None),
            player('beta', weight=145000), player('Alpha', weight=145000),
            player('highest', weight=150000)]
    ordered(render(reversed(rows)), 'highest', 'Alpha', 'beta', 'missing', 'low')
    tied = [player('a', tag='#Z'), player('A', tag='#A')]
    assert [p['tag'] for p in sorted(tied, key=lambda p: clan_members._sort_key(p, 'th'))] == ['#A', '#Z']


def test_weight_sort_has_weighted_first_and_missing_by_hall_name():
    rows = [player('missing-low', 15, None), player('weighted-low', 14, 170000),
            player('missing-b', 17, None), player('weighted-high', 18, 145000),
            player('missing-a', 17, None)]
    ordered(render(rows, 'weight'), 'weighted-low', 'weighted-high', 'missing-a', 'missing-b', 'missing-low')


def test_equal_known_weights_finish_on_name_and_tag_without_hall_tiebreak():
    rows = [player('Zoe', 17, 145000), player('Alice', 12, 145000)]
    ordered(render(rows, 'weight'), 'Alice', 'Zoe')
    tied = [player('a', 18, tag='#Z'), player('A', 12, tag='#A')]
    assert [p['tag'] for p in sorted(tied, key=lambda p: clan_members._sort_key(p, 'weight'))] == ['#A', '#Z']


def test_role_normalizes_official_and_enum_spelling_and_orders_groups():
    class Role(Enum):
        co_leader = 'coLeader'

    rows = [player('ordinary'), player('elder', role='admin'),
            player('co', role=Role.co_leader), player('boss', role='leader')]
    text = render(rows, 'role')
    ordered(text, 'boss', 'co', 'elder', 'ordinary')
    assert '### Leader · 1' in text and '### Co-leaders · 1' in text
    assert '### Elders · 1' in text and '### Members · 1' in text
    assert ' · Co · ' not in text and ' · Elder · ' not in text
    assert '**ordinary** · 145k' in text


def test_role_sort_orders_halls_then_weight_and_omits_empty_groups():
    rows = [player('low', 15, 200000, 'elder'), player('missing', 17, None, 'elder'),
            player('high', 17, 100000, 'elder')]
    text = render(rows, 'role')
    ordered(text, 'high', 'missing', 'low')
    assert '### Elders · 3' in text
    assert '### Leader' not in text and '### Members' not in text


@pytest.mark.parametrize('sort,label', list(clan_members.SORT_LABELS.items()))
def test_header_labels_counts_and_emoji_use_shared_owner(monkeypatch, sort, label):
    monkeypatch.setattr(clan_members, 'town_hall_emoji', lambda hall: '<:th17:1>' if hall == 17 else '')
    text = render([player('a'), player('b'), player('c', 16)], sort)
    assert text.startswith('## Clan\n3 of 50 members\n<:th17:1>×2 TH16×1')
    assert '<:th17:1> **a**' in text


def test_weights_and_unlinked_are_explicit():
    text = render([player('known', weight=145500), player('none', weight=None)])
    assert '145.5k · Not linked' in text
    assert 'No weight · Not linked' in text
    assert '#known' not in text and '#none' not in text


def test_all_profiles_clickable_including_leader_and_unresolved_names():
    ids = ['123456789012345678', '223456789012345678', '323456789012345678']
    text = render([player('boss', role='leader')], owners={'#boss': set(ids)},
                  names={ids[0]: 'Leader', ids[1]: '@unknown-user'})
    for uid in ids:
        assert f'](https://discord.com/users/{uid})' in text
    assert '[Leader]' in text
    assert text.count('[Discord profile]') == 2
    assert '<@' not in text and '@unknown-user' not in text


def test_integer_ids_and_departed_name_are_still_clickable():
    text = render([player('a')], owners={'#a': {123456789012345678}},
                  names={123456789012345678: 'Former member'})
    assert '[Former member](https://discord.com/users/123456789012345678)' in text


def test_profile_labels_cannot_inject_links_or_mentions():
    text = render([player('a')], owners={'#a': {'123'}}, names={'123': '[x](https://evil) <@456>'})
    assert '[x](https://evil)' not in text and '<@456>' not in text
    assert text.count('https://discord.com/users/123') == 1


def test_composed_stale_profile_label_cannot_leak_ids_or_unknown_user():
    uid = '123456789012345678'
    text = render([player('a')], owners={'#a': {uid}},
                  names={uid: f'Left <@!{uid}> @unknown-user {uid}'})
    assert f'[Left](https://discord.com/users/{uid})' in text
    assert text.count(uid) == 1 and '@unknown-user' not in text and '<@' not in text


def test_external_newlines_cannot_inject_rows_or_headings():
    text = '\n'.join(clan_members.render_parts('Clan\n## forged', [player('Alice\n**fake**')], 'th', {}, {}))
    assert '\n## forged' not in text and '\n**fake**' not in text
    assert 'Alice ∗∗fake∗∗' in text


def test_non_bmp_names_and_many_links_fit_utf16_budget():
    rows = [player(f'{i:02d}' + '😀' * 38) for i in range(50)]
    owners = {p['tag']: {str(100000000000000000 + i)} for i, p in enumerate(rows)}
    names = {str(100000000000000000 + i): '𝑨' * 40 for i in range(50)}
    parts = clan_members.render_parts('😀' * 40, rows, 'th', owners, names)
    assert all(len(part.encode('utf-16-le')) // 2 <= 3800 for part in parts)
    assert sum(part.count('https://discord.com/users/') for part in parts) == 50


@pytest.mark.parametrize('weight', [True, -1, 500001, '145000', float('nan')])
def test_malformed_weights_are_missing(weight):
    assert 'No weight' in render([player('a', weight=weight)])


def test_names_and_clan_escape_existing_lineup_rule():
    dangerous = '@<`*_>'
    text = '\n'.join(clan_members.render_parts(dangerous, [player(dangerous)], 'th', {}, {}))
    assert '＠‹ˋ∗＿›' in text
    assert dangerous not in text


def test_warnings_precede_members_and_missing_weights_do_not_invent_values():
    warnings = ('Some link sources are unavailable. Links may be missing.',
                'Weights are unavailable. Weight sort may be incomplete.')
    text = render([player('a', weight=None)], 'weight', warnings=warnings)
    assert text.index(warnings[0]) < text.index(warnings[1]) < text.index('**a**')
    assert 'No weight' in text


def test_fifty_rows_are_bounded_and_none_dropped():
    players = [player(f'Player {i:02d} ' + 'x' * 30) for i in range(50)]
    owners = {p['tag']: {str(100000000000000000 + i)} for i, p in enumerate(players)}
    names = {str(100000000000000000 + i): 'Name ' + 'y' * 35 for i in range(50)}
    parts = clan_members.render_parts('Clan', players, 'th', owners, names)
    assert len(parts) > 1 and all(0 < len(part) <= 3800 for part in parts)
    text = '\n'.join(parts)
    for i in range(50):
        assert f'**Player {i:02d} ' in text
        assert text.count(f'https://discord.com/users/{100000000000000000 + i}') == 1


def test_one_very_long_owner_row_keeps_all_links_with_no_split_links():
    ids = {str(100000000000000000 + i) for i in range(150)}
    parts = clan_members.render_parts('Clan', [player('a')], 'th', {'#a': ids}, {})
    assert len(parts) > 2 and all(len(part) <= 3800 for part in parts)
    for uid in ids:
        assert sum(f'[Discord profile](https://discord.com/users/{uid})' in part for part in parts) == 1


def test_lineup_public_helpers_preserve_legacy_default_bytes():
    owners = {'#a': {'1', '2'}}
    assert war_lineup.owner_links(owners, '#a', {'1': 'Known'}) == '[Known](https://discord.com/users/1) · <@2>'
    assert war_lineup._owners(owners, '#a', {'1': 'Known'}) == war_lineup.owner_links(owners, '#a', {'1': 'Known'})
    assert war_lineup._safe('@<`*_>', 20) == war_lineup.safe_text('@<`*_>', 20)


def test_invalid_sort_rejected_and_empty_membership_valid():
    with pytest.raises(ValueError):
        render([], 'unknown')
    assert '0 of 50 members' in render([])


def test_role_labels_are_only_in_other_sorts():
    rows = [player('boss', role='leader'), player('co', role='coLeader'),
            player('elder', role='admin')]
    for sort in ('th', 'weight'):
        text = render(rows, sort)
        assert ' · Leader · ' in text and ' · Co · ' in text and ' · Elder · ' in text
        assert '### ' not in text
    text = render(rows, 'role')
    assert ' · Leader · ' not in text and ' · Co · ' not in text and ' · Elder · ' not in text


def test_role_group_continuation_has_full_total_without_repeated_players():
    rows = [player(f'Player {i:02d} ' + 'x' * 25) for i in range(50)]
    owners = {row['tag']: {str(100000000000000000 + i)} for i, row in enumerate(rows)}
    names = {str(100000000000000000 + i): 'Long Discord name ' + 'y' * 22 for i in range(50)}
    parts = clan_members.render_parts('Clan', rows, 'role', owners, names)
    assert len(parts) > 1
    assert parts[0].groups[0].startswith('### Members · 50\n')
    assert all(part.groups[0].startswith('### Members · 50 (continued)\n') for part in parts[1:])
    text = '\n'.join(map(str, parts))
    assert all(clan_members._units(str(part)) <= 3800 for part in parts)
    for i, row in enumerate(rows):
        assert text.count('**' + row['name'][:40] + '**') == 1
        assert text.count(f'https://discord.com/users/{100000000000000000 + i}') == 1
    assert all(len(group.splitlines()) >= 2 for part in parts for group in part.groups)


def test_new_group_heading_moves_with_first_row_and_is_not_continued(monkeypatch):
    # Lower the budget to put a new role exactly beyond the current part.
    monkeypatch.setattr(clan_members, '_LIMIT', 155)
    rows = [player('Leader ' + 'x' * 25, role='leader'), player('Elder ' + 'y' * 25, role='admin')]
    parts = clan_members.render_parts('Clan', rows, 'role', {}, {})
    assert len(parts) == 2
    assert parts[0].groups[-1].startswith('### Leader · 1\n')
    assert parts[1].groups[0].startswith('### Elders · 1\n')
    assert '(continued)' not in str(parts[1])
    assert all(not str(part).splitlines()[-1].startswith('### ') for part in parts)


def test_role_fifty_long_names_multiple_links_and_astral_text_fit():
    rows = [player(f'{i:02d}' + '😀' * 38, role=('leader', 'coLeader', 'admin', 'member')[i % 4])
            for i in range(50)]
    owners = {row['tag']: {str(100000000000000000 + i * 4 + j) for j in range(4)}
              for i, row in enumerate(rows)}
    names = {uid: '𝑨' * 40 for ids in owners.values() for uid in ids}
    parts = clan_members.render_parts('😀' * 40, rows, 'role', owners, names)
    text = '\n'.join(map(str, parts))
    assert all(clan_members._units(str(part)) <= 3800 for part in parts)
    for uid in names:
        assert text.count(f'https://discord.com/users/{uid}') == 1
    assert sum(str(part).count('**') // 2 for part in parts) == 50


def test_role_one_player_many_profiles_preserves_all_links_and_heading_budget():
    ids = {str(100000000000000000 + i) for i in range(150)}
    parts = clan_members.render_parts('Clan', [player('a')], 'role', {'#a': ids}, {})
    assert len(parts) > 2
    assert str(parts[0]).count('**a**') == 1
    for part in parts:
        assert clan_members._units(str(part)) <= 3800
        assert part.groups[0].startswith('### Members · 1')
        assert not str(part).endswith('(continued)')
    for uid in ids:
        assert sum(f'https://discord.com/users/{uid}' in str(part) for part in parts) == 1


@pytest.mark.parametrize('suffix', ['GMT+5:30', 'GMT+5:45', 'GMT+13', '𝔼𝕊𝕋', 'EST 🇺🇸', ''])
def test_member_nickname_removes_recognized_last_zone(suffix):
    assert clan_members.discord_name('Phoenix | ' + suffix) == 'Phoenix'


def test_member_nickname_preserves_non_zone_and_prior_pipes():
    assert clan_members.discord_name('Bob | Leader') == 'Bob | Leader'
    assert clan_members.discord_name('Bob | Team | GMT+13') == 'Bob | Team'
    assert clan_members.discord_name('Bob') == 'Bob'
    assert clan_members.discord_name('GMT+5:30') == 'GMT+5:30'


def test_single_link_same_normalized_name_links_game_name_once():
    text = render([player('Dragon')], owners={'#Dragon': {'123'}},
                  names={'123': clan_members.DiscordProfile('  𝔻ℝ𝔸𝔾𝕆ℕ | EST')})
    assert '**[Dragon](https://discord.com/users/123)**' in text
    assert text.count('discord.com/users/') == 1
    assert '𝔻ℝ' not in text
    two = render([player('Dragon')], owners={'#Dragon': {'123', '456'}},
                 names={'123': clan_members.DiscordProfile('Dragon')})
    assert '**Dragon**' in two and two.count('discord.com/users/') == 2


def test_departed_status_is_structured_and_nickname_text_is_not_status():
    rows = [player('a'), player('b')]
    text = render(rows, owners={'#a': {'123'}, '#b': {'456'}}, names={
        '123': clan_members.DiscordProfile('Me (not in server)'),
        '456': clan_members.DiscordProfile('Former', in_server=False),
    })
    assert '[Me （not in server）]' in text
    assert '[Not in server](https://discord.com/users/456)' in text


def test_long_discord_label_obeys_budget_when_feasible_and_preserves_url():
    import re
    row = clan_members._row_lines(player('Cheeky', role='coleader'), {'#Cheeky': {'123'}}, {'123': 'VeryLongDiscordName' * 3})[0]
    text = re.sub(r'\[([^]]+)\]\([^)]*\)', r'\1', row).replace('**', '')
    text = text.split(' ', 1)[1]
    assert len(text) <= clan_members.ROW_CHARACTERS
    assert '…](https://discord.com/users/123)' in row
    assert '**Cheeky** · Co · 145k' in row


def test_unavoidable_row_budget_preserves_full_game_and_eight_name_characters():
    game = 'LongestGameName'
    row = clan_members._row_lines(dict(player(game, role='coleader'), no_attack_wars=14),
                                  {'#' + game: {'123'}}, {'123': 'DiscordName' * 5}, sort='missed_wars')[0]
    assert '**' + game + '**' in row
    assert '[DiscordN…](https://discord.com/users/123)' in row
    assert len(game + ' · Co · Missed 14 · DiscordN…') == 44


def test_label_truncation_never_cuts_marks_or_joined_clusters():
    assert clan_members._short_label('abcdefghe\u0301zzzz', 10) == 'abcdefgh…'
    assert clan_members._clusters('a👩\u200d💻b🇺🇸c') == ['a', '👩\u200d💻', 'b', '🇺🇸', 'c']
    assert clan_members._clusters('a\ud83d\ude00b') == ['a', '\ud83d\ude00', 'b']


def test_activity_sort_values_and_ties():
    rows = [dict(player('Unknown', hall=18)),
            dict(player('Later'), quiet_days=16, last_seen_at='2026-12-01T18:00:00Z'),
            dict(player('Older'), quiet_days=16, last_seen_at='2026-12-01T12:00:00Z', last_seen_source='clashperk_seed'),
            dict(player('Today'), quiet_days=0, last_seen_at='2026-12-17T12:00:00Z')]
    text = render(rows, 'last_seen')
    ordered(text, 'Older', 'Later', 'Today', 'Unknown')
    assert '~16d' in text and '<1d' in text and 'No data' in text
    rows = [dict(player('Unknown', hall=18)), dict(player('Missed'), no_attack_wars=1),
            dict(player('Attacked'), no_attack_wars=0)]
    text = render(rows, 'missed_wars')
    ordered(text, 'Missed', 'Attacked', 'Unknown')
    assert 'Missed 1' in text and 'Attacked' in text


@pytest.mark.parametrize('sort', list(clan_members.SORT_LABELS))
def test_fifty_long_rows_fit_message_budgets_in_every_sort(sort):
    rows = [dict(player(f'Player {i:02d} ' + 'x' * 25), quiet_days=i,
                 last_seen_at='2026-12-01T12:00:00Z', no_attack_wars=i % 15) for i in range(50)]
    owners = {row['tag']: {str(100000000000000000 + i)} for i, row in enumerate(rows)}
    names = {uid: 'LongDiscordName' * 3 for ids in owners.values() for uid in ids}
    parts = clan_members.render_parts('Clan', rows, sort, owners, names)
    assert all(clan_members._units(str(part)) <= 3800 for part in parts)
    assert sum(str(part).count('discord.com/users/') for part in parts) == 50
    assert all(sum(str(part).count('**' + row['name'] + '**') for part in parts) == 1 for row in rows)


@pytest.mark.parametrize('game', ['A](/guide)', '[A](/guide)', 'A\\[B](./help)', 'A[Q] ~B~'])
def test_same_name_profile_link_neutralizes_markdown_delimiters(game):
    import re
    from utils.discord_links import profile_label
    text = render([player(game)], owners={'#' + game: {'123'}},
                  names={'123': clan_members.DiscordProfile(game)})
    links = re.findall(r'\[([^\[\]]*)\]\(([^)]+)\)', text)
    assert links == [(profile_label(clan_members._single_line(game, 40), limit=40),
                      'https://discord.com/users/123')]
    assert text.count('](') == 1


def test_unmerged_game_and_clan_text_cannot_add_markdown_links():
    import re
    game = '[Alice](https://example.test)'
    text = '\n'.join(map(str, clan_members.render_parts(game, [player(game)], 'th',
        {'#' + game: {'123'}}, {'123': clan_members.DiscordProfile('Different')})))
    assert re.findall(r'\[[^\[\]]*\]\(([^)]+)\)', text) == ['https://discord.com/users/123']
    assert 'https://example.test' not in text
