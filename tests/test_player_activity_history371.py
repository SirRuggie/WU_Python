"""Incomplete saved-war recovery: isolated storage and mocked provider only."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pymongo.errors import DuplicateKeyError

from tests.test_strike_streaks import setup, war, NOW, PLAYER, CLAN, Collection, matches
from tests.test_player_activity_store import ActivityCollection
from utils import player_activity_history as history
from utils.player_activity_store import PlayerActivityStore


class ReceiptCollection(ActivityCollection):
    """Mongo dotted-field updates, needed by embedded atomic receipts."""
    async def update_one(self, query, update, upsert=False):
        row = next((r for r in self.rows.values() if matches(r, query)), None)
        if row is None:
            if not upsert:
                return SimpleNamespace(matched_count=0)
            if query['_id'] in self.rows:
                raise DuplicateKeyError('duplicate')
            row = {'_id': query['_id'], **deepcopy(update.get('$setOnInsert', {}))}
            self.rows[row['_id']] = row
        for key, value in update.get('$set', {}).items():
            target = row
            parts = key.split('.')
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = deepcopy(value)
        for key in update.get('$unset', {}):
            target = row
            parts = key.split('.')
            for part in parts[:-1]:
                target = target.get(part, {})
            target.pop(parts[-1], None)
        for key, value in update.get('$inc', {}).items():
            row[key] = row.get(key, 0) + value
        return SimpleNamespace(matched_count=1)


async def fixture(clan=CLAN):
    db, _ = setup()
    db.clans.rows['clan'].update(type='War', tag=clan)
    db.player_activity = ReceiptCollection()
    db.fwa_war_plans = Collection()
    store = PlayerActivityStore(db)
    await store.record({'tag': PLAYER, 'attackWins': 1}, clan, now=NOW)
    return db, store


def snapshot(status='incomplete', *, n=1, attacks=0, clan=CLAN):
    saved = {**war(n, attacks), 'clan_tag': clan}
    saved['preparation_start_time'] = saved['end_time'] - timedelta(days=2)
    return {'_id': str(n), 'status': status, 'end_time': saved['end_time'],
            'war': {**saved, 'complete': False}}


def raw_detail(row, *, attacks=0):
    ended = row['end_time']
    return {'state': 'warEnded', 'teamSize': 1, 'attacksPerMember': 2,
            'endTime': ended, 'startTime': ended-timedelta(days=1),
            'preparationStartTime': ended-timedelta(days=1, hours=23),
            'clan': {'tag': row['war']['clan_tag'],
                     'members': [{'tag': PLAYER, 'attacks': [{}]*attacks}]},
            'opponent': {'tag': row['war']['opponent_tag'],
                         'members': [{'tag': '#8GG82'}]}}


def provider(row, *, attacks=0):
    raw = raw_detail(row, attacks=attacks)
    return AsyncMock(return_value={'items': [{**raw, 'warType': 1, 'id': 'detail'}]}), AsyncMock(return_value=raw)


@pytest.mark.parametrize('status', ['incomplete', 'abandoned', 'resolved'])
def test_recovered_war_is_used_and_persists_without_more_provider_attempts(status):
    async def run():
        db, store = await fixture()
        row = snapshot(status)
        page, detail = provider(row, attacks=1)
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', page), patch('utils.clashperk_reads.war_detail', detail):
            await history.backfill_recent_wars(db, now=NOW)
            await history.backfill_recent_wars(db, now=NOW+timedelta(days=1, seconds=1))
        assert page.await_count == detail.await_count == 1
        assert (await store.get(PLAYER))['recent_wars'][0]['attacks_used'] == 1
        assert not await store.history_report()
        assert (await store.history_clans())[0]['failed_attempts'] == 0
    asyncio.run(run())


def test_observing_is_pending_and_finalization_is_seen_next_day():
    async def run():
        db, store = await fixture()
        row = snapshot('observing')
        reads = AsyncMock(return_value=[row])
        page = AsyncMock(side_effect=AssertionError('No provider for observing'))
        with patch.object(history.StrikeTracking, 'activity_history', reads), patch('utils.clashperk_reads.war_page', page):
            await history.backfill_recent_wars(db, now=NOW)
            assert not (await store.get(PLAYER)).get('recent_wars')
            reads.return_value = [{**row, 'status': 'finalized', 'war': war(1, 0)}]
            await history.backfill_recent_wars(db, now=NOW+timedelta(minutes=1))
        assert (await store.get(PLAYER))['recent_wars'][0]['attacks_used'] == 0
        assert not await store.history_report()
        page.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('reply', [None, RuntimeError('503'), {'items': []}])
def test_per_war_failures_remain_gaps_without_warning_or_retries(reply):
    async def run():
        db, store = await fixture()
        page = AsyncMock(side_effect=reply) if isinstance(reply, Exception) else AsyncMock(return_value=reply)
        row = snapshot()
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', page):
            await history.backfill_recent_wars(db, now=NOW)
            await history.backfill_recent_wars(db, now=NOW+timedelta(days=1, seconds=1))
        assert page.await_count == 1
        assert (await store.get(PLAYER))['recent_wars'][0]['unusable']
        state = (await store.history_clans())[0]
        assert state['failed_attempts'] == 0 and not await store.history_report()
        assert state['next_read_at'] == NOW+timedelta(days=2, seconds=1)
    asyncio.run(run())


def test_real_snapshot_query_failure_warns_and_resets_old_gap_penalties():
    async def run():
        db, store = await fixture()
        await store.save_history_clan(CLAN, {'version': history.HISTORY_VERSION-1, 'failed_attempts': 9}, now=NOW)
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(side_effect=RuntimeError('query failed'))):
            await history.backfill_recent_wars(db, now=NOW)
        state = (await store.history_clans())[0]
        assert state['failed_attempts'] == 1
        assert state['next_read_at'] == NOW+timedelta(minutes=5)
        assert await store.history_report() == [CLAN]
    asyncio.run(run())


def test_cancelled_claim_is_durable_and_not_retried_after_restart():
    async def run():
        db, store = await fixture()
        row = snapshot()
        page = AsyncMock(side_effect=asyncio.CancelledError)
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', page):
            with pytest.raises(asyncio.CancelledError):
                await history.backfill_recent_wars(db, now=NOW)
            await history.backfill_recent_wars(db, now=NOW+timedelta(minutes=1))
        assert page.await_count == 1
        assert (await store.get(PLAYER))['recent_wars'][0]['unusable']
        assert not await store.history_report()
    asyncio.run(run())


def test_overlapping_jobs_issue_one_request_and_success_replaces_pending_gap():
    async def run():
        db, store = await fixture()
        row = snapshot()
        entered, release = asyncio.Event(), asyncio.Event()
        page_value, detail = provider(row)
        async def slow_page(*args, **kwargs):
            entered.set()
            await release.wait()
            return await page_value(*args, **kwargs)
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', slow_page), patch('utils.clashperk_reads.war_detail', detail):
            first = asyncio.create_task(history.backfill_recent_wars(db, now=NOW))
            await entered.wait()
            await history.backfill_recent_wars(db, now=NOW)
            assert (await store.get(PLAYER))['recent_wars'][0]['unusable']
            release.set()
            await first
        assert page_value.await_count == detail.await_count == 1
        assert (await store.get(PLAYER))['recent_wars'][0]['attacks_used'] == 0
        assert not (await store.history_clans())[0]['unusable']
    asyncio.run(run())


@pytest.mark.parametrize('mutate', ['opponent', 'end', 'friendly', 'league', 'conflicting', 'roster'])
def test_mismatched_or_invalid_detail_is_not_counted(mutate):
    async def run():
        db, store = await fixture()
        row = snapshot()
        page, detail = provider(row)
        raw = detail.return_value
        if mutate == 'opponent': raw['opponent']['tag'] = '#QQQ'
        if mutate == 'end': raw['endTime'] += timedelta(seconds=1)
        if mutate == 'friendly': raw['type'] = 'friendly'
        if mutate == 'league': raw['warType'] = 3
        if mutate == 'conflicting': raw.update(type='regular', warType='friendly')
        if mutate == 'roster': raw['clan']['members'] = []
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', page), patch('utils.clashperk_reads.war_detail', detail):
            await history.backfill_recent_wars(db, now=NOW)
        assert (await store.get(PLAYER))['recent_wars'][0]['unusable']
        assert not await store.history_report()
    asyncio.run(run())


@pytest.mark.parametrize('recover', [False, True])
def test_nine_clan_regression_keeps_warning_clear_and_honors_chain_barriers(recover):
    from utils.player_activity_signals import activity_signals
    async def run():
        db, store = await fixture()
        db.clans.rows.clear()
        rows = {}
        for index, letter in enumerate('0289PYLQG'):
            clan, player = f'#P{letter}Y', f'#Q{letter}Y'
            db.clans.rows[clan] = {'_id': clan, 'tag': clan, 'type': 'War'}
            await store.record({'tag': player, 'attackWins': 1}, clan, now=NOW)
            newest = snapshot(n=3, clan=clan)
            newest['war']['members'][0]['tag'] = player
            earlier = [{'_id': str(n), 'status': 'finalized',
                        'end_time': war(n)['end_time'],
                        'war': {**war(n, 0), 'clan_tag': clan,
                                'members': [{'tag': player, 'attacks': 0}]}}
                       for n in (1, 2)]
            rows[clan] = [newest, *earlier]
        async def saved(_self, _guild, clan, **kwargs):
            return rows[clan]
        async def page(clan, **kwargs):
            if not recover:
                return None
            raw = raw_detail(rows[clan][0])
            return {'items': [{**raw, 'id': clan, 'warType': 1}]}
        async def detail(clan, _id, **kwargs):
            raw = raw_detail(rows[clan][0])
            raw['clan']['members'][0]['tag'] = f'#Q{clan[2:-1]}Y'
            return raw
        protected = deepcopy((db.strike_records.rows, db.strike_profiles.rows))
        with patch.object(history.StrikeTracking, 'activity_history', saved), patch('utils.clashperk_reads.war_page', page), patch('utils.clashperk_reads.war_detail', detail):
            await history.backfill_recent_wars(db, now=NOW)
        assert not await store.history_report()
        for letter in '0289PYLQG':
            activity = await store.get(f'#Q{letter}Y')
            signals = activity_signals(activity, [], now=NOW)
            assert signals['no_attack_wars'] == (3 if recover else 0)
            assert signals['war_chain_unavailable'] is (not recover)
        assert (db.strike_records.rows, db.strike_profiles.rows) == protected
    asyncio.run(run())


def test_failed_initial_reader_cannot_overwrite_concurrent_success():
    async def run():
        db, store = await fixture()
        entered, release = asyncio.Event(), asyncio.Event()
        async def stale_failure(*args, **kwargs):
            entered.set()
            await release.wait()
            raise RuntimeError('stale query failure')
        first = asyncio.create_task(history.backfill_recent_wars(db, fetch=stale_failure, now=NOW))
        await entered.wait()
        await history.backfill_recent_wars(db, fetch=AsyncMock(return_value={'wars': [war(1, 0)]}), now=NOW)
        release.set()
        await first
        assert not await store.history_report()
        assert (await store.get(PLAYER))['recent_wars'][0]['attacks_used'] == 0
    asyncio.run(run())


def test_usable_nonfinal_snapshot_needs_no_provider_and_receipts_are_bounded():
    async def run():
        db, store = await fixture()
        for version, age in [(history.HISTORY_VERSION-1, 1), (history.HISTORY_VERSION, 61), (history.HISTORY_VERSION+1, 1)]:
            await store.claim_history_fallback(CLAN, str(version)+str(age), version,
                                               ended=NOW-timedelta(days=age), now=NOW)
        row = {**snapshot(), 'war': war(1, 1)}
        page = AsyncMock(side_effect=AssertionError('Usable local war'))
        with patch.object(history.StrikeTracking, 'activity_history', AsyncMock(return_value=[row])), patch('utils.clashperk_reads.war_page', page):
            await history.backfill_recent_wars(db, now=NOW)
        receipts = (await store.history_clan(CLAN))['fallback_receipts']
        assert len(receipts) == 1 and next(iter(receipts.values()))['version'] == history.HISTORY_VERSION+1
        assert (await store.get(PLAYER))['recent_wars'][0]['attacks_used'] == 1
        page.assert_not_awaited()
    asyncio.run(run())


def test_failure_cache_and_token_share_the_same_fresh_state():
    async def run():
        db, store = await fixture()
        await store.save_history_clan(CLAN, {'wars': [
            {'war_key': 'latest', 'occurred_at': war(1)['end_time'], 'neutral': False,
             'members': [{'tag': PLAYER, 'attacks_used': 1}]}],
            'version': history.HISTORY_VERSION, 'failed_attempts': 0}, now=NOW)
        original = PlayerActivityStore.history_clan
        called = False
        async def changed_before_read(self, clan):
            nonlocal called
            if not called:
                called = True
                await self.save_history_clan(clan, {'wars': [
                    {'war_key': 'newest', 'occurred_at': war(2)['end_time'], 'neutral': False,
                     'members': [{'tag': PLAYER, 'attacks_used': 2}]}],
                    'version': history.HISTORY_VERSION, 'failed_attempts': 0}, now=NOW)
            return await original(self, clan)
        with patch.object(PlayerActivityStore, 'history_clan', changed_before_read):
            await history.backfill_recent_wars(db, fetch=AsyncMock(side_effect=RuntimeError('query')), now=NOW)
        assert (await store.history_clan(CLAN))['wars'][0]['war_key'] == 'newest'
    asyncio.run(run())
