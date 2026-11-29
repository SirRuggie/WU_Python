"""coc.py must build a Clan when clanCapital has no districts list."""

import asyncio
from unittest.mock import patch

import coc
import pytest

from utils import coc_compat
from utils.startup import create_clash_client


def _clan_payload(capital):
    payload = {
        "tag": "#2PP",
        "name": "Fixture Clan",
        "type": "inviteOnly",
        "clanLevel": 10,
        "clanPoints": 1000,
        "clanBuilderBasePoints": 900,
        "clanCapitalPoints": 500,
        "members": 1,
        "memberList": [
            {
                "tag": "#PLAYER1",
                "name": "Fixture Player",
                "role": "member",
                "expLevel": 100,
                "trophies": 2000,
                "builderBaseTrophies": 1500,
                "clanRank": 1,
                "previousClanRank": 1,
                "donations": 0,
                "donationsReceived": 0,
            }
        ],
    }
    if capital is not None:
        payload["clanCapital"] = capital
    return payload


@pytest.fixture(autouse=True)
def _patched():
    coc_compat.apply()


def test_capital_without_districts_builds_clan():
    clan = coc.Clan(data=_clan_payload({"capitalHallLevel": 8}), client=None)

    assert clan.tag == "#2PP"
    assert clan.capital_districts == []
    assert [m.tag for m in clan.members] == ["#PLAYER1"]


def test_capital_with_null_districts_builds_clan():
    clan = coc.Clan(data=_clan_payload({"capitalHallLevel": 8, "districts": None}), client=None)

    assert clan.capital_districts == []


def test_districts_still_parsed_when_present():
    capital = {
        "capitalHallLevel": 8,
        "districts": [
            {"id": 70000000, "name": "Capital Peak", "districtHallLevel": 8},
            {"id": 70000001, "name": "Barbarian Camp", "districtHallLevel": 5},
        ],
    }
    clan = coc.Clan(data=_clan_payload(capital), client=None)

    assert [d.hall_level for d in clan.capital_districts] == [8, 5]


def test_missing_or_empty_capital_unchanged():
    assert coc.Clan(data=_clan_payload(None), client=None).capital_districts == []
    assert coc.Clan(data=_clan_payload({}), client=None).capital_districts == []


def test_payload_not_mutated():
    payload = _clan_payload({"capitalHallLevel": 8})
    coc.Clan(data=payload, client=None)

    assert "districts" not in payload["clanCapital"]


def test_apply_is_idempotent():
    first = coc.Clan._from_data
    coc_compat.apply()

    assert coc.Clan._from_data is first


def test_clash_client_factory_installs_patch():
    async def build():
        return create_clash_client()

    with patch.object(coc_compat, "apply") as apply:
        client = asyncio.run(build())

    apply.assert_called_once_with()
    assert isinstance(client, coc.Client)
