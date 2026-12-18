"""Verify strike DM enrollment uses the existing observed snapshot boundary."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from utils.strike_tracking import StrikeTracking


def test_enrollment_and_completion_are_state_guarded():
    async def run():
        collection = SimpleNamespace(update_one=AsyncMock(return_value=SimpleNamespace(matched_count=1)))
        tracking = StrikeTracking(SimpleNamespace(strike_war_snapshots=collection))
        ended = datetime(2026, 12, 18, tzinfo=timezone.utc)
        tracking.snapshot = AsyncMock(return_value={'_id': '123:fixture-war'})
        envelope = {'revision': 4, 'groups': [{'member_id': 99, 'rows': []}]}

        assert await tracking.prepare_dm(123, {'end_time': ended}, envelope)
        collection.update_one.assert_awaited_once_with(
            {'_id': '123:fixture-war', 'end_time': ended, 'guild_id': 123, 'status': 'observing', 'seen_active': True,
             'strike_dm': {'$exists': False}, 'strike_dm_done': {'$exists': False}},
            {'$set': {'strike_dm': envelope}},
        )

        collection.update_one.reset_mock()
        assert await tracking.dm_done('123:fixture-war')
        collection.update_one.assert_awaited_once_with(
            {'_id': '123:fixture-war', 'status': 'finalized', 'strike_dm': {'$exists': True},
             'strike_dm_done': {'$ne': True}},
            {'$set': {'strike_dm_done': True}, '$unset': {'strike_dm': ''}},
        )

    asyncio.run(run())


def test_pending_envelopes_are_finalized_projected_and_paginated():
    async def run():
        documents = [{'_id': '123:next', 'strike_dm': {'revision': 4, 'groups': []}}]
        cursor = MagicMock()
        cursor.sort.return_value = cursor
        cursor.limit.return_value = cursor
        cursor.to_list = AsyncMock(return_value=documents)
        collection = SimpleNamespace(find=MagicMock(return_value=cursor))
        tracking = StrikeTracking(SimpleNamespace(strike_war_snapshots=collection))

        assert await tracking.pending_dms(123, after_key='123:last', limit=100) == documents
        collection.find.assert_called_once_with(
            {'guild_id': 123, 'status': 'finalized', 'strike_dm': {'$exists': True},
             'strike_dm_done': {'$ne': True}, '_id': {'$gt': '123:last'}},
            {'_id': 1, 'strike_dm': 1},
        )
        cursor.sort.assert_called_once_with('_id', 1)
        cursor.limit.assert_called_once_with(20)
        cursor.to_list.assert_awaited_once_with(length=20)

    asyncio.run(run())
