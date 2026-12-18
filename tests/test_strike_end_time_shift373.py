"""Regular war end-time shifts preserve one durable observation and ledger events."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from extensions.commands.strikes import _finish_official_war
from utils.strike_store import war_key
from utils.strike_tracking import StrikeTracking
from tests.test_strike_streaks import GUILD, PLAYER, setup, war


def shifted_wars():
    final = war(1, attacks=0)
    final.update(preparation_start_time=final['end_time'] - timedelta(days=2))
    active = {**final, 'state': 'preparation', 'end_time': final['end_time'] - timedelta(minutes=52)}
    return active, final


def test_one_snapshot_survives_shift_and_finalizes_using_final_ledger_key():
    async def run():
        db, ledger = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        saved = await tracking.observe(GUILD, active)
        final_saved = await tracking.observe(GUILD, final)
        assert saved['_id'] == final_saved['_id']
        assert final_saved['end_time_history'] == [active['end_time']]
        assert final_saved['war_key'] == war_key(final)
        assert await tracking.abandon_older(GUILD, final['clan_tag'], {final_saved['_id']},
                                            observed_wars=[final]) == 0
        assert await _finish_official_war(tracking, ledger, GUILD, final, already_observed=True) == (1, 0, 0, 0)
        assert len(db.strike_war_snapshots.rows) == 1
        snapshot = await tracking.snapshot(GUILD, final)
        assert snapshot['status'] == 'finalized'
        records = list(db.strike_records.rows.values())
        assert len(records) == 1
        assert records[0]['war_key'] == war_key(final)
        assert await _finish_official_war(tracking, ledger, GUILD, final) == (0, 0, 0, 0)
    asyncio.run(run())


def test_legacy_observing_id_survives_shift():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        original = await tracking.observe(GUILD, active)
        del db.strike_war_snapshots.rows[original['_id']]
        old_key = f'{GUILD}:{war_key(active)}'
        db.strike_war_snapshots.rows[old_key] = {**original, '_id': old_key}
        saved = await tracking.observe(GUILD, final)
        assert saved['_id'] == old_key
        assert saved['end_time_history'] == [active['end_time']]
        assert await tracking.finalized(GUILD, final)
        assert (await tracking.snapshot(GUILD, final))['status'] == 'finalized'
        assert len(db.strike_war_snapshots.rows) == 1
    asyncio.run(run())


@pytest.mark.parametrize('change', ['opponent', 'preparation', 'missing', 'cwl'])
def test_only_the_same_valid_regular_preparation_can_share_a_snapshot(change):
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        if change == 'opponent':
            final['opponent_tag'] = '#P2Y'
        elif change == 'preparation':
            final['preparation_start_time'] += timedelta(minutes=1)
        elif change == 'missing':
            active.pop('preparation_start_time')
            final.pop('preparation_start_time')
        else:
            active['type'] = final['type'] = 'cwl'
        await tracking.observe(GUILD, active)
        await tracking.observe(GUILD, final)
        assert len(db.strike_war_snapshots.rows) == 2
    asyncio.run(run())


def test_current_identity_protects_legacy_row_when_shift_observation_write_failed():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        original = await tracking.observe(GUILD, active)
        del db.strike_war_snapshots.rows[original['_id']]
        old_key = f'{GUILD}:{war_key(active)}'
        db.strike_war_snapshots.rows[old_key] = {**original, '_id': old_key}
        assert await tracking.abandon_older(GUILD, active['clan_tag'], (),
                                            observed_wars=[final]) == 0
        assert db.strike_war_snapshots.rows[old_key]['status'] == 'observing'
        unrelated = {**final, 'opponent_tag': '#P2Y'}
        assert await tracking.abandon_older(GUILD, active['clan_tag'], (),
                                            observed_wars=[unrelated]) == 1
    asyncio.run(run())


def test_stale_snapshot_observation_and_final_cannot_overwrite_a_new_end():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        initial = datetime.now(timezone.utc)
        await tracking.observe(GUILD, active, now=initial)
        saved = await tracking.observe(GUILD, final, now=initial + timedelta(seconds=2))
        stale = await tracking.observe(GUILD, active, now=initial + timedelta(seconds=1))
        assert stale == saved
        assert not await tracking.finalized(GUILD, {**active, 'state': 'warEnded'})
        before = deepcopy(db.strike_war_snapshots.rows)
        await tracking.incomplete(GUILD, active, 'old end')
        await tracking.prepare_dm(GUILD, active, {'groups': []})
        await tracking.prepare_notice(GUILD, active, {'event': {}, 'rows': []})
        assert db.strike_war_snapshots.rows == before
    asyncio.run(run())


def test_simultaneous_first_observations_use_one_preparation_key():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        collection = db.strike_war_snapshots
        insert = collection.insert_one
        ready = asyncio.Event()
        count = 0

        async def insert_together(row):
            nonlocal count
            count += 1
            if count == 2:
                ready.set()
            await ready.wait()
            await insert(row)

        collection.insert_one = insert_together
        await asyncio.gather(tracking.observe(GUILD, active), tracking.observe(GUILD, final))
        assert len(collection.rows) == 1
        assert next(iter(collection.rows.values()))['seen_active']
        # A losing insertion is retried by the next normal observation.
        await tracking.observe(GUILD, final)
        assert (await tracking.snapshot(GUILD, final))['war']['end_time'] == final['end_time']
    asyncio.run(run())


def test_old_key_records_remain_immutable_and_do_not_receive_a_second_event(caplog):
    async def run():
        db, ledger = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        await tracking.observe(GUILD, active)
        old_final = {**active, 'state': 'warEnded'}
        # Represents the durable ledger prefix of a previous interrupted scanner.
        await ledger.process_war(GUILD, old_final)
        before_records = deepcopy(db.strike_records.rows)
        before_profiles = deepcopy(db.strike_profiles.rows)
        with caplog.at_level('INFO', logger='utils.strike_tracking'):
            await tracking.observe(GUILD, final)
        result = await ledger.process_war(GUILD, final, official_capture=True)
        assert result['applied'] == 0 and result['existing'] == 1
        assert db.strike_records.rows == before_records
        assert db.strike_profiles.rows == before_profiles
        assert 'preserved old-key strike records count=1' in caplog.text
    asyncio.run(run())


def test_same_end_different_preparation_does_not_reuse_a_legacy_snapshot():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, _ = shifted_wars()
        old = await tracking.observe(GUILD, active)
        del db.strike_war_snapshots.rows[old['_id']]
        legacy = f'{GUILD}:{war_key(active)}'
        db.strike_war_snapshots.rows[legacy] = {**old, '_id': legacy}
        different = {**active, 'preparation_start_time': active['preparation_start_time'] + timedelta(hours=1)}
        saved = await tracking.observe(GUILD, different)
        assert saved['_id'] != legacy
        assert len(db.strike_war_snapshots.rows) == 2
        assert db.strike_war_snapshots.rows[legacy]['war'] == old['war']
    asyncio.run(run())


def test_moved_legacy_final_resolves_notice_confirmation_and_terminal_retry():
    async def run():
        db, _ = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        old = await tracking.observe(GUILD, active)
        del db.strike_war_snapshots.rows[old['_id']]
        legacy = f'{GUILD}:{war_key(active)}'
        db.strike_war_snapshots.rows[legacy] = {**old, '_id': legacy}
        await tracking.observe(GUILD, final)
        await tracking.prepare_notice(GUILD, final, {'event': {}, 'rows': []})
        assert await tracking.finalized(GUILD, final, notice_enrolled=True)
        await tracking.confirm_notice(GUILD, final, {'event': {'confirmed': True}, 'rows': []})
        row = await tracking.snapshot(GUILD, final)
        assert row['_id'] == legacy and row['status'] == 'finalized'
        assert row['strike_notice_confirmed']
        assert row['finalization_confirmed_at'] is not None
        assert await tracking.observe(GUILD, {**final, 'end_time': final['end_time'] + timedelta(minutes=2)}) == row
        assert len(db.strike_war_snapshots.rows) == 1
    asyncio.run(run())


def test_interrupted_final_processing_fences_end_and_resumes_saved_complete_war():
    async def run():
        db, ledger = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        await tracking.observe(GUILD, active)
        old_final = {**active, 'state': 'warEnded'}
        await tracking.observe(GUILD, old_final)
        resolve = ledger._war_rows

        async def interrupted(*args, **kwargs):
            raise asyncio.CancelledError

        ledger._war_rows = interrupted
        with pytest.raises(asyncio.CancelledError):
            await ledger.process_war(GUILD, old_final, official_capture=True)
        ledger._war_rows = resolve
        row = await tracking.observe(GUILD, final)
        assert row['end_time'] == old_final['end_time']
        assert row['strike_processing_end_time'] == old_final['end_time']
        assert db.strike_records.rows == {}
        pending = await tracking.pending_finals(GUILD, final['clan_tag'])
        assert len(pending) == 1 and pending[0]['war'] == old_final
        assert await _finish_official_war(tracking, ledger, GUILD, pending[0]['war'],
                                          already_observed=True) == (1, 0, 0, 0)
        assert len(db.strike_records.rows) == 1
        assert await ledger.process_war(GUILD, final, official_capture=True) == {
            'applied': 0, 'existing': 0, 'strikes': 0, 'deferred_count': 0,
            'capture_deferred': True}
        assert len(db.strike_records.rows) == 1
    asyncio.run(run())


def test_shifted_win_plan_applies_under_the_current_win_only_rule():
    from tests.test_fwa_war_plan_receipts import fixture, record

    async def run():
        db, ledger, plans = fixture()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        await tracking.observe(GUILD, active)
        await record(plans, active, outcome='win',
                     preparation_start=active['preparation_start_time'])
        await tracking.observe(GUILD, final)
        assert await _finish_official_war(tracking, ledger, GUILD, final,
                                          already_observed=True) == (1, 0, 0, 0)
        row = next(iter(db.strike_records.rows.values()))
        assert row['kind'] == 'strike'
        assert row['war_key'] == war_key(final)
        assert row['war_plan_reason'] == 'Confirmed war plan used (end time moved)'
    asyncio.run(run())


def test_lost_processing_claim_does_not_finalize_or_report_a_finalized_war():
    async def run():
        db, ledger = setup()
        tracking = StrikeTracking(db)
        active, final = shifted_wars()
        await tracking.observe(GUILD, active)
        await tracking.observe(GUILD, final)
        original = ledger.process_war

        async def lost_claim(*args, **kwargs):
            moved = {**final, 'end_time': final['end_time'] + timedelta(minutes=3)}
            await tracking.observe(GUILD, moved)
            return await original(*args, **kwargs)

        ledger.process_war = lost_claim
        assert await _finish_official_war(tracking, ledger, GUILD, final,
                                          already_observed=True) == (0, 0, 0, 1)
        assert db.strike_records.rows == {}
        assert (await tracking.snapshot(GUILD, final))['status'] == 'observing'
    asyncio.run(run())
