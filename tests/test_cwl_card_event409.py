"""Clash of Cards HTTP checks with synthetic accounts and isolated Mongo data."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest
from pathlib import Path
import tempfile

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import test_cwl_web_roster as fixture
from tests.test_card_collections409 import Collection
from utils import card_season, recruit_links
from utils.card_collections import CardCollections
from utils.card_event_settings import CardEventSettings
from utils.constants import WARRIORS_UNITED_GUILD_ID


ROLE = "111111111111111111"
OTHER_ROLE = "222222222222222222"
PET = card_season.card_ids("pets")[0]
PET2 = card_season.card_ids("pets")[1]


class Clans:
    def __init__(self):
        self.rows = [{"tag": "#R2Y", "name": "Family", "type": "Tactical"},
                     {"tag": "#J2Y", "name": "Awaiting", "type": "Awaiting"}]
        self.query = None

    def find(self, query, projection):
        self.query = deepcopy(query)
        return SimpleNamespace(to_list=AsyncMock(return_value=deepcopy(self.rows)))


class CardEventHTTP(unittest.IsolatedAsyncioTestCase):
    auth = fixture.RosterTests.auth
    call = fixture.RosterTests.call

    async def asyncSetUp(self):
        await fixture.RosterTests.asyncSetUp(self)
        self.mongo = SimpleNamespace(bot_config=Collection(), card_collections=Collection(), clans=Clans())
        self.app["server_management_mongo"] = self.mongo
        self.resolve = AsyncMock(return_value=recruit_links.LinksResult(
            sources={"#P2Y": ("ClashPerk",)}, verified={"#P2Y": False},
        ))
        self.app["card_event_link_resolver"] = self.resolve
        async def roster(clan):
            tags = {"#P2Y"}
            tags.update(row["tag"] for row in self.mongo.card_collections.rows.values()
                        if row.get("clan_tag") == clan)
            return {"tag": clan, "members": [{"tag": tag} for tag in tags]}
        self.providers.clan_roster = roster

        self.current_roles = [ROLE]
        self.role_failure = False
        self.discord_calls = []

        async def discord(method, path, **kwargs):
            self.discord_calls.append((method, path))
            if self.role_failure:
                raise web.HTTPServiceUnavailable(text="Fixture role lookup failed")
            if path.endswith("/roles"):
                return [{"id": ROLE, "name": "WU family member"},
                        {"id": OTHER_ROLE, "name": "Other"}]
            if path.endswith("/members"):
                return [{"nick": "Fixture Member", "roles": [ROLE],
                         "user": {"id": "333333333333333333", "username": "fixture"}}]
            uid = path.rsplit("/", 1)[-1]
            return {"user": {"id": uid, "username": "Fixture"}, "roles": self.current_roles}

        self.app["server_management_discord"] = discord

    async def asyncTearDown(self):
        await fixture.RosterTests.asyncTearDown(self)

    async def configure(self, enabled=True, role_id=ROLE, revision=0):
        return await self.call("PATCH", "/event-cards/settings", self.owner,
                               json={"revision": revision, "enabled": enabled, "role_id": role_id})

    async def save(self, tag="#P2Y", group="pets", revision=0, missing=(), spare=()):
        return await self.call("PATCH", f"/event-cards/accounts/%23{tag[1:]}/groups/{group}", self.member,
                               json={"revision": revision, "missing": list(missing), "spare": list(spare)})

    async def test_off_by_default_hides_feature_and_denies_every_card_read(self):
        response = await self.call("GET", "/event-cards/access", self.member)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["enabled"], False)
        for path in ("/me", "/everyone", "/everyone/%23P2Y", "/accounts/%23P2Y/matches"):
            result = await self.call("GET", "/event-cards" + path, self.member)
            self.assertEqual(result.status, 403)
        self.resolve.assert_not_awaited()
        self.assertFalse(self.mongo.card_collections.rows)

    async def test_owner_settings_access_role_required_revision_and_csrf(self):
        self.assertEqual((await self.configure(role_id=None)).status, 400)
        self.assertEqual((await self.configure(role_id="999999999999999999")).status, 400)
        self.assertEqual((await self.configure()).status, 200)
        self.assertEqual((await self.configure()).status, 409)
        result = await self.call("GET", "/event-cards/access", self.owner)
        self.assertTrue((await result.json())["can_open"])
        self.assertEqual((await self.call("GET", "/event-cards/settings", self.member)).status, 403)
        self.assertEqual((await self.call("PATCH", "/event-cards/settings", self.member,
                                        json={"revision": 1, "enabled": False, "role_id": ROLE})).status, 403)
        bad_csrf = dict(self.owner, **{"X-CSRF-Token": "wrong"})
        self.assertEqual((await self.call("PATCH", "/event-cards/settings", bad_csrf,
                                        json={"revision": 1, "enabled": False, "role_id": ROLE})).status, 403)

    async def test_role_refusal_removed_role_and_role_failure_fail_closed(self):
        await self.configure()
        self.current_roles = []
        result = await self.call("GET", "/event-cards/access", self.member)
        self.assertFalse((await result.json())["can_open"])
        self.assertEqual((await self.call("GET", "/event-cards/me", self.member)).status, 403)
        self.app["dashboard_staff_member_roles"]["roles"].clear()
        self.role_failure = True
        result = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(result.status, 503)
        self.assertIn("Try again", (await result.json())["error"])
        self.resolve.assert_not_awaited()

    async def test_role_cache_expires_and_event_switch_is_never_cached(self):
        from cwl_web import access_settings
        clock = [100.0]
        with patch.object(access_settings, "_role_clock", lambda: clock[0]):
            await self.configure()
            first = await self.call("GET", "/event-cards/me", self.member)
            self.assertEqual(first.status, 200)
            self.current_roles = []
            self.assertEqual((await self.call("GET", "/event-cards/me", self.member)).status, 200)
            clock[0] += 31
            self.assertEqual((await self.call("GET", "/event-cards/me", self.member)).status, 403)
        self.assertEqual((await self.configure(enabled=False, revision=1)).status, 200)
        self.assertEqual((await self.call("GET", "/event-cards/me", self.owner)).status, 403)

    async def test_clashperk_only_accounts_family_scope_and_no_private_storage_fields(self):
        await self.configure()
        result = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(result.status, 200)
        body = await result.json()
        self.assertEqual(body["accounts"][0]["tag"], "#P2Y")
        self.assertEqual([len(group["cards"]) for group in body["groups"]], [24, 19, 12, 6])
        self.assertEqual(body["collections"][0]["groups"], {})
        self.assertNotIn("asks", body["collections"][0])
        self.assertNotIn("_id", body["collections"][0])
        self.assertEqual(self.mongo.clans.query["type"], {"$ne": "Awaiting"})
        self.resolve.return_value = recruit_links.LinksResult(sources={"#Q2Y": ("ClashPerk",)})
        result = await self.call("GET", "/event-cards/me", self.member)
        body = await result.json()
        self.assertEqual(body["accounts"][0]["tag"], "#Q2Y")
        self.assertIs(body["accounts"][0]["in_family"], False)

    async def test_source_outage_and_player_failure_cannot_return_empty(self):
        await self.configure()
        for unavailable in (("ClashKing",), ("ClashPerk",), ("ClashKing", "ClashPerk")):
            self.resolve.return_value = recruit_links.LinksResult(unavailable=unavailable)
            self.assertEqual((await self.call("GET", "/event-cards/me", self.member)).status, 503)
        self.resolve.return_value = recruit_links.LinksResult(sources={"#P2Y": ("ClashPerk",)})
        self.providers.player = AsyncMock(side_effect=RuntimeError("Fixture upstream unavailable"))
        self.assertEqual((await self.call("GET", "/event-cards/me", self.member)).status, 503)

    async def test_group_save_conflict_other_group_visibility_and_foreign_account(self):
        await self.configure()
        result = await self.save(missing=[PET])
        self.assertEqual(result.status, 200)
        self.assertEqual((await result.json())["collection"]["groups"]["pets"]["revision"], 1)
        self.assertEqual((await self.save(missing=[PET2])).status, 409)
        self.assertEqual((await self.save(group="heroes")).status, 200)
        self.assertEqual((await self.call("PATCH", "/event-cards/accounts/%23P2Y/visibility", self.member,
                                        json={"revision": 0, "visible": False})).status, 200)
        self.assertEqual((await self.save(revision=1, spare=[PET])).status, 200)
        self.assertEqual((await self.save(tag="#Q2Y")).status, 403)
        self.assertEqual((await self.save(tag="#G2Y")).status, 403)

    async def test_event_disabled_during_link_read_refuses_mutation(self):
        await self.configure()

        async def player(tag):
            await CardEventSettings(self.mongo).configure(1, False, ROLE, "505227988229554179")
            return self.providers.players[tag]

        self.providers.player = player
        self.assertEqual((await self.save(missing=[PET])).status, 403)
        self.assertFalse(self.mongo.card_collections.rows)

    async def test_off_and_on_keep_existing_cards_without_a_write(self):
        await self.configure()
        await self.save(missing=[PET])
        before = deepcopy(self.mongo.card_collections.rows)
        await self.configure(enabled=False, revision=1)
        self.assertEqual((await self.call("GET", "/event-cards/everyone", self.member)).status, 403)
        await self.configure(enabled=True, revision=2)
        result = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual((await result.json())["collections"][0]["groups"]["pets"]["missing"], [PET])
        self.assertEqual(before, self.mongo.card_collections.rows)

    async def test_hidden_nonfamily_and_unsaved_accounts_are_not_public(self):
        await self.configure()
        store = CardCollections(self.mongo)
        for tag, visible, clan, saved in (("#Q2Y", True, "#R2Y", True),
                                          ("#G2Y", False, "#R2Y", True),
                                          ("#L2Y", True, "#J2Y", True),
                                          ("#C2Y", True, "#R2Y", False)):
            if saved:
                row = await store.save_group(tag, "333333333333333333", 0, "pets", [], [PET],
                                             player_name="Other member", clan_tag=clan)
                if not visible:
                    await store.set_visible(tag, "333333333333333333", row["visibility_revision"], False,
                                            player_name="Other member", clan_tag=clan)
            else:
                await store.set_visible(tag, "333333333333333333", 0, True,
                                        player_name="Other member", clan_tag=clan)
        result = await self.call("GET", "/event-cards/everyone", self.member)
        self.assertEqual(result.status, 200)
        self.assertEqual([row["tag"] for row in (await result.json())["accounts"]], ["#Q2Y"])
        for tag in ("#G2Y", "#L2Y", "#C2Y"):
            self.assertEqual((await self.call("GET", "/event-cards/everyone/%23" + tag[1:], self.member)).status, 403)
        self.assertEqual((await self.call("GET", "/event-cards/everyone/%23Q2Y", self.member)).status, 200)

    async def test_member_and_card_search_and_matches_pagination(self):
        await self.configure()
        await self.save(missing=[PET], spare=[PET2])
        store = CardCollections(self.mongo)
        for tag, uid in (("#Q2Y", "333333333333333333"), ("#G2Y", "444444444444444444")):
            await store.save_group(tag, uid, 0, "pets", [PET2], [PET],
                                   player_name="Partner " + tag, clan_tag="#R2Y")
        result = await self.call("GET", "/event-cards/everyone?search=Fixture%20Member", self.member)
        body = await result.json()
        self.assertEqual(result.status, 200)
        self.assertEqual([row["tag"] for row in body["accounts"]], ["#Q2Y"])
        result = await self.call("GET", "/event-cards/everyone?search=L.A.S.S.I", self.member)
        self.assertEqual((await result.json())["card_results"][0]["have_spare"], 2)
        result = await self.call("GET", "/event-cards/accounts/%23P2Y/matches?limit=1&offset=1", self.member)
        body = await result.json()
        self.assertEqual(result.status, 200)
        self.assertEqual(body["have_total"], 2)
        self.assertEqual(len(body["have"]), 1)
        self.assertEqual(body["have"][0]["clan_name"], "Family")
        self.assertNotIn("asks", body["have"][0])

    async def test_expired_membership_failure_is_not_reused_and_departure_is_hidden(self):
        from cwl_web import card_event
        await self.configure()
        await self.save(missing=[PET])
        clock = [100.0]
        with patch.object(card_event, "_membership_clock", lambda: clock[0]):
            result = await self.call("GET", "/event-cards/everyone", self.member)
            self.assertEqual(len((await result.json())["accounts"]), 1)
            self.providers.clan_roster = AsyncMock(side_effect=RuntimeError("Fixture roster outage"))
            clock[0] = 129.0
            self.assertEqual((await self.call("GET", "/event-cards/everyone", self.member)).status, 200)
            clock[0] = 131.0
            self.assertEqual((await self.call("GET", "/event-cards/everyone", self.member)).status, 503)
            self.assertNotIn("members", self.app["card_event_membership_cache"])
            self.providers.clan_roster = AsyncMock(return_value={"tag": "#R2Y", "members": []})
            result = await self.call("GET", "/event-cards/everyone", self.member)
            self.assertEqual((await result.json())["accounts"], [])
            self.assertEqual((await self.call("GET", "/event-cards/everyone/%23P2Y", self.member)).status, 403)

    async def test_no_auth_invalid_query_and_malformed_json_refuse(self):
        self.assertEqual((await self.client.get("/api/cwl/event-cards/me")).status, 401)
        await self.configure()
        for path in ("/me?guild_id=123", "/everyone?limit=500", "/everyone?offset=-1",
                     "/everyone?card=unknown", "/everyone?search=" + "x" * 101):
            self.assertEqual((await self.call("GET", "/event-cards" + path, self.member)).status, 400)
        self.assertEqual((await self.call("PATCH", "/event-cards/accounts/%23P2Y/groups/pets", self.member,
                                        json={"revision": 0, "missing": []})).status, 400)



    async def test_link_failure_returns_only_fixed_linked_account_text(self):
        await self.configure()
        self.resolve.side_effect = RuntimeError("private upstream response")
        response = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(response.status, 503)
        self.assertEqual((await response.json())["error"], "Linked accounts could not be checked. Try again.")
        self.assertFalse(self.mongo.card_collections.rows)

    async def test_me_town_hall_order_and_partial_account_metadata(self):
        await self.configure()
        self.resolve.return_value = recruit_links.LinksResult(
            sources={"#P2Y": ("ClashPerk",), "#Q2Y": ("ClashPerk",), "#G2Y": ("ClashPerk",)},
            unavailable=("ClashKing",),
        )
        async def player(tag):
            if tag == "#G2Y":
                raise RuntimeError("private upstream text")
            return {"tag": tag, "name": "Zed" if tag == "#Q2Y" else "Amy",
                    "current_clan_tag": "#R2Y", "town_hall": 18 if tag == "#Q2Y" else None}
        self.providers.player = player
        response = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(response.status, 200)
        body = await response.json()
        self.assertTrue(body["accounts_incomplete"])
        self.assertEqual([row["tag"] for row in body["accounts"]], ["#Q2Y", "#P2Y"])
        self.assertEqual([row["town_hall"] for row in body["accounts"]], [18, None])
        self.assertEqual([row["tag"] for row in body["collections"]], ["#Q2Y", "#P2Y"])
        self.assertFalse(self.mongo.card_collections.rows)


    async def test_own_accounts_any_clan_save_and_visibility_with_server_flags(self):
        await self.configure()
        profiles = {
            "#P2Y": {"tag": "#P2Y", "name": "Family", "current_clan_tag": "#R2Y"},
            "#Q2Y": {"tag": "#Q2Y", "name": "Outside", "current_clan_tag": "#G2Y", "current_clan_name": "Other"},
            "#L2Y": {"tag": "#L2Y", "name": "No clan"},
        }
        self.resolve.return_value = recruit_links.LinksResult(sources={tag: ("ClashPerk",) for tag in profiles})
        self.providers.player = AsyncMock(side_effect=lambda tag: profiles[tag])
        result = await self.call("GET", "/event-cards/me", self.member)
        body = await result.json()
        self.assertEqual({row["tag"]: row["in_family"] for row in body["accounts"]},
                         {"#P2Y": True, "#Q2Y": False, "#L2Y": False})
        for tag in profiles:
            self.assertEqual((await self.save(tag=tag, missing=[PET])).status, 200)
            self.assertEqual((await self.call("PATCH", f"/event-cards/accounts/%23{tag[1:]}/visibility", self.member,
                                             json={"revision": 0, "visible": False})).status, 200)
        for path, payload in (("groups/pets", {"revision": 1, "missing": [], "spare": [], "in_family": True}),
                              ("visibility", {"revision": 1, "visible": True, "in_family": True})):
            result = await self.call("PATCH", "/event-cards/accounts/%23Q2Y/" + path, self.member, json=payload)
            self.assertEqual(result.status, 400)
        self.assertEqual((await self.save(tag="#J2Y")).status, 403)
        self.assertEqual((await self.call("PATCH", "/event-cards/accounts/%23J2Y/visibility", self.member,
                                         json={"revision": 0, "visible": True})).status, 403)
        self.assertIsNone((await CardCollections(self.mongo).read("#L2Y"))["clan_tag"])

    async def test_saved_outside_account_appears_on_join_then_disappears_without_resave(self):
        from cwl_web import card_event
        clock = [100.0]
        await self.configure()
        with patch.object(card_event, "_membership_clock", lambda: clock[0]):
            self.providers.player = AsyncMock(return_value={"tag": "#P2Y", "name": "Outside", "current_clan_tag": "#G2Y"})
            self.assertEqual((await self.save(missing=[PET])).status, 200)
            store = CardCollections(self.mongo)
            await store.save_group("#Q2Y", "333333333333333333", 0, "pets", [], [PET],
                                   player_name="Partner", clan_tag="#R2Y")
            before = deepcopy(self.mongo.card_collections.rows)
            self.providers.clan_roster = AsyncMock(return_value={"tag": "#R2Y", "members": [{"tag": "#Q2Y"}]})
            result = await self.call("GET", "/event-cards/everyone?card=" + PET, self.member)
            body = await result.json()
            self.assertEqual([row["tag"] for row in body["accounts"]], ["#Q2Y"])
            self.assertEqual((await self.call("GET", "/event-cards/everyone/%23P2Y", self.member)).status, 403)
            self.assertEqual((await self.call("GET", "/event-cards/accounts/%23P2Y/matches", self.member)).status, 403)
            self.providers.player = AsyncMock(return_value={"tag": "#P2Y", "name": "Joined", "current_clan_tag": "#R2Y"})
            self.providers.clan_roster.return_value = {"tag": "#R2Y", "members": [{"tag": "#P2Y"}, {"tag": "#Q2Y"}]}
            clock[0] += 31
            result = await self.call("GET", "/event-cards/everyone/%23P2Y", self.member)
            self.assertEqual(result.status, 200)
            self.assertEqual((await result.json())["collection"]["groups"]["pets"]["missing"], [PET])
            result = await self.call("GET", "/event-cards/accounts/%23P2Y/matches", self.member)
            self.assertEqual((await result.json())["have_total"], 1)
            self.providers.clan_roster.return_value = {"tag": "#R2Y", "members": [{"tag": "#Q2Y"}]}
            clock[0] += 31
            self.assertEqual((await self.call("GET", "/event-cards/everyone/%23P2Y", self.member)).status, 403)
            self.assertEqual((await self.call("GET", "/event-cards/accounts/%23P2Y/matches", self.member)).status, 403)
            self.assertEqual(before, self.mongo.card_collections.rows)

    async def test_membership_cache_shares_sequential_and_concurrent_requests_for_30_seconds(self):
        from cwl_web import card_event
        await self.configure()
        await self.save(missing=[PET])
        clock = [100.0]
        async def roster(tag):
            await asyncio.sleep(0.01)
            return {"tag": tag, "members": [{"tag": "#P2Y"}]}
        self.providers.clan_roster = AsyncMock(side_effect=roster)
        with patch.object(card_event, "_membership_clock", lambda: clock[0]):
            results = await asyncio.gather(*(
                self.call("GET", "/event-cards/everyone", self.member) for _ in range(2)))
            self.assertTrue(all(result.status == 200 for result in results))
            self.assertEqual(self.providers.clan_roster.await_count, 1)
            self.assertEqual((await self.call("GET", "/event-cards/everyone/%23P2Y", self.member)).status, 200)
            self.assertEqual((await self.call("GET", "/event-cards/accounts/%23P2Y/matches", self.member)).status, 200)
            self.assertEqual(self.providers.clan_roster.await_count, 1)
            clock[0] = 131.0
            self.assertEqual((await self.call("GET", "/event-cards/everyone", self.member)).status, 200)
            self.assertEqual(self.providers.clan_roster.await_count, 2)

    async def test_404_deleted_profiles_keep_other_accounts_usable_without_warning(self):
        await self.configure()
        self.resolve.return_value = recruit_links.LinksResult(
            sources={"#P2Y": ("ClashPerk",), "#Q2Y": ("ClashKing",)})
        async def player(tag):
            if tag == "#Q2Y":
                raise web.HTTPNotFound(text="Synthetic unavailable linked profile")
            return {"tag": tag, "name": "Loaded", "current_clan_tag": "#R2Y"}
        self.providers.player = player
        result = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(result.status, 200)
        body = await result.json()
        self.assertFalse(body["accounts_incomplete"])
        self.assertEqual([row["tag"] for row in body["accounts"]], ["#P2Y"])
        self.assertEqual((await self.save()).status, 200)
        self.assertEqual((await self.save(tag="#Q2Y")).status, 403)
        self.providers.player = AsyncMock(side_effect=web.HTTPNotFound())
        result = await self.call("GET", "/event-cards/me", self.member)
        self.assertEqual(result.status, 200)
        body = await result.json()
        self.assertEqual(body["accounts"], [])
        self.assertFalse(body["accounts_incomplete"])
        self.assertEqual((await self.save()).status, 403)


def test_card_route_survives_signin_with_allowlisted_tab():
    from cwl_web.app import login_destination, saved_login_destination
    assert login_destination({"view": "card-event"}) == "/events/cards"
    assert login_destination({"view": "card-event", "tab": "trades"}) == "/events/cards?tab=trades"
    assert saved_login_destination(SimpleNamespace(cookies={"wu_login_page": "/events/cards?tab=everyone"})) == "/events/cards?tab=everyone"
    assert saved_login_destination(SimpleNamespace(cookies={"wu_login_page": "https://evil.example/events/cards"})) == ""


def test_direct_card_page_and_build_owned_icons_are_served():
    from cwl_web import create_app
    from utils.card_season import CARDS_BY_ID

    icon_url = CARDS_BY_ID["phoenix"]["icon_url"]
    assert icon_url == "/assets/card-events/2027-01/phoenix.webp"

    async def run():
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "index.html").write_text("<title>Fixture app</title>")
            assets = root / "assets/card-events/2027-01"
            assets.mkdir(parents=True)
            (assets / "phoenix.webp").write_bytes(b"fixture icon")
            app = create_app(db_path=str(root / "fixture.sqlite"), static_dir=root,
                             dev_fixture=True, secure_cookies=False)
            async with TestClient(TestServer(app)) as client:
                response = await client.get("/events/cards?tab=everyone")
                assert response.status == 200 and "Fixture app" in await response.text()
                response = await client.get(icon_url)
                assert response.status == 200 and await response.read() == b"fixture icon"
    asyncio.run(run())
