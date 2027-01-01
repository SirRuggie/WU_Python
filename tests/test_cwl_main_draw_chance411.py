"""Deterministic top-threshold and weighted Main draw regressions."""
from unittest.mock import patch
import pytest
from utils import cwl_main_bonuses as main
from utils.cwl_bonus_raffle import draw_accounts


def accounts(scores):
    return [dict(tag=f'#{i}', player_name=f'Player {i}', stars=stars,
                 destruction=destruction, multiplier=1 if i == 0 else 5)
            for i, (stars, destruction) in enumerate(scores)]


class Controlled:
    def __init__(self):
        self.calls = []

    def choice(self, tickets):
        self.calls.append([row['tag'] for row in tickets])
        return tickets[0]

    def sample(self, rows, count):
        self.calls.append([row['tag'] for row in rows])
        return rows[:count]


@pytest.mark.parametrize('weight', [1, 2, 5, 10])
def test_shared_helper_accepts_bounded_integer_weights(weight):
    rows = accounts([(10, 50), (9, 40), (8, 30)])
    rows[0]['multiplier'] = weight
    rng = Controlled()
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', return_value=rng):
        winners = draw_accounts(rows, 2)
    assert len({r['tag'] for r in winners}) == 2
    assert rng.calls[0].count('#0') == weight
    assert '#0' not in rng.calls[1]


@pytest.mark.parametrize('weight', [0, 11, -1, 1.5, True, '5', None])
def test_shared_helper_rejects_bad_weights_even_when_everyone_wins(weight):
    rows = accounts([(10, 50)])
    rows[0]['multiplier'] = weight
    with pytest.raises(ValueError):
        draw_accounts(rows, 1)


@pytest.mark.parametrize('count', [0, 1, 2, 3, 4, 5, 6])
def test_equal_scores_shortage_is_equal_chance_and_complete_group_is_retained(count):
    rows = accounts([(10, 50)] * 5 + [(9, 40), (8, 30)])
    rng = Controlled()
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', return_value=rng):
        top, ties, draw = main.selection(rows, count, resolve=True)
    assert len(top) == min(count, 5)
    assert all(row['rank'] == 1 and row['award_type'] == 'top' for row in top)
    assert len(draw) == max(0, count - 5)
    if 0 < count < 5:
        assert rng.calls[0] == [row['tag'] for row in rows[:5]]
        assert ties[0]['spots'] == count
    if count == 5:
        assert not rng.calls


@pytest.mark.parametrize('count,top_count,tie_spots', [(1, 1, 0), (5, 5, 3), (6, 6, 0)])
def test_first_two_then_four_tied_for_third(count, top_count, tie_spots):
    rows = accounts([(12, 80), (11, 70)] + [(10, 60)] * 4 + [(9, 50)])
    rng = Controlled()
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', return_value=rng):
        top, ties, draw = main.selection(rows, count, resolve=True)
    assert len(top) == top_count and not draw
    assert [r['rank'] for r in top[:2]] == list(range(1, min(count, 2) + 1))
    assert all(r['rank'] == 3 for r in top[2:])
    assert sum(t['spots'] for t in ties) == tie_spots


@pytest.mark.parametrize('size,count', [(0, 0), (1, 1), (2, 3), (5, 5), (5, 6)])
def test_enough_for_everyone_never_calls_random(size, count):
    rows = accounts([(10, 50)] * size)
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', side_effect=AssertionError('random')):
        top, ties, draw = main.selection(rows, count, resolve=True)
    assert len(top) == size and not ties and not draw
    assert all(row['award_type'] == 'everyone' for row in top)


def test_no_tie_top_three_then_weighted_draw_and_preview_does_not_draw():
    rows = accounts([(20-i, 80-i) for i in range(12)])
    rows[3]['multiplier'] = 1
    rng = Controlled()
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', side_effect=AssertionError('preview drew')):
        top, ties, pool = main.selection(rows, 9)
    assert len(top) == 3 and not ties and len(pool) == 9
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', return_value=rng):
        top, ties, draw = main.selection(rows, 9, resolve=True)
    assert len(draw) == 6
    assert rng.calls[0].count('#3') == 1
    assert rng.calls[0].count('#4') == 5


def test_legacy_snapshot_keeps_cooldown_text_and_modern_results_labels():
    row = dict(tag='#A', player_name='A', rank=None, award_type='draw', eligible_again='2027-04')
    snapshot = dict(clan_name='Clan', cycle='2027-01', winners=[row], sit_out_months=2)
    assert 'Draw cooldown' in '\n'.join(main.announcement_pages(snapshot))
    modern = '\n'.join(main.announcement_pages({**snapshot, 'rules_version': 5}))
    assert '80% lower chance in the next 2 CWL draws' in modern
    assert 'Draw cooldown' not in modern
    everyone = '\n'.join(main.announcement_pages({
        **snapshot, 'rules_version': 5, 'winners': [{**row, 'award_type': 'everyone'}]}))
    assert 'Bonus · enough for everyone' in everyone and 'Draw winners' not in everyone


def test_preview_shortage_keeps_guaranteed_ranks_and_never_resolves_boundary():
    rows = accounts([(12, 80), (11, 70)] + [(10, 60)] * 4 + [(9, 50)])
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', side_effect=AssertionError('preview drew')):
        top, ties, pool = main.selection(rows, 5)
    assert [row['tag'] for row in top] == ['#0', '#1']
    assert ties[0]['first_rank'] == 3 and ties[0]['spots'] == 3
    assert len(ties[0]['accounts']) == 4 and not pool


def test_two_accounts_of_one_member_can_both_win():
    rows = accounts([(10, 50)] * 4)
    for row in rows:
        row['user_id'] = '123456789012345678'
    rng = Controlled()
    with patch('utils.cwl_bonus_raffle.secrets.SystemRandom', return_value=rng):
        winners = draw_accounts(rows, 2)
    assert [row['tag'] for row in winners] == ['#0', '#1']


def test_legacy_selection_preserves_three_top_slots_and_cooldown_exclusion():
    rows = accounts([(20-i, 80-i) for i in range(6)])
    rows[3]['main_cooldown'] = {'three_cycle_cooldown': True}
    top, ties, pool = main.selection(rows, 5, legacy=True)
    assert len(top) == 3 and not ties
    assert [row['tag'] for row in pool] == ['#4', '#5']


@pytest.mark.parametrize('count', [-1, True, 1.5, None])
def test_invalid_main_count_is_rejected(count):
    with pytest.raises(ValueError):
        main.selection(accounts([(10, 50)]), count)
