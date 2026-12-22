"""Forward-only CWL strike behavior over isolated ledgers and role fixtures."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from extensions.commands.strikes import _finish_official_war
from tests.test_strike_streaks import CLAN, GUILD, PLAYER, capture, setup
from utils.constants import FWA_REP_ROLE_ID
from utils.recruit_links import PlayerOwners
from utils.strike_store import STRIKE_DAYS, RECORD_DAYS, status_of


def cwl(*, attacks=0):
    return {'type': 'cwl', 'state': 'warEnded', 'complete': True,
            'clan_tag': CLAN, 'opponent_tag': '#8GG8', 'war_tag': '#P2Y',
            'end_time': datetime.now(timezone.utc) - timedelta(minutes=30),
            'attacks_per_member': 1, 'cwl_cycle': '2027-01', 'cwl_day': 3,
            'members': [{'tag': PLAYER, 'name': 'Fixture player', 'attacks': attacks}]}


@pytest.fixture(autouse=True)
def released(monkeypatch):
    monkeypatch.setenv('CWL_STRIKES_EFFECTIVE_AT',
                       (datetime.now(timezone.utc) - timedelta(days=30)).isoformat())


@pytest.mark.parametrize('pool,strikes', [('main', 1), ('lazy', 0), (None, 0)])
def test_main_misses_are_strikes_and_other_pools_stay_history(pool, strikes):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: pool} if pool else {})
        db.clans.rows['clan']['type'] = 'FWA'
        item = cwl()
        result = await store.process_cwl_war(GUILD, item)
        row = next(iter(db.strike_records.rows.values()))
        assert result['strikes'] == strikes
        assert row['kind'] == ('strike' if strikes else 'cwl')
        assert row['source'] == 'cwl' and row['reason'] == 'CWL attack missed'
        assert row['purge_after'] == item['end_time'] + timedelta(days=RECORD_DAYS)
        if strikes:
            assert row['expires_at'] == item['end_time'] + timedelta(days=STRIKE_DAYS)
            assert status_of(row) == 'active'
        else:
            assert 'expires_at' not in row
        assert db.strike_profiles.rows == {}
    asyncio.run(run())


def test_used_attack_history_and_scan_restart_idempotency():
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl(attacks=1)
        assert (await store.process_cwl_war(GUILD, item))['strikes'] == 0
        assert next(iter(db.strike_records.rows.values()))['kind'] == 'cwl'
        item['war_tag'] = '#P2Q'
        item['members'][0]['attacks'] = 0
        assert (await store.process_cwl_war(GUILD, item))['strikes'] == 1
        _, restarted = setup()
        restarted.mongo = db
        restarted.cwl_pool_resolver = store.cwl_pool_resolver
        result = await restarted.process_cwl_war(GUILD, item)
        assert result['strikes'] == 0 and result['existing'] == 1
        assert len(db.strike_records.rows) == 2
        assert len(await restarted.official_strike_rows(GUILD, item)) == 1
        assert db.strike_profiles.rows == {}
    asyncio.run(run())


@pytest.mark.parametrize('cutoff', [None, 'bad', 'future', 'equal'])
def test_unreleased_or_old_end_cannot_create_strike(monkeypatch, cutoff):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl()
        if cutoff is None:
            monkeypatch.delenv('CWL_STRIKES_EFFECTIVE_AT')
        else:
            value = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat() if cutoff == 'future' else item['end_time'].isoformat() if cutoff == 'equal' else cutoff
            monkeypatch.setenv('CWL_STRIKES_EFFECTIVE_AT', value)
        assert (await store.process_cwl_war(GUILD, item))['strikes'] == 0
        assert next(iter(db.strike_records.rows.values()))['kind'] == 'cwl'
    asyncio.run(run())


@pytest.mark.parametrize('exemption', ['role', 'leave', 'rep'])
def test_main_exemptions_and_fwa_rep_does_not_exempt(exemption):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl()
        if exemption == 'role':
            store.role_resolver = AsyncMock(return_value=[778899])
        elif exemption == 'rep':
            db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
            store.role_resolver = AsyncMock(return_value=[FWA_REP_ROLE_ID])
        else:
            end = item['end_time']
            db.strike_leaves.rows[f'{GUILD}:9'] = {'_id': f'{GUILD}:9', 'updated_at': end - timedelta(days=1), 'until': end + timedelta(days=1)}
        result = await store.process_cwl_war(GUILD, item)
        row = next(iter(db.strike_records.rows.values()))
        assert result['strikes'] == int(exemption == 'rep')
        assert row['kind'] == ('strike' if exemption == 'rep' else 'exempt')
        assert row['exemption'] == (None if exemption == 'rep' else exemption)
    asyncio.run(run())


@pytest.mark.parametrize('unavailable', ['links', 'roles', 'conflict'])
def test_unavailable_identity_defers_without_record(unavailable):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        if unavailable == 'links':
            store.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=('ClashKing',)))
        elif unavailable == 'roles':
            store.role_resolver = AsyncMock(return_value=None)
        else:
            store.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, conflicts=(PLAYER,), multiple_provider_owners=(PLAYER,)))
        result = await store.process_cwl_war(GUILD, cwl())
        assert result['deferred_count'] == 1
        assert result['strikes'] == 0 and not db.strike_records.rows
    asyncio.run(run())


def test_import_rows_stay_history_and_streak_clear_includes_cwl():
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl()
        item['end_time'] = datetime.now(timezone.utc) - timedelta(days=20)
        assert {r['kind'] for r in await store._cwl_rows(GUILD, item)} == {'cwl'}
        assert (await store.process_cwl_war(GUILD, item))['strikes'] == 1
        before = deepcopy(db.strike_profiles.rows)
        assert before == {}
        await capture(db, store, 1)
        await capture(db, store, 2)
        row = next(r for r in db.strike_records.rows.values() if r['source'] == 'cwl')
        assert row['revoke_reason'] == 'Cleared by streak (2 wars played)'
    asyncio.run(run())


def test_official_cwl_notices_follow_normal_prepare_finalize_delivery():
    async def run():
        item = cwl()
        snapshot = {'end_time': item['end_time'], 'seen_active': True, 'status': 'observing'}
        tracking = SimpleNamespace(snapshot=AsyncMock(return_value=snapshot), observe=AsyncMock(return_value=snapshot), finalized=AsyncMock(return_value=True))
        store = SimpleNamespace(process_cwl_war=AsyncMock(return_value={'deferred_count': 0}))
        notices = SimpleNamespace(prepare=AsyncMock(), after_finalized=AsyncMock())
        dms = SimpleNamespace(prepare_official=AsyncMock())
        assert await _finish_official_war(tracking, store, GUILD, item, notices=notices, dms=dms) == (0, 1, 0, 0)
        notices.prepare.assert_awaited_once()
        dms.prepare_official.assert_not_awaited()
        notices.after_finalized.assert_awaited_once()
        assert tracking.finalized.await_args.kwargs == {'notice_enrolled': True}
        store.process_cwl_war.return_value = {'deferred_count': 1, 'deferred_accounts': [{'player_tag': PLAYER}]}
        tracking.finalized.reset_mock()
        details = []
        assert await _finish_official_war(tracking, store, GUILD, item, notices=notices, deferred_details=details) == (0, 0, 1, 0)
        assert details == [{'player_tag': PLAYER}]
        tracking.finalized.assert_not_awaited()
    asyncio.run(run())


def test_flag_strike_retry_clear_and_removed_row_stays_removed():
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        now = datetime.now(timezone.utc)
        first = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'missed_sync', True, 8,
                                         occurred_at=now, player_name='Fixture')
        second = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'missed_sync', True, 9,
                                          occurred_at=now + timedelta(hours=1))
        assert first['_id'] == second['_id'] and len(db.strike_records.rows) == 1
        assert second['occurred_at'] == now and second['created_by'] == 8
        assert first['reason'] == 'CWL · Missed sync · Jan 2027'
        assert first['expires_at'] == now + timedelta(days=60)
        assert first['source'] == 'cwl_flag'
        async def revoke(guild, row_id, actor, reason):
            row = db.strike_records.rows[row_id]
            row.update(revoked_at=now, revoked_by=actor, revoke_reason=reason)
            return deepcopy(row)
        store.revoke = AsyncMock(side_effect=revoke)
        cleared = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'missed_sync', False, 10, occurred_at=now)
        assert cleared['revoke_reason'] == 'Infraction cleared' and cleared['revoked_by'] == 10
        await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'missed_sync', False, 10, occurred_at=now)
        store.revoke.assert_awaited_once()
        restored = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'missed_sync', True, 11, occurred_at=now)
        assert restored['revoked_at'] == now and len(db.strike_records.rows) == 1
        lingering = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'lingering', True, 11, occurred_at=now)
        assert lingering['_id'] != first['_id'] and len(db.strike_records.rows) == 2
    asyncio.run(run())


@pytest.mark.parametrize('cycle,flag,enabled', [
    ('2027-13', 'missed_sync', True), ('2027-01', 'left_family', True),
    ('2027-01', 'lingering', 1),
])
def test_flag_rejects_malformed_key(cycle, flag, enabled):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        with pytest.raises(ValueError):
            await store.set_cwl_flag(GUILD, cycle, PLAYER, flag, enabled, 8,
                                     occurred_at=datetime.now(timezone.utc))
        assert not db.strike_records.rows
    asyncio.run(run())


def test_flag_cutoff_and_clear_missing_are_noops(monkeypatch):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        monkeypatch.delenv('CWL_STRIKES_EFFECTIVE_AT')
        for enabled in (True, False):
            assert await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'lingering', enabled, 8,
                                            occurred_at=datetime.now(timezone.utc)) is None
        assert not db.strike_records.rows
    asyncio.run(run())


def test_missing_or_unavailable_pool_defers_and_scan_cache_is_bounded():
    from utils.cwl_dashboard_state import DashboardDurabilityError
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(side_effect=DashboardDurabilityError('fixture'))
        result = await store.process_cwl_war(GUILD, cwl())
        assert result['deferred_count'] == 1 and not db.strike_records.rows
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        first = cwl()
        await store.process_cwl_war(GUILD, first)
        second = {**first, 'war_tag': '#P2Q'}
        await store.process_cwl_war(GUILD, second)
        store.cwl_pool_resolver.assert_awaited_once_with(db, '2027-01')
        assert len(db.strike_records.rows) == 2
        third = {**first, 'war_tag': '#P2R'}
        third.pop('cwl_cycle')
        assert (await store.process_cwl_war(GUILD, third))['deferred_count'] == 1
        assert len(db.strike_records.rows) == 2
    asyncio.run(run())


def test_proven_clear_reserves_id_against_uncertain_insert():
    async def run():
        db, store = setup()
        now = datetime.now(timezone.utc)
        row = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'lingering', False, 8,
                                       occurred_at=now, known_set_intent=True)
        assert row['revoked_by'] == 8 and status_of(row) == 'removed'
        assert row['purge_after'] == now + timedelta(days=RECORD_DAYS)
        retry = await store.set_cwl_flag(GUILD, '2027-01', PLAYER, 'lingering', True, 9,
                                         occurred_at=now)
        assert retry['revoked_at'] == row['revoked_at'] and len(db.strike_records.rows) == 1
    asyncio.run(run())


def test_monitor_carries_group_month_and_actual_day_across_boundary():
    from extensions.commands.strikes import _league_observations
    from tests.test_strike_cwl_monitor import war as official_war
    async def run():
        item = official_war('cwl')
        item.clan.tag = CLAN
        client = SimpleNamespace(
            get_league_group=AsyncMock(return_value=SimpleNamespace(
                season='2027-01', rounds=[['#0'], ['#0'], [item.war_tag]])),
            get_league_war=AsyncMock(return_value=item))
        rows = await _league_observations(client, CLAN, {})
        assert rows[0]['cwl_cycle'] == '2027-01' and rows[0]['cwl_day'] == 3
    asyncio.run(run())


def test_retried_cwl_owner_drift_suppresses_notice_without_rewriting_strike():
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl()
        await store.process_cwl_war(GUILD, item)
        store.link_resolver = AsyncMock(return_value=PlayerOwners(owners={PLAYER: 99}))
        await store.process_cwl_war(GUILD, item)
        row = next(iter(db.strike_records.rows.values()))
        assert row['member_id'] == 9 and row['kind'] == 'strike'
        assert row['notice_owner_suppressed'] is True
        assert await store.official_strike_rows(GUILD, item) == []
    asyncio.run(run())



@pytest.mark.parametrize('import_first', [False, True])
def test_history_import_never_replaces_or_blocks_official_strike(import_first):
    async def run():
        db, store = setup()
        store.cwl_pool_resolver = AsyncMock(return_value={CLAN: 'main'})
        item = cwl()
        imported, = await store._cwl_rows(GUILD, item)
        imported.update(capture_source='clashperk_import', import_id='fixture')
        if import_first:
            await db.strike_records.insert_one(imported)
        assert (await store.process_cwl_war(GUILD, item))['strikes'] == 1
        saved = db.strike_records.rows[imported['_id']]
        if import_first:
            assert saved == imported
        else:
            assert saved['kind'] == 'strike'  # Import matches this existing primary ID.
        _, restarted = setup()
        restarted.mongo = db
        restarted.cwl_pool_resolver = store.cwl_pool_resolver
        assert (await restarted.process_cwl_war(GUILD, item))['strikes'] == 0
        cohort = await restarted.official_strike_rows(GUILD, item)
        assert len(cohort) == 1 and cohort[0]['kind'] == 'strike'
        assert len(db.strike_records.rows) == (2 if import_first else 1)
        history = await restarted.history(GUILD, player_tag=PLAYER, status='all')
        assert history['total'] == 1 and history['items'][0]['kind'] == 'strike'
        war_cursor = await restarted._war_cursor(GUILD)
        assert await war_cursor.to_list(length=None) == [{'_id': PLAYER, 'count': 1}]
    asyncio.run(run())


def test_saved_flag_status_detects_pending_clear_and_preserves_staff_removal():
    async def run():
        db, store = setup()
        now = datetime.now(timezone.utc)
        args = (GUILD, '2027-01', PLAYER, 'missed_sync')
        assert not await store.cwl_flag_saved(*args, True, occurred_at=now)
        assert not await store.cwl_flag_saved(*args, False, occurred_at=now)
        record = await store.set_cwl_flag(*args, True, 8, occurred_at=now)
        assert await store.cwl_flag_saved(*args, True, occurred_at=now)
        assert not await store.cwl_flag_saved(*args, False, occurred_at=now)
        db.strike_records.rows[record['_id']]['revoked_at'] = now
        assert await store.cwl_flag_saved(*args, True, occurred_at=now)
        assert await store.cwl_flag_saved(*args, False, occurred_at=now)
        db.strike_records.rows.clear()
        aged_out = now - timedelta(days=RECORD_DAYS + 1)
        assert await store.cwl_flag_saved(*args, False, occurred_at=aged_out)
        assert await store.set_cwl_flag(*args, True, 8, occurred_at=aged_out) is None
        assert not db.strike_records.rows

    asyncio.run(run())


def test_final_round_snapshot_is_exact_complete_and_after_activation(monkeypatch):
    from tests.test_strike_streaks import Cursor

    async def run():
        db, store = setup()
        item = cwl()
        snapshots = [{'war': item, 'end_time': item['end_time']}]

        def find(query, projection):
            assert query == {'guild_id': GUILD, 'clan_tag': CLAN,
                             'war.type': 'cwl', 'war.cwl_cycle': item['cwl_cycle'],
                             'war.war_tag': {'$in': [item['war_tag']]}}
            return Cursor(snapshots)

        db.strike_war_snapshots.find = find
        args = (GUILD, item['cwl_cycle'], CLAN, [item['war_tag']])
        assert await store.cwl_final_round_after_activation(*args)
        snapshots.append(snapshots[0])
        assert not await store.cwl_final_round_after_activation(*args)
        snapshots.pop()
        monkeypatch.setenv('CWL_STRIKES_EFFECTIVE_AT', item['end_time'].isoformat())
        assert not await store.cwl_final_round_after_activation(*args)

    asyncio.run(run())
