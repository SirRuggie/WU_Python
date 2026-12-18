"""Synthetic notice warning placement and multipart budget regressions."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from utils.discord_components import payload_budget
from utils.strike_notices import render_notice, sample_notice, serialize_notice
from utils.strike_warning import strike_warning

CHANNEL = '123456789012345678'
EVENT = {
    'clan_tag': '#P2Y', 'clan_name': 'Fixture clan', 'opponent_name': 'Fixture opponent',
    'war_end': datetime(2026, 1, 1, tzinfo=timezone.utc), 'strike_limit': 4,
    'help_desk_channel_id': CHANNEL,
}


def selected_rows(counts, *, name='Fixture account'):
    return [{'player_tag': '#P2Y', 'player_name': name, 'town_hall': 16,
             'active_strikes': count} for count in counts]


def notice_body(part):
    children = part[0]['components']
    assert children[1]['type'] == 10
    assert children[2]['type'] == 1
    assert children[2]['components'][0]['label'] == 'My strikes'
    return children[1]['content']


def test_three_marked_rows_share_one_warning_after_all_five_rows():
    rows = selected_rows([3, 2, 3, 1, 3])
    before = deepcopy((EVENT, rows))
    parts = serialize_notice(render_notice(EVENT, rows))
    assert len(parts) == 1
    lines = notice_body(parts[0]).splitlines()
    assert len(lines) == 6
    assert [line.endswith(' ⚠️') for line in lines[:-1]] == [True, False, True, False, True]
    assert lines[-1] == strike_warning(3, 4, CHANNEL)
    assert lines[-1].count('1 more strike') == 1
    assert (EVENT, rows) == before


@pytest.mark.parametrize('counts', [[0, 1, 2], [4, 5], [2] * 60])
def test_unmarked_parts_have_no_warning(counts):
    for part in serialize_notice(render_notice(EVENT, selected_rows(counts))):
        assert '⚠️' not in notice_body(part)
        assert '1 more strike' not in notice_body(part)


@pytest.mark.parametrize('channel', [CHANNEL, None])
def test_changed_limit_and_optional_desk_link_use_shared_copy(channel):
    event = EVENT | {'strike_limit': 6, 'help_desk_channel_id': channel}
    lines = notice_body(serialize_notice(render_notice(event, selected_rows([3, 5, 6])))[0]).splitlines()
    assert [line.endswith(' ⚠️') for line in lines[:-1]] == [False, True, False]
    assert lines[-1] == strike_warning(5, 6, channel)
    assert ('Appeal in' in lines[-1]) == (channel is not None)


def test_warning_is_present_once_only_in_each_part_with_marked_rows():
    counts = [2] * 60
    counts[27] = counts[55] = 3
    parts = serialize_notice(render_notice(EVENT, selected_rows(counts)))
    assert len(parts) == 3
    for index, part in enumerate(parts):
        body = notice_body(part)
        marked = any(line.endswith(' ⚠️') for line in body.splitlines())
        assert body.count('1 more strike = removal.') == int(marked)
        assert marked == (index in [1, 2])
        if marked:
            assert body.splitlines()[-1] == strike_warning(3, 4, CHANNEL)
        count, text = payload_budget(part)
        assert count <= 40 and text <= 4000


def test_sample_notice_contains_marker_and_shared_footer():
    event, rows = sample_notice({'tag': '#P2Y', 'name': 'Fixture clan'},
                              strike_limit=6, help_desk_channel_id=CHANNEL)
    body = notice_body(serialize_notice(render_notice(event, rows, test=True))[0])
    assert body.count('5 active strikes ⚠️') == 1
    assert body.count(strike_warning(5, 6, CHANNEL)) == 1
    assert body.splitlines()[-1] == strike_warning(5, 6, CHANNEL)


def test_first_marked_row_moves_with_its_footer_at_utf16_budget_boundary():
    rows = selected_rows([2] * 25, name='A' * 79 + '😀')
    for row in rows:
        row.update(player_tag='#P2YP2YP2YP2YP2YP2', member_id=123456789012345678)
    plain = serialize_notice(render_notice(EVENT, rows))
    assert len(plain) == 1
    assert 3900 < payload_budget(plain[0])[1] <= 4000
    rows[-1]['active_strikes'] = 3
    parts = serialize_notice(render_notice(EVENT, rows))
    assert len(parts) == 2
    first = notice_body(parts[0]).splitlines()
    last = notice_body(parts[1]).splitlines()
    assert len(first) == 24
    assert all(line.endswith('2 active strikes') for line in first)
    assert '⚠️' not in '\n'.join(first)
    assert len(last) == 2
    assert last[0].endswith('3 active strikes ⚠️')
    assert last[-1] == strike_warning(3, 4, CHANNEL)
    for part in parts:
        count, text = payload_budget(part)
        assert count <= 40 and text <= 4000
