from datetime import datetime
"""Staff roster rules, weights, placement, and revision invariants."""

import hashlib
import secrets
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from cwl_web import create_app
from cwl_web.providers import ProviderUnavailable
from cwl_web.store import Store


class Providers:
    def __init__(self):
        self.links = {"100": {"#P2Y": True, "#Q2Y": True, "#G2Y": True}}
        self.players = {
            "#P2Y": {"tag": "#P2Y", "name": "Main", "town_hall": 16, "current_clan_tag": "#R2Y", "current_clan_name": "Family"},
            "#Q2Y": {"tag": "#Q2Y", "name": "Lazy Yes", "town_hall": 15, "current_clan_tag": "#J2Y", "current_clan_name": "Outside"},
            "#G2Y": {"tag": "#G2Y", "name": "Lazy No", "town_hall": 14, "current_clan_tag": "#J2Y", "current_clan_name": "Outside"},
        }
        self.weight_data = {"#P2Y": {"weight": 176000, "source_name": "FWA Stats", "source_modified_at": "2026-05-15T11:37:17Z"},
                            "#Q2Y": {"weight": 168000, "source_name": "FWA Stats", "source_modified_at": "2026-10-14T11:41:03Z"},
                            "#G2Y": {"weight": 159000, "source_name": "FWA Stats", "source_modified_at": "2026-10-14T11:41:03Z"}}
        self.fail_weights = False

    async def linked_tags(self, user_id):
        return self.links.get(user_id, {}).copy()

    async def player(self, value):
        return self.players[value].copy()

    async def clan(self, value):
        return {"tag": value, "name": "Host " + value, "cwl_league": "Master League II"}

    async def family_clans(self):
        return {"source": "fixture", "status": "ok", "checked_at": "2026-10-14T00:00:00Z",
                "clans": [{"tag": "#R2Y", "name": "Family", "type": "Tactical"}]}

    async def clan_roster(self, value):
        return {"tag": value, "members": []}

    async def weights(self, tags):
        if self.fail_weights:
            raise ProviderUnavailable("FWA source unavailable")
        return {value: self.weight_data[value] for value in tags if value in self.weight_data}


