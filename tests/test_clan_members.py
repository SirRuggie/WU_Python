"""Membership formatting and deterministic sorting using synthetic inputs only."""
from enum import Enum

import pytest

from utils import clan_members, war_lineup


def player(name, hall=17, weight=145000, role='member', tag=None):
    return dict(name=name, town_hall=hall, weight=weight, role=role, tag=tag or '#' + name)


def render(players, sort='th', owners=None, names=None, **kwargs):
    return '\n'.join(clan_members.render_parts('Clan', players, sort, owners or {}, names or {}, **kwargs))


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
    assert '**Leader**' in text and '**Co-leaders**' in text
    assert '**Elders**' in text and '**Members**' in text
    assert ' · Co-leader · ' in text and ' · Elder · ' in text
    assert '**ordinary** · 145k' in text


def test_role_sort_orders_halls_then_weight_and_omits_empty_groups():
    rows = [player('low', 15, 200000, 'elder'), player('missing', 17, None, 'elder'),
            player('high', 17, 100000, 'elder')]
    text = render(rows, 'role')
    ordered(text, 'high', 'missing', 'low')
    assert '**Elders**' in text
    assert '**Leader**' not in text and '**Members**' not in text


@pytest.mark.parametrize('sort,label', list(clan_members.SORT_LABELS.items()))
def test_header_labels_counts_and_emoji_use_shared_owner(monkeypatch, sort, label):
    monkeypatch.setattr(clan_members, 'town_hall_emoji', lambda hall: '<:th17:1>' if hall == 17 else '')
    text = render([player('a'), player('b'), player('c', 16)], sort)
    assert text.startswith(f'## Clan\n3 of 50 members · Sorted by {label}\n<:th17:1> ×2 · TH16 ×1')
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
