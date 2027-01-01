"""Matching uses verified current identity without mutating stored card groups."""
import asyncio
from copy import deepcopy

import pytest

from tests.test_card_collections409 import fixture, save, PET, PET2
from utils.card_event_settings import CardAccessError


def test_current_clan_and_account_owner_drive_matches_without_a_save():
    async def run():
        mongo, store = fixture()
        await save(store, missing=[PET], spare=[PET2])
        await save(store, "#GYY", "456", missing=[PET2], spare=[PET])
        await save(store, "#LYY", "789", missing=[PET2], spare=[PET])
        before = deepcopy(mongo.card_collections.rows)
        result = await store.matches(
            "#PYY", ["#QYY"], owned_tags=["#PYY", "#LYY"],
            own_account={"tag": "#PYY", "player_name": "Current player",
                         "clan_tag": "#QYY", "discord_id": "456"},
        )
        assert result["have"] == result["need"] == []
        assert mongo.card_collections.rows == before
        outside = await store.matches(
            "#PYY", ["#QYY"], own_account={"tag": "#PYY", "player_name": "Current player",
                                            "clan_tag": "#RYY", "discord_id": "123"},
        )
        assert outside["have"] == outside["need"] == []
        with pytest.raises(CardAccessError):
            await store.matches("#PYY", ["#QYY"], own_account={"tag": "#GYY"})
    asyncio.run(run())