class RosterTests(unittest.IsolatedAsyncioTestCase):
    def weight_revision(self, player_tag):
        row = self.app["store"].one("SELECT revision FROM clan_player_weights WHERE tag=?", (player_tag,))
        return row["revision"] if row else 0

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.providers = Providers()
        self.app = create_app(db_path=str(Path(self.tmp.name) / "cwl.sqlite"), providers=self.providers, secure_cookies=False)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.owner = self.auth("505227988229554179")
        self.member = self.auth("100")
        response = await self.call("POST", "/seasons", self.owner,
                                   json={"label": "October 2026", "signup_open": True})
        self.sid = (await response.json())["id"]

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    def auth(self, uid):
        raw, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        with self.app["store"].local.tx() as db:
            db.execute("INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) VALUES (?,?,?,?,?,?)",
                       (hashlib.sha256(raw.encode()).hexdigest(), uid, uid, 0, csrf, int(time.time()) + 900))
        return {"Cookie": "cwl_session=" + raw, "X-CSRF-Token": csrf}

    async def call(self, method, path, headers=None, **kwargs):
        return await self.client.request(method, "/api/cwl" + path, headers=headers, **kwargs)

    async def revision(self):
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        self.assertEqual(response.status, 200)
        return (await response.json())["revision"]

    async def signup(self, pool, value, preference=False):
        return await self.call("POST", f"/seasons/{self.sid}/signups", self.member,
                               json={"pool": pool, "accounts": [{"tag": value, "prefer_crystal_1_or_lower": preference}]})

    async def host(self, value, pool):
        response = await self.call("POST", "/clans", self.owner, json={"tag": value})
        self.assertEqual(response.status, 201)
        response = await self.call("POST", f"/seasons/{self.sid}/lineup", self.owner, json={"tag": value})
        self.assertEqual(response.status, 201)
        response = await self.call("PATCH", f"/seasons/{self.sid}/lineup/%23{value[1:]}/rules", self.owner,
                                   json={"revision": await self.revision(), "pool": pool, "capacity": 15,
                                         "min_weight": 150000, "max_weight": 180000})
        self.assertEqual(response.status, 200)
        # These existing weight/capacity cases model a successful role read
        # with no leaders. Dedicated leader tests clear this fixture cache.
        self.app.setdefault('roster_leader_cache', {})[value] = (time.monotonic(), set())
        self.app.setdefault('roster_leader_failures', {}).pop(value, None)


    async def test_saved_roster_does_not_wait_for_any_live_provider(self):
        import asyncio
        from unittest.mock import AsyncMock
        await self.signup("lazy", "#Q2Y")
        await self.host("#J2Y", "lazy")
        release = asyncio.Event()
        async def slow_player(tag):
            await release.wait()
            return self.providers.players[tag].copy()
        async def slow_clan(tag):
            await release.wait()
            return {"cwl_league": "Gold League I"}
        async def slow_family():
            await release.wait()
            return {"clans": [{"tag": "#R2Y"}]}
        self.app.get("clan_league_cache", {}).clear()
        self.app.get("roster_location_cache", {}).clear()
        self.providers.player = AsyncMock(side_effect=slow_player)
        self.providers.clan = AsyncMock(side_effect=slow_clan)
        self.providers.family_clans = AsyncMock(side_effect=slow_family)
        self.app.pop("roster_awaiting_snapshot", None)
        path = f"/seasons/{self.sid}/roster?background=1"
        started = time.monotonic()
        response = await asyncio.wait_for(self.call("GET", path, self.owner), 1)
        data = await response.json()
        self.assertEqual(response.status, 200)
        self.assertTrue(data["metadata_updating"])
        self.assertFalse(data["clan_eligibility_unavailable"])
        self.assertTrue(data["clan_eligibility_stale"])
        self.assertTrue(all(not row["eligibility_unavailable"] for row in data["clans"]))
        self.assertEqual(data["accounts"][0]["tag"], "#Q2Y")
        self.assertEqual(data["accounts"][0]["current_clan_status"], "unavailable")
        self.assertFalse(data["accounts"][0]["outside_family_and_hosts"])
        self.assertIsNone(data["accounts"][0]["current_fwa_clan_tag"])
        self.assertEqual(data["accounts"][0]["current_fwa_status"], "unavailable")
        await self.call("GET", path, self.owner)
        self.assertEqual(len(self.app["roster_location_jobs"]), 1)
        self.assertEqual(len(self.app["clan_league_jobs"]), 1)
        self.assertLess(time.monotonic() - started, 1)
        # The fast path must enforce the same staff authorization.
        denied = await self.call("GET", path, self.member)
        self.assertEqual(denied.status, 403)
        jobs = [*self.app["roster_location_jobs"].values(),
                *self.app["clan_league_jobs"].values(), self.app["roster_family_job"],
                self.app["roster_awaiting_job"]]
        release.set()
        await asyncio.gather(*jobs)
        data = await (await self.call("GET", path, self.owner)).json()
        self.assertFalse(data["metadata_updating"])
        self.assertEqual(data["clans"][0]["cwl_league"], "Gold League I")
        self.assertEqual(data["accounts"][0]["current_clan_status"], "current")
        self.providers.player.assert_awaited_once()
        self.providers.clan.assert_awaited_once()
        # One managed eligibility refresh plus the existing background
        # membership refresh; repeated roster GETs reuse both jobs/cache.
        self.assertEqual(self.providers.family_clans.await_count, 2)
        self.assertFalse(data["clan_eligibility_unavailable"])

    async def test_directory_outage_excludes_only_last_known_awaiting_host(self):
        from unittest.mock import AsyncMock
        await self.signup("lazy", "#Q2Y")
        await self.host("#J2Y", "lazy")
        await self.host("#L2Y", "lazy")
        self.app["roster_awaiting_snapshot"] = (0, frozenset({"#J2Y"}))
        self.providers.family_clans = AsyncMock(side_effect=ProviderUnavailable("fixture outage"))
        with self.app["store"].tx() as db:
            before = [tuple(row) for row in db.execute("SELECT * FROM roster_entries")]
        response = await self.call("GET", f"/seasons/{self.sid}/roster?background=1", self.owner)
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertEqual({row["tag"]: row["awaiting"] for row in data["clans"]},
                         {"#J2Y": True, "#L2Y": False})
        self.assertFalse(data["clan_eligibility_unavailable"])
        self.assertTrue(data["clan_eligibility_stale"])
        self.assertTrue(all(not row["eligibility_unavailable"] for row in data["clans"]))
        self.assertEqual([row["tag"] for row in data["accounts"]], ["#Q2Y"])
        with self.app["store"].tx() as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT * FROM roster_entries")], before)

    async def test_outside_clan_highlight_requires_known_location_and_directory(self):
        from unittest.mock import AsyncMock
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y")

        async def flags():
            response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
            self.assertEqual(response.status, 200)
            return {row["tag"]: row["outside_family_and_hosts"] for row in (await response.json())["accounts"]}

        self.assertEqual(await flags(), {"#P2Y": False, "#Q2Y": True})
        # An active hosting-directory clan counts even without a season lineup.
        await self.call("POST", "/clans", self.owner, json={"tag": "#J2Y"})
        self.assertFalse((await flags())["#Q2Y"])
        with self.app["store"].tx() as db:
            db.execute("UPDATE clans SET archived=1 WHERE tag='#J2Y'")
        self.assertTrue((await flags())["#Q2Y"])
        self.providers.family_clans = AsyncMock(side_effect=ProviderUnavailable("offline"))
        self.assertFalse((await flags())["#Q2Y"])
        with self.app["store"].tx() as db:
            before_outage_read = [tuple(row) for row in db.execute("SELECT * FROM roster_entries")]
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        self.assertEqual(response.status, 200)
        outage = await response.json()
        self.assertFalse(outage["clan_eligibility_unavailable"])
        self.assertTrue(all(not row["eligibility_unavailable"] for row in outage["clans"]))
        self.assertTrue(all(not row["awaiting"] for row in outage["clans"]))
        self.assertTrue(all(row["auto_placement_reason"] != "ready" for row in outage["accounts"]))
        with self.app["store"].tx() as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT * FROM roster_entries")], before_outage_read)
        self.providers.family_clans = AsyncMock(return_value={"clans": [{"tag": "#R2Y"}]})
        self.app["roster_location_cache"].clear()
        self.providers.players["#Q2Y"]["current_clan_tag"] = None
        self.providers.players["#Q2Y"]["current_clan_name"] = None
        self.assertFalse((await flags())["#Q2Y"])
        # Even a cached outside location must not be called current during an outage.
        self.app["roster_location_cache"]["#Q2Y"] = (0, {
            "current_clan_tag": "#OUTSIDE", "current_clan_name": "Outside",
            "current_clan_status": "current",
        })
        self.providers.player = AsyncMock(side_effect=ProviderUnavailable("offline"))
        self.assertFalse((await flags())["#Q2Y"])
        self.app["roster_location_cache"].clear()
        self.assertFalse((await flags())["#Q2Y"])

    async def test_staff_remove_signup_closed_assigned_and_revision_guard(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "assigned_clan_tag": "#C2Y", "manual_weight": 160000, "kept": True})
        self.assertEqual(response.status, 200)
        with self.app["store"].tx() as db:
            db.execute("UPDATE seasons SET signup_open=0 WHERE id=?", (self.sid,))
        revision = await self.revision()
        path = f"/seasons/{self.sid}/staff-signups/%23P2Y"
        response = await self.call("DELETE", path, self.member, json={"revision": revision})
        self.assertEqual(response.status, 403)
        response = await self.call("DELETE", path, self.owner, json={"revision": revision - 1})
        self.assertEqual(response.status, 409)
        response = await self.call("DELETE", path, self.owner, json={"revision": revision})
        self.assertEqual(response.status, 200)
        with self.app["store"].tx() as db:
            self.assertIsNone(db.execute("SELECT * FROM signups WHERE season_id=? AND tag='#P2Y'", (self.sid,)).fetchone())
            self.assertIsNone(db.execute("SELECT * FROM roster_entries WHERE season_id=? AND tag='#P2Y'", (self.sid,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT * FROM roster_audit WHERE season_id=? AND action='staff_remove_signup'", (self.sid,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT * FROM clan_player_weights WHERE tag='#P2Y'").fetchone())
        self.assertGreater(await self.revision(), revision)

    async def test_staff_remove_signup_rejects_archived_season(self):
        await self.signup("main", "#P2Y")
        revision = await self.revision()
        with self.app["store"].tx() as db:
            db.execute("UPDATE seasons SET status='archived' WHERE id=?", (self.sid,))
        response = await self.call("DELETE", f"/seasons/{self.sid}/staff-signups/%23P2Y", self.owner, json={"revision":revision})
        self.assertEqual(response.status, 423)

    async def test_auto_place_member_group_round_trip_revision_and_undo(self):
        await self.signup("main", "#P2Y")
        await self.signup("main", "#Q2Y")
        await self.host("#C2Y", "main")
        await self.host("#R2Y", "main")
        with self.app["store"].tx() as db:
            for player_tag in ("#P2Y", "#Q2Y"):
                db.execute("INSERT OR REPLACE INTO roster_entries(season_id,tag,manual_weight) VALUES (?,?,170000)", (self.sid, player_tag))
        revision = await self.revision()
        path = f"/seasons/{self.sid}/roster"
        body = {"revision": revision, "pool": "main"}
        preview = await (await self.call("POST", path + "/auto-preview", self.owner, json=body)).json()
        repeated = await (await self.call("POST", path + "/auto-preview", self.owner, json=body)).json()
        self.assertEqual(preview, repeated)
        self.assertEqual(preview["split"], [])
        self.assertEqual(len(preview["placements"]), 2)
        self.assertEqual(len({p["assigned_clan_tag"] for p in preview["placements"]}), 1)
        self.assertEqual(await self.revision(), revision)
        response = await self.call("POST", path + "/auto-apply", self.owner,
                                   json={**body, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 200)
        response = await self.call("POST", path + "/auto-apply", self.owner,
                                   json={**body, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 409)
        snapshot = await (await self.call("GET", path, self.owner)).json()
        response = await self.call("POST", path + "/undo", self.owner,
                                   json={"revision": snapshot["revision"], "undo_id": snapshot["undo"]["id"]})
        self.assertEqual(response.status, 200)
        restored = await (await self.call("GET", path, self.owner)).json()
        self.assertTrue(all(a["assigned_clan_tag"] is None and not a["kept"] for a in restored["accounts"]))

    async def test_main_no_weight_preview_apply_stale_revision_and_undo(self):
        await self.signup("main", "#P2Y")
        await self.signup("main", "#Q2Y")
        await self.host("#C2Y", "main")
        with self.app["store"].tx() as db:
            db.execute("UPDATE lineup_rules SET min_weight=NULL,max_weight=NULL WHERE season_id=?",
                       (self.sid,))
            for tag in ("#P2Y", "#Q2Y"):
                db.execute(
                    "INSERT OR REPLACE INTO roster_entries"
                    "(season_id,tag,source_status) VALUES (?,?,'unavailable')",
                    (self.sid, tag),
                )
        revision = await self.revision()
        path = f"/seasons/{self.sid}/roster"
        body = {"revision": revision, "pool": "main"}
        response = await self.call("POST", path + "/auto-preview", self.owner, json=body)
        self.assertEqual(response.status, 200)
        preview = await response.json()
        self.assertEqual(preview["unassigned"], [])
        self.assertEqual([row["tag"] for row in preview["placements"]], ["#P2Y", "#Q2Y"])
        self.assertEqual(await self.revision(), revision)
        apply = {**body, "placements": preview["placements"],
                 "league_revision": preview["league_revision"]}
        response = await self.call("POST", path + "/auto-apply", self.owner, json=apply)
        self.assertEqual(response.status, 200)
        snapshot = await (await self.call("GET", path, self.owner)).json()
        self.assertTrue(all(row["assigned_clan_tag"] == "#C2Y" for row in snapshot["accounts"]))
        self.assertTrue(all(row["effective_weight"] is None for row in snapshot["accounts"]))
        response = await self.call("POST", path + "/auto-apply", self.owner, json=apply)
        self.assertEqual(response.status, 409)
        response = await self.call(
            "POST", path + "/undo", self.owner,
            json={"revision": snapshot["revision"], "undo_id": snapshot["undo"]["id"]},
        )
        self.assertEqual(response.status, 200)
        restored = await (await self.call("GET", path, self.owner)).json()
        self.assertTrue(all(row["assigned_clan_tag"] is None and not row["kept"]
                            for row in restored["accounts"]))
        self.assertEqual(len(restored["accounts"]), 2)

    async def test_auto_place_selected_pool_leaves_other_pool_unchanged(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y")
        await self.host("#C2Y", "main")
        await self.host("#R2Y", "lazy")
        response = await self.call("POST", f"/seasons/{self.sid}/roster/refresh-weights", self.owner, json={"revision":await self.revision()})
        self.assertEqual(response.status,200)
        revision = await self.revision()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner, json={"revision":revision,"pool":"main"})
        preview=await response.json()
        self.assertEqual([p["tag"] for p in preview["placements"]],["#P2Y"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner, json={"revision":revision,"pool":"lazy","placements":preview["placements"],"league_revision":preview["league_revision"]})
        self.assertEqual(response.status,409)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner, json={"revision":revision,"pool":"main","placements":preview["placements"],"league_revision":preview["league_revision"]})
        self.assertEqual(response.status,200)
        with self.app["store"].tx() as db:
            row=db.execute("SELECT assigned_clan_tag FROM roster_entries WHERE season_id=? AND tag='#Q2Y'",(self.sid,)).fetchone()
            self.assertTrue(row is None or row['assigned_clan_tag'] is None)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner, json={"revision":await self.revision(),"pool":"invalid"})
        self.assertEqual(response.status,400)

    async def test_weight_blocker_explained_but_manual_placement_allowed(self):
        await self.signup('lazy', '#G2Y')
        await self.host('#C2Y', 'lazy')
        with self.app['store'].tx() as db:
            db.execute('UPDATE lineup_rules SET min_weight=160000,max_weight=174000 WHERE season_id=?', (self.sid,))
            db.execute("INSERT INTO roster_entries(season_id,tag,source_weight,source_status) VALUES (?, '#G2Y',159000,'current')", (self.sid,))
        response = await self.call('GET', f'/seasons/{self.sid}/roster', self.owner)
        data = await response.json()
        self.assertEqual(data['accounts'][0]['auto_placement_reason'], 'no_eligible_rule')
        self.assertIn('159k',data['accounts'][0]['auto_placement_note'])
        self.assertIn('160k',data['accounts'][0]['auto_placement_note'])
        response = await self.call('PATCH', f'/seasons/{self.sid}/roster/%23G2Y', self.owner,
            json={'revision':data['revision'],'assigned_clan_tag':'#C2Y','kept':True})
        self.assertEqual(response.status,200,await response.text())

    async def test_auto_preview_weight_range_has_inclusive_endpoints(self):
        await self.signup('lazy', '#G2Y')
        await self.host('#C2Y', 'lazy')
        path = f'/seasons/{self.sid}/lineup/%23C2Y/rules'
        response = await self.call('PATCH', path, self.owner,
                                   json={'revision': await self.revision(),
                                         'min_weight': 172000, 'max_weight': 179000})
        self.assertEqual(response.status, 200)
        response = await self.call('PATCH', path, self.owner,
                                   json={'revision': await self.revision(),
                                         'min_weight': 179000, 'max_weight': 179000})
        self.assertEqual(response.status, 400)  # It must still be a range.
        for weight, inside in ((171999, False), (172000, True),
                               (179000, True), (179001, False), (None, False)):
            with self.subTest(weight=weight):
                with self.app['store'].tx() as db:
                    db.execute("INSERT INTO roster_entries(season_id,tag,source_weight,source_status) "
                               "VALUES (?, '#G2Y', ?, 'current') "
                               "ON CONFLICT(season_id,tag) DO UPDATE SET "
                               "source_weight=excluded.source_weight,source_status='current'",
                               (self.sid, weight))
                roster = await (await self.call('GET',
                    f'/seasons/{self.sid}/roster', self.owner)).json()
                account = next(item for item in roster['accounts'] if item['tag'] == '#G2Y')
                self.assertEqual(account['auto_placement_reason'],
                                 'ready' if inside else
                                 'missing_weight' if weight is None else 'no_eligible_rule')
                preview = await (await self.call('POST',
                    f'/seasons/{self.sid}/roster/auto-preview', self.owner,
                    json={'revision': roster['revision'], 'pool': 'lazy'})).json()
                self.assertEqual(preview['placements'],
                                 [{'tag': '#G2Y', 'assigned_clan_tag': '#C2Y'}]
                                 if inside else [])
                if not inside:
                    self.assertEqual(preview['unassigned'], [{'tag': '#G2Y',
                        'reason': 'missing_weight' if weight is None else 'no_eligible_rule'}])
                self.assertIsNone(self.app['store'].one(
                    "SELECT assigned_clan_tag FROM roster_entries "
                    "WHERE season_id=? AND tag='#G2Y'", (self.sid,))['assigned_clan_tag'])

    async def test_staff_only_roster_and_manual_cross_pool_override(self):
        await self.signup("lazy", "#Q2Y", True)
        await self.host("#C2Y", "main")
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.member)
        self.assertEqual(response.status, 403)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23Q2Y", self.member,
                                   json={"weight_revision": self.weight_revision('#Q2Y'), "revision": await self.revision(), "manual_weight": 169000})
        self.assertEqual(response.status, 403)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23Q2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#Q2Y'), "revision": await self.revision(), "manual_weight": 169000,
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        account = (await response.json())["accounts"][0]
        self.assertEqual(account["pool"], "lazy")
        self.assertEqual(account["effective_weight"], 169000)
        self.assertEqual(account["assigned_clan_tag"], "#C2Y")
        self.assertTrue(account["kept"])
        response = await self.call("GET", f"/seasons/{self.sid}/signups", self.member)
        self.assertNotIn("assigned_clan_tag", (await response.json())["signups"][0])

    async def test_auto_preview_ignores_legacy_preferences_and_guards_stale_revision(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.signup("lazy", "#G2Y", False)
        await self.host("#C2Y", "main")
        await self.host("#R2Y", "lazy")
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                   json={"revision": await self.revision()})
        preview = await response.json()
        self.assertEqual(preview["placements"], [])
        self.assertEqual({item["reason"] for item in preview["unassigned"]}, {"missing_weight"})
        response = await self.call("POST", f"/seasons/{self.sid}/roster/refresh-weights", self.owner,
                                   json={"revision": await self.revision()})
        self.assertEqual(response.status, 200)
        revision = await self.revision()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                   json={"revision": revision})
        preview = await response.json()
        self.assertEqual({item["tag"] for item in preview["placements"]}, {"#P2Y", "#Q2Y", "#G2Y"})
        self.assertEqual(preview["unassigned"], [])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": revision, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["applied"], 3)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": revision, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 409)

    async def test_preview_invalidated_by_new_signup_and_full_clan(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": 176000})
        self.assertEqual(response.status, 200)
        revision = await self.revision()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                   json={"revision": revision})
        preview = await response.json()
        self.assertEqual(len(preview["placements"]), 1)
        await self.signup("lazy", "#Q2Y", True)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": revision, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 409)

    async def test_linked_weight_is_available_without_external_source(self):
        await self.signup("main", "#P2Y")
        response = await self.call("POST", f"/seasons/{self.sid}/roster/refresh-weights", self.owner,
                                   json={"revision": await self.revision()})
        self.assertEqual(response.status, 200)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": 177000})
        self.assertEqual(response.status, 200)
        previous = self.app["store"].one("SELECT source_checked_at FROM roster_entries WHERE tag='#P2Y'")["source_checked_at"]
        self.providers.fail_weights = True
        response = await self.call("POST", f"/seasons/{self.sid}/roster/refresh-weights", self.owner,
                                   json={"revision": await self.revision()})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        account = (await response.json())["accounts"][0]
        self.assertEqual(account["source_weight"], 177000)
        self.assertIsNone(account["manual_weight"])
        self.assertEqual(account["effective_weight"], 177000)
        self.assertEqual(account["source_status"], "current")
        self.assertEqual(account["source_modified_at"], account["clan_weight_saved_at"])
        self.assertEqual(account["source_name"], "Clan weights")
        self.assertNotEqual(account["source_checked_at"], previous)

    async def test_war_size_can_be_below_assigned_count_without_moving_players(self):
        await self.host("#C2Y", "main")
        with self.app["store"].tx() as db:
            for index in range(16):
                value = f"#TEST{index}"
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                           "VALUES (?,?,?,?,?,?,?)", (self.sid, value, "999", "main", 0, value, 16))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept) VALUES (?,?,?,1)",
                           (self.sid, value, "#C2Y"))
        def placements():
            return [tuple(sorted(row.items())) for row in self.app["store"].rows(
                "SELECT * FROM roster_entries WHERE season_id=? ORDER BY tag", (self.sid,))]
        before = placements()
        path = f"/seasons/{self.sid}/lineup/%23C2Y/rules"
        revision = await self.revision()
        response = await self.call("PATCH", path, self.owner, json={"revision": revision, "capacity": 15})
        self.assertEqual(response.status, 200, await response.text())
        rule = self.app["store"].one("SELECT * FROM lineup_rules WHERE season_id=? AND tag='#C2Y'", (self.sid,))
        self.assertEqual(rule["capacity"], 15)
        self.assertEqual(placements(), before)
        for invalid in ({"capacity": 16}, {"capacity": 0}, {"pool": "other"},
                        {"min_weight": 0}, {"min_weight": -1}, {"min_weight": 180000},
                        {"max_weight": 1_000_000_001}, {"lower_league": "yes"}):
            with self.subTest(invalid=invalid):
                response = await self.call("PATCH", path, self.owner,
                                           json={"revision": await self.revision(), **invalid})
                self.assertEqual(response.status, 400)
        response = await self.call("PATCH", path, self.owner, json={"revision": revision, "capacity": 30})
        self.assertEqual(response.status, 409)
        response = await self.call("PATCH", path, self.member,
                                   json={"revision": await self.revision(), "capacity": 30})
        self.assertEqual(response.status, 403)
        with self.app["store"].tx() as db:
            db.execute("UPDATE seasons SET status='archived' WHERE id=?", (self.sid,))
        response = await self.call("PATCH", path, self.owner, json={"revision": revision, "capacity": 30})
        self.assertEqual(response.status, 423)
        self.assertEqual(placements(), before)

    async def test_removed_lower_league_is_not_read_written_or_accepted(self):
        await self.host("#C2Y", "main")
        path = f"/seasons/{self.sid}/lineup/%23C2Y/rules"
        for stored in (0, 1):
            with self.subTest(stored=stored):
                with self.app["store"].tx() as db:
                    db.execute("UPDATE lineup_rules SET lower_league=? WHERE season_id=? AND tag='#C2Y'",
                               (stored, self.sid))
                response = await self.call("PATCH", path, self.owner,
                                           json={"revision": await self.revision(), "capacity": 30})
                self.assertEqual(response.status, 200, await response.text())
                self.assertEqual(self.app["store"].one(
                    "SELECT lower_league FROM lineup_rules WHERE season_id=? AND tag='#C2Y'", (self.sid,))["lower_league"], stored)
                roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
                self.assertTrue(all("lower_league" not in clan for clan in roster["clans"]))
                for removed in (True, False, None, 0, 1):
                    response = await self.call("PATCH", path, self.owner,
                                               json={"revision": roster["revision"], "lower_league": removed})
                    self.assertEqual(response.status, 400)
                    self.assertEqual((await response.json())["error"], "Invalid hosting rule update")

    async def test_details_may_overfill_manual_assignment(self):
        await self.signup("lazy", "#Q2Y", True)
        await self.host("#C2Y", "main")
        filler = ["#P2Y" + c for c in "0289PYLQGRJCUV"] + ["#P2Y00"]
        with self.app["store"].tx() as db:
            for value in filler:
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                           "VALUES (?,?,?,?,?,?,?)", (self.sid, value, "999", "main", 0, value, 16))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                           (self.sid, value, "#C2Y"))
        before_revision = await self.revision()
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23Q2Y", self.owner,
                                   json={"revision": before_revision, "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        row = self.app["store"].one("SELECT assigned_clan_tag FROM roster_entries WHERE season_id=? AND tag='#Q2Y'", (self.sid,))
        self.assertEqual(row["assigned_clan_tag"], "#C2Y")

        self.assertEqual((await response.json())["revision"], before_revision + 1)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_entries WHERE assigned_clan_tag='#C2Y'")["n"], 16)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_audit WHERE tag='#Q2Y' AND action='manual_roster_edit'")), 1)

    async def test_tampered_auto_plan_and_weight_restore(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("POST", f"/seasons/{self.sid}/roster/refresh-weights", self.owner,
                                   json={"revision": await self.revision()})
        self.assertEqual(response.status, 200)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": 177000})
        self.assertEqual(response.status, 200)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": None})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        account = (await response.json())["accounts"][0]
        self.assertIsNone(account["manual_weight"])
        self.assertIsNone(account["effective_weight"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": await self.revision(), "placements": [{"tag": "#P2Y", "assigned_clan_tag": "#C2Y"}]})
        self.assertEqual(response.status, 409)
        self.assertIsNone(self.app["store"].one("SELECT assigned_clan_tag FROM roster_entries WHERE tag='#P2Y'")["assigned_clan_tag"])

    async def test_assigned_withdrawal_and_lineup_removal_conflict(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        response = await self.call("DELETE", f"/seasons/{self.sid}/lineup/%23C2Y", self.owner)
        self.assertEqual(response.status, 409)
        response = await self.call("DELETE", f"/seasons/{self.sid}/signups/%23P2Y", self.member)
        self.assertEqual(response.status, 200)
        self.assertEqual(self.app["store"].rows("SELECT * FROM roster_entries"), [])
        self.assertTrue(self.app["store"].rows("SELECT * FROM roster_audit WHERE action='member_withdrawal'"))


    async def test_directory_host_available_without_lineup_and_bulk_assignment(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        response = await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        self.assertEqual(response.status, 201)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        roster = await response.json()
        self.assertEqual(roster["clans"][0]["tag"], "#C2Y")
        self.assertEqual(roster["clans"][0]["effective_capacity"], 50)
        self.assertIsNone(roster["clans"][0]["capacity"])
        self.assertFalse(roster["clans"][0]["archived"])
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": roster["revision"], "tags": ["#P2Y", "#Q2Y"],
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["updated"], 2)
        rows = self.app["store"].rows("SELECT tag,assigned_clan_tag,kept FROM roster_entries ORDER BY tag")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["assigned_clan_tag"] == "#C2Y" and row["kept"] for row in rows))
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM lineup WHERE season_id=?", (self.sid,))), 1)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": await self.revision(), "tags": ["#P2Y", "#Q2Y"],
                                         "assigned_clan_tag": None})
        self.assertEqual(response.status, 200)
        rows = self.app["store"].rows("SELECT assigned_clan_tag,kept FROM roster_entries")
        self.assertTrue(all(row["assigned_clan_tag"] is None and row["kept"] == 0 for row in rows))

    async def test_bulk_validation_staff_revision_and_capacity_rollback(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        payload = {"revision": await self.revision(), "tags": ["#P2Y", "#Q2Y"],
                   "assigned_clan_tag": "#C2Y"}
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.member,
                                   json=payload)
        self.assertEqual(response.status, 403)
        for bad in (["#P2Y", "#P2Y"], ["#P2Y", "#G2Y"]):
            response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                       json={**payload, "tags": bad})
            self.assertIn(response.status, (400, 404))
        self.assertEqual(self.app["store"].rows("SELECT * FROM roster_entries"), [])
        with self.app["store"].tx() as db:
            for index in range(49):
                player_tag = f"#FILL{index}"
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                           "VALUES (?,?,?,?,?,?,?)", (self.sid, player_tag, "999", "main", 0, player_tag, 16))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                           (self.sid, player_tag, "#C2Y"))
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json=payload)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["revision"], payload["revision"] + 1)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_entries WHERE assigned_clan_tag='#C2Y'")["n"], 51)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_audit WHERE action='bulk_roster_assign'")), 2)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json=payload)
        self.assertEqual(response.status, 409)

    async def test_bulk_may_overfill_configured_capacity(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.host("#C2Y", "main")
        with self.app["store"].tx() as db:
            for index in range(14):
                player_tag = f"#FILL{index}"
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                           "VALUES (?,?,?,?,?,?,?)", (self.sid, player_tag, "999", "main", 0, player_tag, 16))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                           (self.sid, player_tag, "#C2Y"))
        before_revision = await self.revision()
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": before_revision, "tags": ["#P2Y", "#Q2Y"],
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_entries WHERE tag IN ('#P2Y','#Q2Y')")), 2)

        self.assertEqual((await response.json())["revision"], before_revision + 1)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_entries WHERE assigned_clan_tag='#C2Y'")["n"], 16)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_audit WHERE action='bulk_roster_assign'")), 2)

    async def test_archive_removes_destination_but_retains_existing_assignment(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": await self.revision(), "tags": ["#P2Y"],
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        old_revision = await self.revision()
        response = await self.call("PATCH", "/clans/%23C2Y", self.owner, json={"archived": True})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        roster = await response.json()
        self.assertGreater(roster["revision"], old_revision)
        self.assertTrue(roster["clans"][0]["archived"])
        self.assertEqual(next(a for a in roster["accounts"] if a["tag"] == "#P2Y")["assigned_clan_tag"], "#C2Y")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": roster["revision"], "manual_weight": 170000})
        self.assertEqual(response.status, 200)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": await self.revision(), "tags": ["#Q2Y"],
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 409)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23Q2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 409)

    async def test_directory_change_invalidates_auto_preview_without_lineup(self):
        await self.signup("main", "#P2Y")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": 176000})
        self.assertEqual(response.status, 200)
        old_revision = await self.revision()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                   json={"revision": old_revision})
        self.assertEqual(response.status, 200)
        preview = await response.json()
        response = await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        self.assertEqual(response.status, 201)
        self.assertGreater(await self.revision(), old_revision)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": old_revision, "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 409)

    async def test_draft_publication_history_includes_withdrawn_and_next_version(self):
        path = f"/seasons/{self.sid}/publication"

        async def read():
            before = self.app["store"].rows("SELECT * FROM roster_publications")
            revision = await self.revision()
            response = await self.call("GET", path, self.owner)
            self.assertEqual(response.status, 200)
            self.assertEqual(before, self.app["store"].rows("SELECT * FROM roster_publications"))
            self.assertEqual(revision, await self.revision())
            return await response.json()

        draft = await read()
        self.assertIsNone(draft["published"])
        self.assertIsNone(draft["last_publication"])
        self.assertEqual(draft["next_version"], 1)
        await self.signup("main", "#P2Y")
        for version in (1, 2):
            draft = await read()
            response = await self.call("POST", path, self.owner, json={
                "revision": draft["draft_revision"], "acknowledge_unassigned": True,
                "joining_instructions": f"Instructions {version}",
            })
            self.assertEqual(response.status, 201)
            published = (await response.json())["published"]
            self.assertEqual(published["version"], draft["next_version"])
            draft = await read()
            self.assertEqual(draft["published"], published)
            self.assertEqual(draft["last_publication"], {
                "version": version, "published_at": published["published_at"],
                "withdrawn_at": None, "joining_instructions": f"Instructions {version}",
            })
            self.assertEqual(draft["next_version"], version + 1)
            if version == 1:
                response = await self.call("POST", path + "/withdraw", self.owner, json={
                    "revision": draft["draft_revision"], "version": version,
                })
                self.assertEqual(response.status, 200)
                draft = await read()
                self.assertIsNone(draft["published"])
                self.assertEqual(draft["last_publication"]["version"], 1)
                self.assertIsNotNone(draft["last_publication"]["withdrawn_at"])
                self.assertEqual(draft["last_publication"]["joining_instructions"], "Instructions 1")
                self.assertEqual(draft["next_version"], 2)
        # History and numbering are season-scoped, including a different empty season.
        response = await self.call("POST", "/seasons", self.owner,
                                   json={"label": "November 2026", "signup_open": False})
        other = (await response.json())["id"]
        response = await self.call("GET", f"/seasons/{other}/publication", self.owner)
        other_draft = await response.json()
        self.assertIsNone(other_draft["last_publication"])
        self.assertEqual(other_draft["next_version"], 1)
        self.assertEqual((await self.call("GET", path, self.member)).status, 403)

    async def test_publication_privacy_partial_ack_and_immutable_snapshot(self):
        other = self.auth("200")
        self.providers.links["200"] = {"#G2Y": True}
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        self.assertEqual(await response.json(), {"published": None, "accounts": [], "visibility": "current", "draft_changed": False})
        await self.signup("main", "#P2Y")
        response = await self.call("POST", f"/seasons/{self.sid}/signups", other,
                                   json={"pool": "lazy", "accounts": [{"tag": "#G2Y",
                                   "prefer_crystal_1_or_lower": False}]})
        self.assertEqual(response.status, 200)
        await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "assigned_clan_tag": "#C2Y",
                                         "manual_weight": 176000})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        immediate = await response.json()
        self.assertIsNone(immediate["published"])
        self.assertEqual(len(immediate["accounts"]), 1)
        self.assertEqual(immediate["accounts"][0]["tag"], "#P2Y")
        self.assertIsNone(immediate["accounts"][0]["assigned_clan_tag"])
        self.assertNotIn("weight", str(immediate).lower())
        response = await self.call("GET", f"/seasons/{self.sid}/publication", self.member)
        self.assertEqual(response.status, 403)
        response = await self.call("GET", f"/seasons/{self.sid}/publication", self.owner)
        preview = await response.json()
        self.assertEqual((preview["preview"]["assigned_count"], preview["preview"]["unassigned_count"]), (1, 1))
        self.assertFalse(preview["draft_changed"])
        payload = {"revision": preview["draft_revision"], "acknowledge_unassigned": False,
                   "joining_instructions": "Join the posted clan before war lock."}
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner, json=payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(self.app["store"].rows("SELECT * FROM roster_publications"), [])
        payload["acknowledge_unassigned"] = True
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner, json=payload)
        self.assertEqual(response.status, 201)
        published = (await response.json())["published"]
        self.assertEqual((published["version"], published["revision"]), (1, payload["revision"]))
        response = await self.call("GET", f"/seasons/{self.sid}/publication", self.owner)
        self.assertFalse((await response.json())["draft_changed"])
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        mine = await response.json()
        self.assertEqual(mine["published"], {
            "version": published["version"],
            "published_at": published["published_at"],
            "joining_instructions": published["joining_instructions"],
        })
        self.assertNotIn("published_by", str(mine))
        location_fields = {"current_clan_tag", "current_clan_name", "current_clan_checked_at", "current_clan_status"}
        observed = mine["accounts"][0]
        self.assertEqual(observed["current_clan_tag"], "#R2Y")
        self.assertEqual(observed["current_clan_name"], "Family")
        self.assertEqual(observed["current_clan_status"], "current")
        self.assertIsNotNone(datetime.fromisoformat(observed["current_clan_checked_at"]).tzinfo)
        core = [{key: value for key, value in row.items() if key not in location_fields}
                for row in mine["accounts"]]
        self.assertEqual(core, [{"tag": "#P2Y", "player_name": "Main", "town_hall": 16,
                                            "pool": "main", "assigned_clan_tag": "#C2Y",
                                            "assigned_clan_name": "Host #C2Y", "arrival_status": "missing"}])
        self.assertNotIn("weight", str(mine).lower())
        self.assertNotIn("user_id", str(mine))
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", other)
        theirs = await response.json()
        self.assertEqual(len(theirs["accounts"]), 1)
        self.assertEqual(theirs["accounts"][0]["tag"], "#G2Y")
        self.assertIsNone(theirs["accounts"][0]["assigned_clan_tag"])
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": None})
        self.assertEqual(response.status, 200)
        response = await self.call("DELETE", f"/seasons/{self.sid}/signups/%23P2Y", self.member)
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        self.assertEqual((await response.json())["accounts"], [])
        await self.signup("lazy", "#Q2Y")
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        late = await response.json()
        self.assertEqual(late["accounts"][0]["tag"], "#Q2Y")
        self.assertIsNone(late["accounts"][0]["assigned_clan_tag"])
        response = await self.call("GET", f"/seasons/{self.sid}/publication", self.owner)
        self.assertTrue((await response.json())["draft_changed"])
        snapshot = self.app["store"].one("SELECT * FROM publication_accounts WHERE tag='#P2Y'")
        self.assertEqual((snapshot["assigned_clan_tag"], snapshot["effective_weight"]), ("#C2Y", 176000))

    async def test_withdraw_publication_hides_all_versions_and_preserves_work(self):
        await self.signup("main", "#P2Y")
        await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                        json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        for instruction in ("First", "Second"):
            response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                      json={"revision": await self.revision(), "acknowledge_unassigned": True,
                                            "joining_instructions": instruction})
            self.assertEqual(response.status, 201)
        body = {"revision": await self.revision(), "version": 2}
        path = f"/seasons/{self.sid}/publication/withdraw"
        self.assertEqual((await self.call("POST", path, self.member, json=body)).status, 403)
        no_csrf = {"Cookie": self.owner["Cookie"]}
        self.assertEqual((await self.call("POST", path, no_csrf, json=body)).status, 403)
        for malformed in ({}, {**body, "version": True}, {**body, "revision": "1"}):
            self.assertEqual((await self.call("POST", path, self.owner, json=malformed)).status, 400)
        self.assertEqual((await self.call("POST", path, self.owner, json={**body, "version": 1})).status, 409)
        self.assertEqual((await self.call("POST", path, self.owner, json={**body, "revision": 0})).status, 409)
        before = self.app["store"].rows("SELECT * FROM roster_entries")
        response = await self.call("POST", path, self.owner, json=body)
        self.assertEqual(response.status, 200)
        self.assertEqual((await self.call("POST", path, self.owner, json=body)).status, 409)
        self.assertEqual(before, self.app["store"].rows("SELECT * FROM roster_entries"))
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM publication_accounts")), 2)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_publications WHERE withdrawn_at IS NOT NULL")), 2)
        # Reopening the store must not revive a withdrawn publication.
        self.app["store"] = Store(self.app["store"].path)
        response = await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)
        mine = await response.json()
        self.assertIsNone(mine["published"])
        self.assertEqual(len(mine["accounts"]), 1)
        self.assertIsNone(mine["accounts"][0]["assigned_clan_tag"])
        self.assertIsNone(mine["accounts"][0]["assigned_clan_name"])
        preview = await (await self.call("GET", f"/seasons/{self.sid}/publication", self.owner)).json()
        self.assertIsNone(preview["published"])
        self.assertEqual(preview["preview"]["assigned_count"], 1)
        # A new explicit publication is visible and continues the version history.
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                  json={"revision": await self.revision(), "acknowledge_unassigned": True,
                                        "joining_instructions": "Ready"})
        self.assertEqual(response.status, 201)
        self.assertEqual((await response.json())["published"]["version"], 3)
        mine = await (await self.call("GET", f"/seasons/{self.sid}/my-assignments", self.member)).json()
        self.assertEqual(mine["accounts"][0]["assigned_clan_tag"], "#C2Y")

    async def test_publication_idempotency_stale_revision_and_versions(self):
        await self.signup("main", "#P2Y")
        revision = await self.revision()
        payload = {"revision": revision, "acknowledge_unassigned": True,
                   "joining_instructions": "First instructions"}
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner, json=payload)
        self.assertEqual(response.status, 201)
        first = (await response.json())["published"]
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner, json=payload)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["published"], first)
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={**payload, "joining_instructions": "Competing instructions"})
        self.assertEqual(response.status, 409)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_publications")["n"], 1)
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={"revision": await self.revision(), "acknowledge_unassigned": True,
                                         "joining_instructions": "Second instructions"})
        self.assertEqual(response.status, 201)
        second = (await response.json())["published"]
        self.assertEqual(second["version"], 2)
        self.assertEqual(self.app["store"].one("SELECT joining_instructions FROM roster_publications WHERE version=1")["joining_instructions"],
                         "First instructions")
        reopened = Store(self.app["store"].path)
        self.assertEqual(reopened.one("SELECT COUNT(*) AS n FROM roster_publications")["n"], 2)
        self.assertEqual(reopened.one("SELECT COUNT(*) AS n FROM publication_accounts")["n"], 2)

    async def test_empty_archived_and_bad_publication_requests(self):
        revision = await self.revision()
        payload = {"revision": revision, "acknowledge_unassigned": True,
                   "joining_instructions": ""}
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner, json=payload)
        self.assertEqual(response.status, 409)
        await self.signup("main", "#P2Y")
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={**payload, "revision": await self.revision(),
                                         "joining_instructions": "x" * 2001})
        self.assertEqual(response.status, 400)
        response = await self.call("POST", f"/seasons/{self.sid}/publication",
                                   {"Cookie": self.owner["Cookie"]},
                                   json={**payload, "revision": await self.revision()})
        self.assertEqual(response.status, 403)
        response = await self.call("PATCH", f"/seasons/{self.sid}", self.owner,
                                   json={"status": "archived"})
        self.assertEqual(response.status, 200)
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={**payload, "revision": await self.revision()})
        self.assertEqual(response.status, 423)

    async def test_legacy_lineup_rule_remains_visible(self):
        await self.call("POST", "/clans", self.owner, json={"tag": "#C2Y"})
        response = await self.call("POST", f"/seasons/{self.sid}/lineup", self.owner, json={"tag": "#C2Y"})
        self.assertEqual(response.status, 201)
        response = await self.call("PATCH", f"/seasons/{self.sid}/lineup/%23C2Y/rules", self.owner,
                                   json={"revision": await self.revision(), "pool": "main", "capacity": 15})
        self.assertEqual(response.status, 200)
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        host = (await response.json())["clans"][0]
        self.assertEqual(host["pool"], "main")
        self.assertEqual(host["capacity"], 15)
        self.assertEqual(host["effective_capacity"], 15)


    async def test_full_clan_swap_and_one_step_undo_preserve_weights(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.host("#C2Y", "main")
        await self.host("#R2Y", "lazy")
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept,manual_weight) "
                       "VALUES (?,?,?,?,?)", (self.sid, "#P2Y", "#C2Y", 0, 176000))
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept,manual_weight) "
                       "VALUES (?,?,?,?,?)", (self.sid, "#Q2Y", "#R2Y", 1, 168000))
            for host, prefix in (("#C2Y", "A"), ("#R2Y", "B")):
                for index in range(15):
                    value = f"#FILL{prefix}{index}"
                    db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                               "VALUES (?,?,?,?,?,?,?)", (self.sid, value, "999", "main", 0, value, 16))
                    db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept) VALUES (?,?,?,1)",
                               (self.sid, value, host))
        before_revision = await self.revision()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.owner,
                                   json={"revision": before_revision, "left_tag": "#P2Y",
                                         "right_tag": "#Q2Y"})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["revision"], before_revision + 1)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_entries WHERE assigned_clan_tag='#C2Y'")["n"], 16)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_audit WHERE action='roster_swap'")), 2)
        rows = {row["tag"]: row for row in self.app["store"].rows(
            "SELECT tag,assigned_clan_tag,kept,manual_weight FROM roster_entries WHERE tag IN ('#P2Y','#Q2Y')")}
        self.assertEqual((rows["#P2Y"]["assigned_clan_tag"], rows["#Q2Y"]["assigned_clan_tag"]),
                         ("#R2Y", "#C2Y"))
        self.assertTrue(rows["#P2Y"]["kept"])
        self.assertEqual((rows["#P2Y"]["manual_weight"], rows["#Q2Y"]["manual_weight"]),
                         (176000, 168000))
        response = await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)
        undo = (await response.json())["undo"]
        self.assertEqual(undo["revision"], before_revision + 1)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": undo["revision"], "undo_id": undo["id"]})
        self.assertEqual(response.status, 200)
        rows = {row["tag"]: row for row in self.app["store"].rows(
            "SELECT tag,assigned_clan_tag,kept,manual_weight FROM roster_entries WHERE tag IN ('#P2Y','#Q2Y')")}
        self.assertEqual((rows["#P2Y"]["assigned_clan_tag"], rows["#Q2Y"]["assigned_clan_tag"]),
                         ("#C2Y", "#R2Y"))
        self.assertEqual((rows["#P2Y"]["kept"], rows["#Q2Y"]["kept"]), (0, 1))
        self.assertEqual((rows["#P2Y"]["manual_weight"], rows["#Q2Y"]["manual_weight"]),
                         (176000, 168000))
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": await self.revision(), "undo_id": undo["id"]})
        self.assertEqual(response.status, 409)

    async def test_swap_rejects_invalid_accounts_hosts_and_member(self):
        await self.signup("main", "#P2Y")
        await self.signup("lazy", "#Q2Y", True)
        await self.host("#C2Y", "main")
        await self.host("#R2Y", "lazy")
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                       (self.sid, "#P2Y", "#C2Y"))
        payload = {"revision": await self.revision(), "left_tag": "#P2Y", "right_tag": "#Q2Y"}
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.member, json=payload)
        self.assertEqual(response.status, 403)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.owner,
                                   json={**payload, "right_tag": "#P2Y"})
        self.assertEqual(response.status, 400)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.owner, json=payload)
        self.assertEqual(response.status, 409)
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                       (self.sid, "#Q2Y", "#C2Y"))
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.owner, json=payload)
        self.assertEqual(response.status, 409)
        with self.app["store"].tx() as db:
            db.execute("UPDATE roster_entries SET assigned_clan_tag='#R2Y' WHERE tag='#Q2Y'")
        response = await self.call("PATCH", "/clans/%23R2Y", self.owner, json={"archived": True})
        self.assertEqual(response.status, 200)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/swap", self.owner,
                                   json={**payload, "revision": await self.revision()})
        self.assertEqual(response.status, 409)

    async def test_single_bulk_and_auto_undo_restore_placement_only(self):
        await self.signup("main", "#P2Y")
        await self.signup("main", "#Q2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "assigned_clan_tag": "#C2Y",
                                         "manual_weight": 176000})
        self.assertEqual(response.status, 200)
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        self.assertIsNotNone(roster["undo"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": roster["revision"], "undo_id": roster["undo"]["id"]})
        self.assertEqual(response.status, 200)
        row = self.app["store"].one("SELECT assigned_clan_tag,kept,manual_weight FROM roster_entries WHERE tag='#P2Y'")
        self.assertEqual((row["assigned_clan_tag"], row["kept"], row["manual_weight"]),
                         (None, 0, None))
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/assignments", self.owner,
                                   json={"revision": await self.revision(), "tags": ["#P2Y", "#Q2Y"],
                                         "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": roster["revision"], "undo_id": roster["undo"]["id"]})
        self.assertEqual(response.status, 200)
        rows = self.app["store"].rows("SELECT assigned_clan_tag,manual_weight FROM roster_entries WHERE tag IN ('#P2Y','#Q2Y')")
        self.assertTrue(all(row["assigned_clan_tag"] is None for row in rows))
        self.assertEqual(self.app["store"].one("SELECT weight FROM clan_player_weights WHERE tag='#P2Y'")["weight"], 176000)
        response = await self.call("PATCH", f"/seasons/{self.sid}/lineup/%23C2Y/rules", self.owner,
                                   json={"revision": await self.revision(), "pool": "main", "capacity": 15,
                                         "min_weight": 150000, "max_weight": 180000})
        self.assertEqual(response.status, 200)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                   json={"revision": await self.revision()})
        preview = await response.json()
        self.assertEqual(preview["placements"], [{"tag": "#P2Y", "assigned_clan_tag": "#C2Y"}])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": preview["revision"], "placements": preview["placements"], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 200)
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        self.assertIsNotNone(roster["undo"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": roster["revision"], "undo_id": roster["undo"]["id"]})
        self.assertEqual(response.status, 200)
        self.assertIsNone(self.app["store"].one("SELECT assigned_clan_tag FROM roster_entries WHERE tag='#P2Y'")["assigned_clan_tag"])

    async def test_undo_may_restore_into_full_clan(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": None})
        self.assertEqual(response.status, 200)
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        undo = roster["undo"]
        with self.app["store"].tx() as db:
            for index in range(15):
                value = f"#FILL{index}"
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
                           "VALUES (?,?,?,?,?,?,?)", (self.sid, value, "999", "main", 0, value, 16))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,?,?)",
                           (self.sid, value, "#C2Y"))
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": roster["revision"], "undo_id": undo["id"]})
        self.assertEqual(response.status, 200)
        self.assertEqual(self.app["store"].one("SELECT assigned_clan_tag FROM roster_entries WHERE tag='#P2Y'")["assigned_clan_tag"], "#C2Y")
        self.assertIsNotNone(self.app["store"].one("SELECT consumed_at FROM roster_undo WHERE id=?", (undo["id"],))["consumed_at"])

        self.assertEqual((await response.json())["revision"], roster["revision"] + 1)
        self.assertEqual(self.app["store"].one("SELECT COUNT(*) AS n FROM roster_entries WHERE assigned_clan_tag='#C2Y'")["n"], 16)
        self.assertEqual(len(self.app["store"].rows("SELECT * FROM roster_audit WHERE action='roster_undo_account'")), 1)

    async def test_noop_auto_apply_keeps_undo_and_publication_invalidates_it(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        undo = roster["undo"]
        preview = await (await self.call("POST", f"/seasons/{self.sid}/roster/auto-preview", self.owner,
                                        json={"revision": roster["revision"]})).json()
        response = await self.call("POST", f"/seasons/{self.sid}/roster/auto-apply", self.owner,
                                   json={"revision": roster["revision"], "placements": [], "league_revision": preview["league_revision"]})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["revision"], roster["revision"])
        self.assertEqual((await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json())["undo"], undo)
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={"revision": roster["revision"], "acknowledge_unassigned": False,
                                         "joining_instructions": ""})
        self.assertEqual(response.status, 201)
        self.assertIsNone((await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json())["undo"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": await self.revision(), "undo_id": undo["id"]})
        self.assertEqual(response.status, 409)

    async def test_undo_actor_revision_and_capacity_guard(self):
        await self.signup("main", "#P2Y")
        await self.host("#C2Y", "main")
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"revision": await self.revision(), "assigned_clan_tag": "#C2Y"})
        self.assertEqual(response.status, 200)
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO grants(user_id,granted_by) VALUES (?,?)", ("200", "505227988229554179"))
        other_editor = self.auth("200")
        roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json()
        other_roster = await (await self.call("GET", f"/seasons/{self.sid}/roster", other_editor)).json()
        self.assertIsNone(other_roster["undo"])
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", other_editor,
                                   json={"revision": roster["revision"], "undo_id": roster["undo"]["id"]})
        self.assertEqual(response.status, 404)
        response = await self.call("PATCH", f"/seasons/{self.sid}/roster/%23P2Y", self.owner,
                                   json={"weight_revision": self.weight_revision('#P2Y'), "revision": await self.revision(), "manual_weight": 176000})
        self.assertEqual(response.status, 200)
        response = await self.call("POST", f"/seasons/{self.sid}/roster/undo", self.owner,
                                   json={"revision": await self.revision(), "undo_id": roster["undo"]["id"]})
        self.assertEqual(response.status, 409)
        self.assertIsNone((await (await self.call("GET", f"/seasons/{self.sid}/roster", self.owner)).json())["undo"])



    async def test_directory_pool_default_and_season_override(self):
        response = await self.call('POST', '/clans', self.owner, json={'tag':'#C2Y','pool':'main'})
        self.assertEqual(response.status, 201)
        response = await self.call('GET', f'/seasons/{self.sid}/roster', self.owner)
        self.assertEqual((await response.json())['clans'][0]['pool'], 'main')
        await self.host('#C2Y', 'lazy')
        response = await self.call('PATCH', '/clans/%23C2Y', self.owner, json={'pool':'main'})
        self.assertEqual(response.status, 200)
        response = await self.call('GET', f'/seasons/{self.sid}/roster', self.owner)
        self.assertEqual((await response.json())['clans'][0]['pool'], 'lazy')
        response = await self.call('GET', '/clans', self.owner)
        self.assertEqual((await response.json())['clans'][0]['pool'], 'main')

    async def test_directory_pool_validation_and_permissions(self):
        response = await self.call('POST', '/clans', self.owner, json={'tag':'#C2Y','pool':'other'})
        self.assertEqual(response.status, 400)
        response = await self.call('POST', '/clans', self.member, json={'tag':'#C2Y','pool':'main'})
        self.assertEqual(response.status, 403)
        await self.host('#C2Y', 'main')
        response = await self.call('PATCH', '/clans/%23C2Y', self.owner, json={'pool':'other'})
        self.assertEqual(response.status, 400)
        response = await self.call('PATCH', '/clans/%23C2Y', self.member, json={'pool':'lazy'})
        self.assertEqual(response.status, 403)


