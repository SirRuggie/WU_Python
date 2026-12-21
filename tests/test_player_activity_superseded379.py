"""Moved-war copies affect read-side activity only, using synthetic storage."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from tests.test_player_activity_history371 import fixture
from tests.test_strike_streaks import CLAN, PLAYER, war
from utils import player_activity_history as history
from utils.player_activity_signals import activity_signals
from utils.player_activity_store import PlayerActivityStore

NOW = datetime(2026, 12, 21, 19, tzinfo=timezone.utc)


def saved(day, *, minute=53, status='finalized', preparation=True):
    ended = datetime(2026, 12, day, 15, minute, tzinfo=timezone.utc)
    payload = {**war(day, 0), 'end_time': ended}
    if preparation:
        payload['preparation_start_time'] = ended.replace(hour=14, minute=0) - timedelta(days=2)
    if status in ('incomplete', 'abandoned', 'observing'):
        payload['complete'] = False
    return {'_id': f'{day}-{minute}-{status}', 'clan_tag': CLAN,
            'end_time': ended, 'status': status, 'war': payload}


def moved_pair(*, preparation=True, status='incomplete'):
    final = saved(11, preparation=preparation)
    old = saved(11, minute=2, status=status, preparation=preparation)
    return old, final


@pytest.mark.parametrize('status', ['incomplete', 'abandoned'])
@pytest.mark.parametrize('preparation', [True, False])
def test_moved_copy_disappears_and_chain_reaches_older_zero_attack_wars(status, preparation):
    async def run():
        db, store = await fixture()
        db.clans.rows['clan']['type'] = 'FWA'
        old, full = moved_pair(preparation=preparation, status=status)
        rows = [saved(20), saved(17), saved(15), saved(13), full, old, saved(9)]
        before = deepcopy(rows)
        # The persisted old gap is replaced on the next successful history read.
        await store.save_recent_wars(PLAYER, [
            {'war_key': f'unusable:{CLAN}:{old["end_time"].isoformat()}',
             'occurred_at': old['end_time'], 'unusable': True}], version=history.HISTORY_VERSION, now=NOW)
        page = AsyncMock(side_effect=AssertionError('Superseded snapshots need no provider'))
        claim = AsyncMock(side_effect=AssertionError('Superseded snapshots need no receipt'))
        async def outcome(self, guild, payload):
            return ('lose' if payload['end_time'].day in (15, 17) else 'win'), None
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=rows)), \
                patch('utils.clashperk_reads.war_page', page), \
                patch.object(PlayerActivityStore, 'claim_history_fallback', claim), \
                patch.object(history.WarPlanStore, 'outcome', outcome):
            await history.backfill_recent_wars(db, now=NOW)
        activity = await store.get(PLAYER)
        assert activity_signals(activity, [], now=NOW)['no_attack_wars'] == 4
        assert len(activity['recent_wars']) == 6
        assert all(not item.get('unusable') for item in activity['recent_wars'])
        assert [item['occurred_at'].day for item in activity['recent_wars'] if item['neutral']] == [17, 15]
        page.assert_not_awaited()
        claim.assert_not_awaited()
        assert rows == before
    asyncio.run(run())


def test_lone_incomplete_war_stays_a_chain_stopping_gap():
    async def run():
        db, store = await fixture()
        rows = [saved(20), saved(13), saved(12, status='incomplete'), saved(11)]
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=rows)), \
                patch('utils.clashperk_reads.war_page', AsyncMock(return_value={'items': []})):
            await history.backfill_recent_wars(db, now=NOW)
        activity = await store.get(PLAYER)
        assert activity_signals(activity, [], now=NOW)['no_attack_wars'] == 2
        assert any(item.get('unusable') for item in activity['recent_wars'])
    asyncio.run(run())


@pytest.mark.parametrize('change', ['opponent', 'clan', 'preparation', 'bad_preparation', 'incomplete', 'observing', 'friendly'])
def test_exact_preparation_requires_a_full_matching_regular_sibling(change):
    old, full = moved_pair()
    if change == 'opponent':
        full['war']['opponent_tag'] = '#P2Y'
    elif change == 'clan':
        full['war']['clan_tag'] = '#P2Y'
    elif change == 'preparation':
        full['war']['preparation_start_time'] += timedelta(minutes=1)
    elif change == 'bad_preparation':
        old['war']['preparation_start_time'] = 'invalid'
    elif change == 'incomplete':
        full['war']['complete'] = False
    elif change == 'observing':
        full['status'] = 'observing'
    else:
        full['war']['type'] = 'friendly'
    assert history._without_superseded_snapshots([old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [old, full]


@pytest.mark.parametrize('minutes,removed', [(180, True), (181, False), (-180, True), (-181, False)])
def test_legacy_fallback_has_an_inclusive_three_hour_window(minutes, removed):
    old, full = moved_pair(preparation=False)
    old['war']['end_time'] = old['end_time'] = full['end_time'] - timedelta(minutes=minutes)
    result = history._without_superseded_snapshots([old, full], CLAN, since=NOW-timedelta(days=60), now=NOW)
    assert (old not in result) is removed


@pytest.mark.parametrize('change', ['opponent', 'clan', 'resolved', 'incomplete', 'bad_end', 'missing_opponent'])
def test_legacy_fallback_requires_same_clan_opponent_and_finalized_usable_copy(change):
    old, full = moved_pair(preparation=False)
    if change == 'opponent':
        old['war']['opponent_tag'] = '#P2Y'
    elif change == 'clan':
        old['war']['clan_tag'] = '#P2Y'
    elif change == 'resolved':
        full['status'] = 'resolved'
    elif change == 'incomplete':
        full['war']['complete'] = False
    elif change == 'bad_end':
        old['war']['end_time'] = 'invalid'
    else:
        old['war'].pop('opponent_tag')
    assert history._without_superseded_snapshots([old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [old, full]


def test_exact_identity_handles_bson_naive_utc_and_keeps_other_statuses():
    old, full = moved_pair()
    old['war']['preparation_start_time'] = old['war']['preparation_start_time'].replace(tzinfo=None)
    observing = {**deepcopy(old), '_id': 'pending', 'status': 'observing'}
    result = history._without_superseded_snapshots([old, observing, full], CLAN, since=NOW-timedelta(days=60), now=NOW)
    assert result == [observing, full]


def test_usable_incomplete_status_cannot_suppress_itself():
    row = saved(11)
    row['status'] = 'incomplete'
    assert history._without_superseded_snapshots([row], CLAN, since=NOW-timedelta(days=60), now=NOW) == [row]


def test_preparation_identity_can_match_a_complete_resolved_copy_beyond_three_hours():
    old, full = moved_pair()
    full['status'] = 'resolved'
    old['war']['end_time'] = old['end_time'] = full['end_time'] - timedelta(hours=4)
    assert history._without_superseded_snapshots([old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [full]


@pytest.mark.parametrize('status', ['resolved', 'observing', 'unknown'])
def test_other_snapshot_statuses_are_retained(status):
    old, full = moved_pair(status=status)
    assert history._without_superseded_snapshots([old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [old, full]


@pytest.mark.parametrize('change', ['ignored_war_type', 'outside_history'])
@pytest.mark.parametrize('preparation', [True, False])
def test_sibling_excluded_from_downstream_history_cannot_remove_gap(change, preparation):
    old, full = moved_pair(preparation=preparation)
    if change == 'ignored_war_type':
        full['war']['war_type'] = 'friendly'
    else:
        full['war']['end_time'] = NOW - timedelta(days=61)
        old['war']['end_time'] = full['war']['end_time'] - timedelta(minutes=51)
        if preparation:
            full['war']['preparation_start_time'] = NOW - timedelta(days=63)
            old['war']['preparation_start_time'] = full['war']['preparation_start_time']
    assert history._without_superseded_snapshots(
        [old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [old, full]


@pytest.mark.parametrize('status', ['abandoned', 'incomplete'])
def test_distinct_complete_terminal_copy_can_replace_a_gap_without_removing_itself(status):
    old, full = moved_pair()
    full['status'] = status
    assert history._without_superseded_snapshots(
        [old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [full]


@pytest.mark.parametrize('reverse', [False, True])
def test_several_usable_terminal_copies_keep_the_latest_one(reverse):
    first, second = moved_pair()
    first['war']['complete'] = True
    first['status'] = 'abandoned'
    second['status'] = 'incomplete'
    rows = [second, first] if reverse else [first, second]
    assert history._without_superseded_snapshots(
        rows, CLAN, since=NOW-timedelta(days=60), now=NOW) == [second]


@pytest.mark.parametrize('preparation', [True, False])
def test_complete_abandoned_copy_is_removed_when_finalized_copy_exists(preparation):
    old, full = moved_pair(preparation=preparation, status='abandoned')
    old['war']['complete'] = True
    assert history._without_superseded_snapshots(
        [old, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [full]


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('status', ['incomplete', 'abandoned'])
def test_two_incomplete_moved_copies_keep_the_latest_barrier(reverse, status):
    old = saved(9, minute=12, status=status)
    latest = saved(9, minute=45, status='incomplete')
    old['war']['state'] = 'preparation'
    latest['war']['state'] = 'inWar'
    rows = [latest, old] if reverse else [old, latest]
    before = deepcopy(rows)
    assert history._without_superseded_snapshots(
        rows, CLAN, since=NOW-timedelta(days=60), now=NOW) == [latest]
    assert rows == before


def test_usable_earlier_terminal_copy_wins_over_a_newer_incomplete_copy():
    full = saved(9, minute=12, status='abandoned')
    full['war']['complete'] = True
    latest = saved(9, minute=45, status='incomplete')
    latest['war']['state'] = 'inWar'
    assert history._without_superseded_snapshots(
        [latest, full], CLAN, since=NOW-timedelta(days=60), now=NOW) == [full]


def test_two_incomplete_copies_make_one_fallback_attempt_and_one_chain_stopping_gap():
    async def run():
        db, store = await fixture()
        old = saved(9, minute=12, status='incomplete')
        latest = saved(9, minute=45, status='incomplete')
        old['war']['state'] = 'preparation'
        latest['war']['state'] = 'inWar'
        rows = [saved(20), saved(13), latest, old, saved(8)]
        before = deepcopy(rows)
        fallback = AsyncMock(return_value=None)
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=rows)), \
                patch.object(history, '_fallback_war', fallback):
            await history.backfill_recent_wars(db, now=NOW)
        fallback.assert_awaited_once_with(CLAN, latest, now=NOW)
        activity = await store.get(PLAYER)
        gaps = [row for row in activity['recent_wars'] if row.get('unusable')]
        assert len(gaps) == 1 and gaps[0]['occurred_at'] == latest['end_time']
        assert activity_signals(activity, [], now=NOW)['no_attack_wars'] == 2
        assert len((await store.history_clan(CLAN))['fallback_receipts']) == 1
        assert rows == before
    asyncio.run(run())
