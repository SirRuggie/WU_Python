"""Bounded read plans for /members, with collection sentinels only."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from utils.player_activity_store import PlayerActivityStore
from utils.clan_directory import active_clan_query
from utils.strike_store import StrikeService


def test_player_fields_are_tag_scoped_and_watermark_is_one_document():
    calls = []
    def find(query, projection):
        calls.append((query, projection))
        return NS(to_list=AsyncMock(return_value=[]))
    newest = datetime(2026, 12, 30, tzinfo=timezone.utc)
    collection = NS(find=find, find_one=AsyncMock(return_value={'updated_at': newest}))
    store = PlayerActivityStore(NS(player_activity=collection))
    assert asyncio.run(store.for_clan_members(['#PY0', '#PY2'])) == []
    assert calls[0][0] == {'_id': {'$in': ['#PY0', '#PY2']}, 'kind': {'$ne': 'history_clan'}}
    assert set(calls[0][1]) == {'_id', 'tag', 'last_seen_at', 'last_seen_source', 'left_at', 'current_clan_tag'}
    asyncio.run(store.for_clan_members(['#PY0'], wars=True))
    assert 'last_seen_at' not in calls[1][1]
    assert 'recent_wars.attacks_used' in calls[1][1]
    assert asyncio.run(store.latest_tracking_update()) == newest
    collection.find_one.assert_awaited_once_with(
        {'kind': {'$ne': 'history_clan'}, 'updated_at': {'$type': 'date'}},
        {'_id': 0, 'updated_at': 1}, sort=[('updated_at', -1)],
    )


def test_ledger_read_uses_same_disposition_query_and_needed_fields():
    from utils.strike_activity_summary import observation_query, record_query
    from utils.strike_activity_projection import FIELDS
    calls = []
    def find(query, projection):
        calls.append((query, projection))
        return NS(to_list=AsyncMock(return_value=[]))
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    service = StrikeService(NS(strike_records=NS(find=find)))
    assert asyncio.run(service.activity_observations_for(1, ['#PY0'], now=now)) == []
    assert calls == [(observation_query(record_query(1, ['#PY0'], now)),
                      {'_id': 0, **{field: 1 for field in FIELDS}})]


@pytest.mark.parametrize('owner', ['activity', 'ledger'])
def test_more_than_fifty_tags_rejected_before_collection_read(owner):
    # Use valid unique Clash tags while staying below the tag length limit.
    tags = ['#PY' + ''.join('P' if bit == '1' else 'Y' for bit in f'{i:06b}') for i in range(51)]
    if owner == 'activity':
        call = PlayerActivityStore(NS(player_activity=object())).for_clan_members(tags)
    else:
        call = StrikeService(NS()).activity_observations_for(1, tags)
    with pytest.raises(ValueError, match='50'):
        asyncio.run(call)


def test_rejoin_receipt_read_is_guild_and_tag_scoped():
    calls = []
    to_list = AsyncMock(return_value=[])
    def find(query, projection):
        calls.append((query, projection))
        return NS(to_list=to_list)
    service = StrikeService(NS(strike_profiles=NS(find=find)))
    assert asyncio.run(service.activity_memberships_for(1, ['#PY0'])) == []
    assert calls == [({'guild_id': 1, 'player_tag': {'$in': ['#PY0']}},
                      {'_id': 0, 'player_tag': 1, 'current_clan_tag': 1, 'roster_seen_at': 1,
                       'departed_clan_tag': 1, 'departed_last_seen_at': 1})]
    to_list.assert_awaited_once_with(length=50)


def test_rejoin_receipts_reject_more_than_one_clan_before_read():
    tags = ['#PY' + ''.join('P' if bit == '1' else 'Y' for bit in f'{i:06b}') for i in range(51)]
    with pytest.raises(ValueError, match='50'):
        asyncio.run(StrikeService(NS()).activity_memberships_for(1, tags))


def test_optional_clan_metadata_read_is_bounded_and_uses_active_predicate():
    calls = []
    rows = [dict(tag='#PY0', type='FWA'), dict(tag='#PY2', type='FWA', archived=True),
            dict(tag='#PY8', type='Awaiting'), dict(tag='#PY9', type='FWA', active=False)]
    to_list = AsyncMock(return_value=rows)
    def find(query, projection):
        calls.append((query, projection))
        return NS(to_list=to_list)
    service = StrikeService(NS(clans=NS(find=find)))
    tags = {'#PY0', '#PY2', '#PY8', '#PY9', '#PYY'}
    assert asyncio.run(service.activity_clans_for(tags)) == {'#PY0'}
    assert calls[0][0] == active_clan_query({'tag': {'$in': sorted(tags)}})
    assert set(calls[0][1]) == {'_id', 'tag', 'type', 'active', 'status', 'archived', 'removed', 'deleted', 'removed_at', 'deleted_at'}
    to_list.assert_awaited_once_with(length=100)
    with pytest.raises(ValueError, match='100'):
        asyncio.run(StrikeService(NS()).activity_clans_for([f'clan{i}' for i in range(101)]))