if __name__ == "__main__":
    unittest.main()

class BalanceRequestTests(RosterTests):
    async def setup_balance(self):
        await self.signup('lazy', '#Q2Y')
        await self.host('#J2Y', 'lazy')
        await self.host('#R2Y', 'lazy')
        with self.app['store'].tx() as db:
            db.execute('INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept,manual_weight) VALUES (?,?,?,?,?)',
                       (self.sid, '#Q2Y', '#J2Y', 1, 174000))
        return {'revision': await self.revision(), 'mode': 'balance', 'tags': ['#Q2Y'],
                'clan_tags': ['#R2Y'], 'include_locked': False}

    async def test_balance_lock_apply_replay_and_undo(self):
        body = await self.setup_balance()
        path = f'/seasons/{self.sid}/roster'
        response = await self.call('POST', path + '/auto-preview', self.owner, json=body)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())['unassigned'], [{'tag': '#Q2Y', 'reason': 'locked'}])
        body['include_locked'] = True
        response = await self.call('POST', path + '/auto-preview', self.owner, json=body)
        preview = await response.json()
        body['placements'] = preview['placements']
        self.assertEqual(body['placements'], [{'tag': '#Q2Y', 'assigned_clan_tag': '#R2Y'}])
        response = await self.call('POST', path + '/auto-apply', self.owner, json=body)
        self.assertEqual(response.status, 200)
        response = await self.call('POST', path + '/auto-apply', self.owner, json=body)
        self.assertEqual(response.status, 409)
        with self.app['store'].tx() as db:
            row = db.execute('SELECT * FROM roster_entries WHERE season_id=? AND tag=?', (self.sid, '#Q2Y')).fetchone()
            self.assertEqual(row['assigned_clan_tag'], '#R2Y')
            self.assertTrue(row['kept'])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM signups WHERE season_id=?', (self.sid,)).fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM roster_undo WHERE season_id=?', (self.sid,)).fetchone()[0], 1)

    async def test_balance_rejects_tampering_and_member(self):
        body = await self.setup_balance()
        path = f'/seasons/{self.sid}/roster'
        response = await self.call('POST', path + '/auto-preview', self.member, json=body)
        self.assertEqual(response.status, 403)
        for patch, status in [({'tags': ['#Q2Y', '#Q2Y']}, 400), ({'clan_tags': ['#P2Y']}, 409),
                              ({'include_locked': 'yes'}, 400), ({'tags': []}, 400)]:
            response = await self.call('POST', path + '/auto-preview', self.owner, json={**body, **patch})
            self.assertEqual(response.status, status)
        response = await self.call('POST', path + '/auto-apply', self.owner,
                                   json={**body, 'placements': [{'tag': '#Q2Y', 'assigned_clan_tag': '#R2Y'}]})
        self.assertEqual(response.status, 409)
        response = await self.call('PATCH', path + '/assignments', self.owner,
                                   json={'revision': body['revision'], 'tags': ['#Q2Y'], 'assigned_clan_tag': None, 'include_locked': False})
        self.assertEqual(response.status, 409)

    async def test_all_stored_types_change_outside_counts_without_rewriting_pools_or_locks(self):
        from unittest.mock import AsyncMock
        await self.signup('main', '#P2Y')
        await self.signup('lazy', '#Q2Y')
        self.providers.players['#P2Y']['current_clan_tag'] = '#C2Y'
        self.providers.players['#Q2Y']['current_clan_tag'] = '#J2Y'
        self.providers.family_clans = AsyncMock(return_value={'clans': [{'tag': '#R2Y', 'type': 'Tactical'}]})
        self.app.get('roster_location_cache', {}).clear()
        async def counts():
            result = await self.call('GET', f'/seasons/{self.sid}/roster', self.owner)
            self.assertEqual(result.status, 200)
            rows = (await result.json())['accounts']
            return {pool: sum(bool(row['outside_family_and_hosts']) for row in rows if row['pool'] == pool)
                    for pool in ('main', 'lazy')}
        self.assertEqual(await counts(), {'main': 1, 'lazy': 1})
        def state():
            return [dict(row) for row in self.app['store'].rows(
                'SELECT s.tag,s.pool,r.assigned_clan_tag,r.kept FROM signups s '
                'JOIN roster_entries r ON r.tag=s.tag AND r.season_id=s.season_id ORDER BY s.tag')]
        before = state()
        self.providers.family_clans = AsyncMock(return_value={'clans': [
            {'tag': '#R2Y', 'type': 'Tactical'}, {'tag': '#C2Y', 'type': 'CWL'},
            {'tag': '#J2Y', 'type': 'Unknown'},
        ]})
        self.assertEqual(await counts(), {'main': 0, 'lazy': 0})
        self.assertEqual(state(), before)


def test_lookup_awaiting_flag_is_optional_and_true_only(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from cwl_web import app as api
    from utils.clan_directory import AWAITING
    async def run():
        provider = SimpleNamespace(clan=AsyncMock(return_value={'tag': '#P2Y', 'name': 'Fixture'}),
            family_clans=AsyncMock(return_value={'clans': [{'tag': '#P2Y', 'type': 'CWL'}]}))
        request = SimpleNamespace(query={'tag': '#P2Y'}, app={'providers': provider})
        monkeypatch.setattr(api, '_require', lambda *_: {})
        assert json.loads((await api.lookup_clan(request)).text) == {'tag': '#P2Y', 'name': 'Fixture'}
        provider.family_clans.return_value['clans'][0]['type'] = AWAITING
        assert json.loads((await api.lookup_clan(request)).text) == {'tag': '#P2Y', 'name': 'Fixture', 'awaiting': True}
    asyncio.run(run())
