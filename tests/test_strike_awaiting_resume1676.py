"""Paused scanner eligibility must not retire durable in-flight war observations."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from extensions.commands import strikes
from utils.clan_directory import AWAITING
from utils.strike_official import normalize
from tests.test_strike_official import CLAN, Rows, real_war, tracking


@pytest.mark.parametrize('pause', [{'type': AWAITING}, {'archived': True}, {'removed': True}])
def test_paused_stored_clan_preserves_snapshot_then_resumes_to_final(monkeypatch, pause):
    async def run():
        owner = tracking()
        mongo = owner.mongo
        mongo.clans = Rows()
        mongo.clans.rows['clan'] = {'tag': CLAN, 'type': 'FWA'}
        official_final = real_war('warEnded')
        final = normalize(official_final, CLAN)
        await owner.observe(strikes.WARRIORS_UNITED_GUILD_ID, {**final, 'state': 'inWar'},
                            now=final['end_time'] - timedelta(minutes=5))
        before = deepcopy(mongo.strike_war_snapshots.rows)
        store = SimpleNamespace(ensure_indexes=AsyncMock(), sync_roster=AsyncMock(),
            process_war=AsyncMock(return_value={'deferred_count': 0}))
        owner.ensure_indexes = AsyncMock()
        owner.begin = AsyncMock(return_value=final['end_time'])
        owner.finish = AsyncMock()
        owner.rows = AsyncMock(return_value=[])
        owner.pending_finals = AsyncMock(return_value=[])
        owner.abandon_older = AsyncMock(return_value=0)
        owner.defer_due = AsyncMock()
        monkeypatch.setattr(strikes, 'service', lambda *_: store)
        monkeypatch.setattr(strikes, 'StrikeTracking', lambda _: owner)
        monkeypatch.setattr(strikes, '_warm_weight_cache', AsyncMock())
        monkeypatch.setattr(strikes, '_league_observations', AsyncMock(return_value=[]))
        client = SimpleNamespace(get_clan=AsyncMock(return_value=SimpleNamespace(members=[])),
            get_clan_war=AsyncMock(return_value=official_final))
        mongo.clans.rows['clan'].update(pause)
        await strikes.scan_once(mongo, SimpleNamespace(), client)
        assert mongo.strike_war_snapshots.rows == before
        client.get_clan.assert_not_awaited()
        client.get_clan_war.assert_not_awaited()
        store.process_war.assert_not_awaited()
        # Resume before the ended payload is processed: the observing receipt
        # remains eligible and the ordinary finalization path records this war.
        mongo.clans.rows['clan'] = {'tag': CLAN, 'type': 'FWA'}
        await strikes.scan_once(mongo, SimpleNamespace(), client)
        assert (await owner.snapshot(strikes.WARRIORS_UNITED_GUILD_ID, final))['status'] == 'finalized'
        store.process_war.assert_awaited_once()
        owner.defer_due.assert_not_awaited()
    asyncio.run(run())


def test_actual_clan_document_removal_still_abandons_observing_snapshot(monkeypatch):
    async def run():
        owner = tracking()
        final = normalize(real_war('warEnded'), CLAN)
        await owner.observe(strikes.WARRIORS_UNITED_GUILD_ID, {**final, 'state': 'inWar'},
                            now=final['end_time'] - timedelta(minutes=5))
        mongo = owner.mongo
        mongo.clans = Rows()
        owner.ensure_indexes = AsyncMock()
        monkeypatch.setattr(strikes, 'StrikeTracking', lambda _: owner)
        monkeypatch.setattr(strikes, 'service', lambda *_: SimpleNamespace(ensure_indexes=AsyncMock()))
        monkeypatch.setattr(strikes, '_warm_weight_cache', AsyncMock())
        client = SimpleNamespace(get_clan=AsyncMock(), get_clan_war=AsyncMock())
        await strikes.scan_once(mongo, SimpleNamespace(), client)
        snapshot = await owner.snapshot(strikes.WARRIORS_UNITED_GUILD_ID, final)
        assert snapshot['status'] == 'abandoned' and snapshot['purge_after']
        client.get_clan.assert_not_awaited()
        client.get_clan_war.assert_not_awaited()
    asyncio.run(run())
