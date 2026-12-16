"""Read-only Clash CWL endpoint adapter tests; all responses are injected."""

import asyncio
import json
import unittest
from unittest.mock import patch

from cwl_web.providers import FixtureProviders, LiveProviders, ProviderUnavailable


class Response:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self.body


class Session:
    def __init__(self, responses, calls):
        self.responses = list(responses)
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


class LeagueProviderTests(unittest.IsolatedAsyncioTestCase):
    def make_provider(self):
        return LiveProviders(coc_token="test-token", mongo_uri="", routes={})

    async def test_group_preserves_round_order_and_zero_placeholders(self):
        payload = {
            "state": "inWar", "season": "2026-10", "clans": [
                {"tag": "#R2Y", "name": "Example", "members": [
                    {"tag": "#P2Y", "name": "Player", "townHallLevel": 16},
                ]},
            ],
            "rounds": [
                {"warTags": ["#C2Y"]}, {"warTags": ["#0"]},
                {"warTags": ["#V2Y"]},
            ],
        }
        calls = []
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload)], calls)):
            result = await self.make_provider().league_group("R2Y")
        self.assertEqual(result["tag"], "#R2Y")
        self.assertEqual(result["state"], "WAR")
        self.assertEqual(result["rounds"], [
            {"war_tags": ["#C2Y"]}, {"war_tags": ["#0"]},
            {"war_tags": ["#V2Y"]},
        ])
        self.assertEqual(result["clans"][0]["members"][0]["town_hall"], 16)
        url, kwargs = calls[0]
        self.assertEqual(url, "https://api.clashofclans.com/v1/clans/%23R2Y/currentwar/leaguegroup")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-token")

    async def test_war_normalizes_both_sides_and_preserves_missing_attacks_as_unknown(self):
        payload = {
            "state": "warEnded", "teamSize": 15, "preparationStartTime": "20261001T000000.000Z",
            "startTime": "20261002T000000.000Z", "endTime": "20261003T000000.000Z",
            "clan": {"tag": "#R2Y", "name": "Example", "stars": 40, "destructionPercentage": 92.5, "members": [
                {"tag": "#P2Y", "name": "Attacked", "townhallLevel": 16,
                 "attacks": [{"stars": 2}, {"stars": 3}], "opponentAttacks": 1},
                {"tag": "#Q2Y", "name": "Pending", "townhallLevel": 15},
            ]},
            "opponent": {"tag": "#J2Y", "name": "Rival", "members": [
                {"tag": "#G2Y", "name": "Zero attacks", "attacks": []},
            ]},
        }
        calls = []
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload)], calls)):
            result = await self.make_provider().league_war("C2Y")
        self.assertEqual(result["state"], "ENDED")
        self.assertEqual(result["team_size"], 15)
        self.assertEqual(result["clan"]["stars"], 40)
        self.assertEqual(result["clan"]["destruction"], 92.5)
        self.assertEqual(result["clan"]["members"][0]["attacks"], [
            {"stars": stars, "destruction_percentage": None, "defender_tag": None,
             "defender_map_position": None} for stars in (2, 3)
        ])
        self.assertEqual(result["clan"]["members"][1]["attacks"], [])
        self.assertEqual(result["opponent"]["members"][0]["attacks"], [])
        self.assertEqual(calls[0][0], "https://api.clashofclans.com/v1/clanwarleagues/wars/%23C2Y")

    async def test_gapped_positions_rank_each_full_side_before_resolving_attacks(self):
        alphabet = "0289PYLQGRJCUV"
        suffixes = [first + second for first in alphabet for second in alphabet][:30]
        positions = list(range(1, 20)) + [21, 22, 23, 25, 26, 32, 33, 35, 38, 40, 41]
        payload = {"state": "warEnded", "teamSize": 30}
        for side, prefix, clan_tag in (("clan", "P", "#C2Y"), ("opponent", "Q", "#J2Y")):
            members = [
                {"tag": "#" + prefix + suffix, "name": "Fixture", "mapPosition": raw,
                 "attacks": []}
                for suffix, raw in zip(suffixes, positions)
            ]
            # Opposite lineups have distinct player order, so defender ranks
            # must come from that side rather than the attacker's raw position.
            if side == "opponent":
                members = list(reversed(members))
                for member, raw in zip(members, positions):
                    member["mapPosition"] = raw
            payload[side] = {"tag": clan_tag, "name": side, "members": members}
        attacker = payload["clan"]["members"][26]
        defender = payload["opponent"]["members"][29]
        attacker["attacks"] = [{"stars": 3, "destructionPercentage": 100,
                                 "defenderTag": defender["tag"]}]
        calls = []
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload)], calls)):
            result = await self.make_provider().league_war("#Y2Y")
        ours = {member["tag"]: member for member in result["clan"]["members"]}
        theirs = {member["tag"]: member for member in result["opponent"]["members"]}
        self.assertEqual([member["map_position"] for member in result["clan"]["members"]], list(range(1, 31)))
        self.assertEqual(ours[attacker["tag"]]["map_position_raw"], 35)
        self.assertEqual(ours[attacker["tag"]]["map_position"], 27)
        self.assertEqual(theirs[defender["tag"]]["map_position_raw"], 41)
        self.assertEqual(theirs[defender["tag"]]["map_position"], 30)
        self.assertEqual(ours[attacker["tag"]]["attacks"][0]["defender_map_position"], 30)
        self.assertEqual(len(calls), 1)

    async def test_equal_raw_positions_use_player_tag_and_invalid_raw_positions_stay_unknown(self):
        alphabet = "0289PYLQGRJCUV"
        suffixes = [first + second for first in alphabet for second in alphabet][:15]
        payload = {"state": "warEnded", "teamSize": 15}
        for side, prefix, clan_tag in (("clan", "P", "#C2Y"), ("opponent", "Q", "#J2Y")):
            payload[side] = {"tag": clan_tag, "name": side, "members": [
                {"tag": "#" + prefix + suffix, "name": "Fixture", "mapPosition": index,
                 "attacks": []}
                for index, suffix in enumerate(suffixes, 1)
            ]}
        first, second = payload["clan"]["members"][:2]
        first["mapPosition"] = second["mapPosition"] = 2
        payload["clan"]["members"][:2] = [second, first]
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload)], [])):
            result = await self.make_provider().league_war("#Y2Y")
        ordered_tags = sorted((first["tag"], second["tag"]))
        spots = {member["tag"]: member["map_position"] for member in result["clan"]["members"]}
        self.assertEqual([spots[player_tag] for player_tag in ordered_tags], [1, 2])
        for invalid in (None, True, 0, -1, 1.5, "16"):
            with self.subTest(raw=invalid):
                first["mapPosition"] = invalid
                with patch("cwl_web.providers.aiohttp.ClientSession",
                           side_effect=lambda **kw: Session([Response(payload)], [])):
                    result = await self.make_provider().league_war("#Y2Y")
                ours = result["clan"]["members"]
                self.assertTrue(all(member["map_position"] is None for member in ours))
                self.assertIsNone(next(member for member in ours if member["tag"] == first["tag"])["map_position_raw"])

    async def test_missing_attacks_during_preparation_remain_pending(self):
        payload = {
            "state": "PREPARATION",
            "clan": {"tag": "#R2Y", "name": "Example", "members": [
                {"tag": "#P2Y", "name": "Pending"},
            ]},
            "opponent": {"tag": "#J2Y", "name": "Rival", "members": []},
        }
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload)], [])):
            result = await self.make_provider().league_war("#C2Y")
        self.assertIsNone(result["clan"]["members"][0]["attacks"])

    async def test_http_status_is_available_without_exposing_error_body(self):
        calls = []
        payload = {"message": "contains private details"}
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(payload, status=403)], calls)):
            with self.assertRaises(ProviderUnavailable) as caught:
                await self.make_provider().league_group("#R2Y")
        self.assertEqual(caught.exception.status_code, 403)
        self.assertNotIn("private details", str(caught.exception))
        self.assertNotIn("test-token", str(caught.exception))

    async def test_malformed_round_or_attack_data_fails_closed(self):
        bad_group = {"state": "WAR", "season": "2026-10", "clans": [],
                     "rounds": [{"warTags": ["not a tag"]}]}
        bad_war = {"state": "WAR", "clan": {"tag": "#R2Y", "name": "A", "members": [
                       {"tag": "#P2Y", "name": "P", "attacks": [{"stars": 4}]},
                   ]},
                   "opponent": {"tag": "#J2Y", "name": "B", "members": []}}
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(bad_group)], [])):
            with self.assertRaises(ProviderUnavailable):
                await self.make_provider().league_group("#R2Y")
        with patch("cwl_web.providers.aiohttp.ClientSession",
                   side_effect=lambda **kw: Session([Response(bad_war)], [])):
            with self.assertRaises(ProviderUnavailable):
                await self.make_provider().league_war("#C2Y")

    async def test_fixture_provider_does_not_invent_league_results(self):
        fixture = FixtureProviders("owner")
        with self.assertRaises(ProviderUnavailable):
            await fixture.league_group("#R2Y")
        with self.assertRaises(ProviderUnavailable):
            await fixture.league_war("#C2Y")


if __name__ == "__main__":
    unittest.main()
