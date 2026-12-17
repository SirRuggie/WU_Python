"""Fixture coverage for grouped strike DM formatting under Discord's size limit."""
import re
from datetime import datetime, timedelta, timezone

from utils.strike_dm_rules import REMOVAL_LINE
from utils.strike_dms import render_dm
from utils.strike_warning import strike_warning


WAR_END = datetime(2026, 12, 16, 17, tzinfo=timezone.utc)
EVENT = {
    'clan_name': 'Juniper Hall',
    'opponent_name': 'Amber Coast',
    'war_end': WAR_END,
    'strike_limit': 4,
    'help_desk_channel_id': '100000000000000001',
}


def group(size, name_suffix=''):
    return [
        {'player_tag': f'#P{index:02d}', 'player_name': f'Account {index:02d}{name_suffix}',
         'active_strikes': 3, 'expires_at': WAR_END + timedelta(days=60)}
        for index in range(size)
    ]


def test_small_group_keeps_full_quoted_blocks():
    rendered = render_dm(EVENT, group(2))
    assert rendered.startswith('## ⚠️ 2 new strikes · Juniper Hall\n')
    assert '> **Account 00**' in rendered
    assert '> **Account 01**' in rendered
    assert '> `#P00` · Active strikes:' in rendered
    assert r'\#P00' not in rendered
    assert rendered.count('Missed both attacks') == 2
    assert rendered.count('Active strikes: **3 of 4**') == 2


def test_unexpected_tag_cannot_break_the_code_span():
    row = {**group(1)[0], 'player_tag': '#P`<@123>'}
    rendered = render_dm(EVENT, [row])
    assert '‹＠123›' in rendered
    assert '<@' not in rendered
    assert '` · Active strikes:' not in rendered


def test_large_group_fits_all_accounts_on_compact_escaped_lines():
    rendered = render_dm(EVENT, group(15, ' *rank*'))
    lines = rendered.splitlines()
    assert lines[0] == '## ⚠️ 15 new strikes · Juniper Hall'
    assert lines[1] == r'> Account 00 \*rank\* \#P00 · 3 active'
    assert lines[15] == r'> Account 14 \*rank\* \#P14 · 3 active'
    assert lines[16:] == [strike_warning(3, 4, EVENT['help_desk_channel_id']), f'-# {REMOVAL_LINE}']
    assert 'more · see My strikes' not in rendered


def test_utf16_overflow_preserves_whole_lines_and_exact_remaining_count():
    emoji = '🛡' * 25
    count = 40
    rendered = render_dm(EVENT, group(count, emoji))
    lines = rendered.splitlines()
    assert len(rendered.encode('utf-16-le')) // 2 <= 2000
    assert lines[0] == f'## ⚠️ {count} new strikes · Juniper Hall'
    visible = lines[1:-3]
    assert 0 < len(visible) < count
    for index, line in enumerate(visible):
        assert line == rf'> Account {index:02d}{emoji} \#P{index:02d} · 3 active'
    assert re.fullmatch(r'> \+\d+ more · see My strikes', lines[-3])
    assert lines[-3] == f'> +{count - len(visible)} more · see My strikes'
    assert lines[-2:] == [strike_warning(3, 4, EVENT['help_desk_channel_id']), f'-# {REMOVAL_LINE}']
    next_line = rf'> Account {len(visible):02d}{emoji} \#P{len(visible):02d} · 3 active'
    longer = '\n'.join([*lines[:-3], next_line, f'> +{count - len(visible) - 1} more · see My strikes', *lines[-2:]])
    assert len(longer.encode('utf-16-le')) // 2 > 2000
