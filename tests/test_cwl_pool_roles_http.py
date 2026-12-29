"""Actual isolated HTTP permission/CSRF/bridge boundaries; all Discord reads are fake."""

import os
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS
from dashboard_access_fakes import AccessCollection
from tests import test_cwl_web_roster as roster_fixture
from cwl_web import cwl_pool_roles as http
from utils import cwl_pool_roles as service
from test_cwl_pool_roles import USER, ROLE, TOP, BOT, bot_fixture, claim, send_for
from extensions.tasks.cwl_pool_roles import process_job

OWNER = "505227988229554179"


class PoolRolesHTTP(unittest.IsolatedAsyncioTestCase):
    auth = roster_fixture.RosterTests.auth
    revision = roster_fixture.RosterTests.revision
    call = roster_fixture.RosterTests.call

    async def asyncSetUp(self):
        await roster_fixture.RosterTests.asyncSetUp(self)
        self.app["server_management_mongo"] = NS(bot_config=AccessCollection())
        self.providers.links[USER] = self.providers.links["100"]
        self.member = self.auth(USER)
        options = [
            {"id": str(service.GUILD_ID), "name": "@everyone", "position": 0},
            {
                "id": str(TOP),
                "name": "Bot top",
                "position": 100,
                "permissions": 1 << 28,
            },
            {"id": ROLE, "name": "CWL", "position": 1},
            {
                "id": "444444444444444444",
                "name": "Admin",
                "position": 1,
                "permissions": 8,
            },
            {
                "id": "555555555555555555",
                "name": "Managed",
                "position": 1,
                "managed": True,
            },
            {"id": "666666666666666666", "name": "Above bot", "position": 101},
        ]
        actor = {
            "user_id": OWNER,
            "roles": options,
            "guild": {"owner_id": OWNER},
            "member": {"user": {"id": OWNER}, "roles": []},
        }

        async def read(request, method, path, **kwargs):
            assert method == "GET", "Web process may never change Discord roles"
            if path == "/users/@me":
                return {"id": str(BOT)}
            if path.endswith("/members/" + str(BOT)):
                return {"user": {"id": str(BOT)}, "roles": [str(TOP)]}
            raise AssertionError(path)

        self.discord = AsyncMock(side_effect=read)
        for item in [
            patch.object(http, "identity", AsyncMock(return_value=actor)),
            patch("cwl_web.manage_roles.discord", self.discord),
            patch.dict(os.environ, {"CWL_DISCORD_BRIDGE_SECRET": "s" * 40}),
        ]:
            item.start()
            self.addCleanup(item.stop)

    async def asyncTearDown(self):
        await roster_fixture.RosterTests.asyncTearDown(self)

    async def test_blank_status_does_not_fetch_discord_or_role_choices(self):
        with patch.object(
            http, "choices", AsyncMock(side_effect=AssertionError("choices fetched"))
        ):
            response = await self.call("GET", "/pool-roles", self.owner)
            self.assertEqual(response.status, 200)
            result = await response.json()
        self.assertNotIn("roles", result)
        self.assertNotIn("roles_error", result)
        self.discord.assert_not_awaited()

    async def test_work_state_reports_pause_before_staleness_and_ignores_backup_warning(self):
        store = self.app["store"]
        for path in ("/pool-roles", "/pool-roles?status=1"):
            with self.subTest(path=path):
                store.role_last_contact = 1
                store.role_recovery_error = "Fixture recovery pause"
                response = await self.call("GET", path, self.owner)
                self.assertEqual((await response.json())["work_state"], "ok")
        store.role_recovery_error = None
        self.assertEqual((await self.configure()).status, 200)
        store.role_last_contact = 1
        for path in ("/pool-roles", "/pool-roles?status=1"):
            response = await self.call("GET", path, self.owner)
            self.assertEqual((await response.json())["work_state"], "unavailable")
        with store.role_tx() as db:
            service.pause_recovery(db)
        response = await self.call("GET", "/pool-roles?status=1", self.owner)
        self.assertEqual((await response.json())["work_state"], "paused")
        with store.role_tx() as db:
            db.execute("UPDATE cwl_pool_role_clock SET recovery_paused=0 WHERE id=1")
        store.role_recovery_error = "Fixture recovery pause"
        response = await self.call("GET", "/pool-roles?status=1", self.owner)
        self.assertEqual((await response.json())["work_state"], "paused")
        store.role_recovery_error = None
        store.role_backup_error = "Fixture backup warning"
        with patch("cwl_web.cwl_pool_roles.time.time", return_value=121):
            store.role_last_contact = 1
            response = await self.call("GET", "/pool-roles?status=1", self.owner)
            body = await response.json()
        self.assertEqual(body["work_state"], "ok")
        self.assertEqual(body["worker_warning"], "Fixture backup warning")
        with patch("cwl_web.cwl_pool_roles.time.time", return_value=122):
            response = await self.call("GET", "/pool-roles?status=1", self.owner)
            body = await response.json()
        self.assertEqual(body["work_state"], "unavailable")
        self.assertEqual(body["worker_warning"], "Fixture backup warning")

    async def restart_body(self):
        state = await self.state()
        return {"pools": [
            {key: row[key] for key in ("pool", "revision", "member_basis")}
            for row in state["pools"]
        ]}

    async def pause_roles(self):
        self.assertEqual((await self.configure()).status, 200)
        store = self.app["store"]
        with store.role_tx() as db:
            service.pause_recovery(db)
        store.role_recovery_error = "Fixture recovery pause"
        return store

    async def test_restart_is_guarded_strict_and_makes_no_discord_call(self):
        store = await self.pause_roles()
        body = await self.restart_body()
        for headers, expected in ((None,401),(self.member,403),({"Cookie":self.owner["Cookie"]},403)):
            response = await self.call("POST", "/pool-roles/restart", headers, json=body)
            self.assertEqual(response.status, expected, await response.text())
        for invalid in ({}, {"pools":[]}, {"pools":body["pools"],"extra":True},
                        {"pools":[body["pools"][0],body["pools"][0]]},
                        {"pools":[body["pools"][0],dict(body["pools"][1],extra=True)]},
                        {"pools":[body["pools"][0],dict(body["pools"][1],revision=True)]}):
            response = await self.call("POST", "/pool-roles/restart", self.owner, json=invalid)
            self.assertEqual(response.status,400,await response.text())
        self.discord.reset_mock()
        response = await self.call("POST", "/pool-roles/restart", self.owner, json=body)
        self.assertEqual(response.status,200,await response.text())
        self.assertIn("unverified",await response.json())
        self.discord.assert_not_awaited()
        self.assertIsNone(store.role_recovery_error)

    async def test_restart_rejects_stale_both_pool_guards_and_concurrent_restart(self):
        import asyncio
        store = await self.pause_roles()
        body = await self.restart_body()
        for field,value in (("revision",999),("member_basis","stale")):
            invalid={"pools":[dict(body["pools"][0]),dict(body["pools"][1])]}
            invalid["pools"][1][field]=value
            response=await self.call("POST","/pool-roles/restart",self.owner,json=invalid)
            self.assertEqual(response.status,409,await response.text())
            self.assertIsNotNone(store.role_recovery_error)
        results=await asyncio.gather(*(
            self.call("POST","/pool-roles/restart",self.owner,json=body)
            for _ in range(2)
        ))
        self.assertEqual(sorted(response.status for response in results),[200,409])
        with store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchone()[0],1)

    async def test_failed_restart_commit_keeps_durable_and_local_pause(self):
        store = await self.pause_roles()
        body = await self.restart_body()
        original=store.run_tx
        async def failed(callback, **kwargs):
            def fail_before_commit(db):
                callback(db)
                raise RuntimeError("Fixture commit failed")
            return await original(fail_before_commit, **kwargs)
        with patch.object(store,"run_tx",failed):
            response=await self.call("POST","/pool-roles/restart",self.owner,json=body)
        self.assertGreaterEqual(response.status,500)
        self.assertEqual(store.role_recovery_error,"Fixture recovery pause")
        with store.read() as db:
            self.assertTrue(service.recovery_paused(db))
            self.assertFalse(db.execute("SELECT 1 FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchone())

    async def test_dashboard_grant_role_is_not_an_automatic_role_even_for_owner(self):
        from utils.dashboard_access import DOCUMENT_ID

        collection = self.app["server_management_mongo"].bot_config
        collection.documents[DOCUMENT_ID] = {
            "_id": DOCUMENT_ID,
            "revision": 1,
            "grants": [{"kind": "role", "id": ROLE, "permissions": ["cwl_settings"]}],
        }
        state = await self.state()
        self.assertNotIn(ROLE, [role["id"] for role in state["roles"]])
        row = next(row for row in state["pools"] if row["pool"] == "main")
        response = await self.call(
            "POST",
            "/pool-roles",
            self.owner,
            json={
                "pool": "main",
                "role_id": ROLE,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        self.assertEqual(response.status, 400, await response.text())

    async def state(self):
        response = await self.call("GET", "/pool-roles?choices=1", self.owner)
        self.assertEqual(response.status, 200, await response.text())
        return await response.json()

    async def configure(self, role=ROLE):
        state = await self.state()
        row = next(r for r in state["pools"] if r["pool"] == "main")
        response = await self.call(
            "POST",
            "/pool-roles",
            self.owner,
            json={
                "pool": "main",
                "role_id": role,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        return response

    async def test_picker_and_server_exclude_admin_managed_everyone_and_above_bot(self):
        state = await self.state()
        self.assertEqual(state["roles"], [{"id": ROLE, "name": "CWL"}])
        for role in (
            str(service.GUILD_ID),
            "444444444444444444",
            "555555555555555555",
            "666666666666666666",
        ):
            response = await self.configure(role)
            self.assertEqual(response.status, 400)
        with self.app["store"].tx() as db:
            self.assertTrue(
                all(r["role_id"] is None for r in service.snapshot(db)["pools"])
            )

    async def test_seasons_permission_and_csrf_fail_closed_before_discord(self):
        response = await self.call("GET", "/pool-roles", self.member)
        self.assertEqual(response.status, 403)
        self.discord.assert_not_awaited()
        response = await self.call(
            "POST", "/pool-roles", {"Cookie": self.owner["Cookie"]}, json={}
        )
        self.assertEqual(response.status, 403)
        self.discord.assert_not_awaited()

    async def test_dashboard_signup_succeeds_with_broken_role_and_failure_is_recorded(
        self,
    ):
        self.assertEqual((await self.configure()).status, 200)
        before = self.discord.await_count
        response = await self.call(
            "POST",
            f"/seasons/{self.sid}/signups",
            self.member,
            json={
                "pool": "main",
                "accounts": [{"tag": "#P2Y", "prefer_crystal_1_or_lower": False}],
            },
        )
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(self.discord.await_count, before)
        bot, _, role, _ = bot_fixture()
        role.permissions = 8
        await process_job(
            bot, claim(self.app["store"]), send=send_for(self.app["store"])
        )
        with self.app["store"].tx() as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM signups WHERE user_id=?", (USER,)
                ).fetchone()[0],
                1,
            )
            self.assertTrue(any(r["failure"] for r in service.snapshot(db)["pools"]))

    async def test_status_poll_has_no_discord_reads_and_clear_has_no_removal_job(self):
        self.assertEqual((await self.configure()).status, 200)
        self.discord.reset_mock()
        response = await self.call("GET", "/pool-roles?status=1", self.owner)
        self.assertEqual(response.status, 200)
        self.discord.assert_not_awaited()
        row = next(r for r in (await response.json())["pools"] if r["pool"] == "main")
        self.discord.reset_mock()
        response = await self.call(
            "POST",
            "/pool-roles",
            self.owner,
            json={
                "pool": "main",
                "role_id": None,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        self.assertEqual(response.status, 200)
        self.discord.assert_not_awaited()
        with self.app["store"].tx() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM cwl_pool_role_jobs").fetchone()[0], 0
            )

    async def test_bridge_secret_guild_and_receipt_scope(self):
        path = "/discord/pool-roles"
        body = {"action": "claim", "guild_id": str(service.GUILD_ID)}
        response = await self.call("POST", path, json=body)
        self.assertEqual(response.status, 403)
        headers = {"X-CWL-Discord-Secret": "s" * 40}
        response = await self.call(
            "POST", path, headers, json={**body, "guild_id": "1"}
        )
        self.assertEqual(response.status, 403)
        response = await self.call("POST", path, headers, json=body)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"job": None})
        response = await self.call(
            "POST", path, headers, json={**body, "role_id": ROLE}
        )
        self.assertEqual(response.status, 400)
        response = await self.call(
            "POST",
            path,
            headers,
            json={
                "action": "finish",
                "guild_id": str(service.GUILD_ID),
                "id": "unknown",
                "lease_token": "forged",
                "generation": 1,
            },
        )
        self.assertEqual(await response.json(), {"accepted": False})

    async def test_discord_submit_and_withdraw_use_identical_outbox(self):
        self.assertEqual((await self.configure()).status, 200)
        headers = {"X-CWL-Discord-Secret": "s" * 40}
        with patch("cwl_web.discord_member._guild_member", AsyncMock()):
            response = await self.call(
                "POST",
                "/discord/member",
                headers,
                json={
                    "action": "submit",
                    "guild_id": str(service.GUILD_ID),
                    "user_id": USER,
                    "season_id": self.sid,
                    "pool": "main",
                    "expected_revision": await self.revision(),
                    "accounts": [{"tag": "#P2Y", "prefer_crystal_1_or_lower": False}],
                },
            )
            self.assertEqual(response.status, 200, await response.text())
            with self.app["store"].tx() as db:
                jobs = db.execute("SELECT * FROM cwl_pool_role_jobs").fetchall()
                self.assertEqual(len(jobs), 1)
                self.assertEqual(jobs[0]["user_id"], USER)
            response = await self.call(
                "POST",
                "/discord/member",
                headers,
                json={
                    "action": "withdraw",
                    "guild_id": str(service.GUILD_ID),
                    "user_id": USER,
                    "season_id": self.sid,
                    "tag": "#P2Y",
                    "expected_pool": "main",
                    "expected_revision": await self.revision(),
                },
            )
            self.assertEqual(response.status, 200, await response.text())
        job = claim(self.app["store"])
        self.assertFalse(job["desired"])

    async def test_staff_add_tag_add_pool_change_and_remove_all_enqueue(self):
        self.assertEqual((await self.configure()).status, 200)
        self.providers.linked_owner = AsyncMock(return_value=USER)
        response = await self.call(
            "POST",
            f"/seasons/{self.sid}/staff-signups",
            self.owner,
            json={
                "user_id": USER,
                "pool": "main",
                "accounts": [{"tag": "#P2Y", "prefer_crystal_1_or_lower": False}],
            },
        )
        self.assertEqual(response.status, 201, await response.text())
        response = await self.call(
            "POST",
            f"/seasons/{self.sid}/staff-signups/player",
            self.owner,
            json={
                "tag": "#Q2Y",
                "user_id": USER,
                "pool": "main",
                "has_discord": True,
                "expected_linked_user_id": USER,
                "prefer_crystal_1_or_lower": False,
            },
        )
        self.assertEqual(response.status, 201, await response.text())
        response = await self.call(
            "POST",
            f"/seasons/{self.sid}/staff-signup-changes",
            self.owner,
            json={
                "tags": ["#P2Y"],
                "action": "lazy",
                "revision": await self.revision(),
            },
        )
        self.assertEqual(response.status, 200, await response.text())
        job = claim(self.app["store"])
        self.assertTrue(job["desired"])
        response = await self.call(
            "DELETE",
            f"/seasons/{self.sid}/staff-signups/%23Q2Y",
            self.owner,
            json={"revision": await self.revision()},
        )
        self.assertEqual(response.status, 200, await response.text())
        with self.app["store"].tx() as db:
            row = db.execute(
                "SELECT * FROM cwl_pool_role_jobs WHERE pool='main'"
            ).fetchone()
            self.assertFalse(service.desired(db, row))

    async def test_malformed_settings_and_bridge_actions_are_rejected(self):
        state = await self.state()
        row = next(r for r in state["pools"] if r["pool"] == "main")
        good = {
            "pool": "main",
            "role_id": ROLE,
            "revision": row["revision"],
            "member_basis": row["member_basis"],
        }
        for field, value in [
            ("pool", []),
            ("role_id", []),
            ("role_id", True),
            ("revision", True),
            ("revision", -1),
            ("member_basis", {}),
        ]:
            response = await self.call(
                "POST", "/pool-roles", self.owner, json={**good, field: value}
            )
            self.assertEqual(response.status, 400, await response.text())
        response = await self.call(
            "POST",
            "/discord/pool-roles",
            {"X-CWL-Discord-Secret": "s" * 40},
            json={"guild_id": str(service.GUILD_ID), "action": []},
        )
        self.assertEqual(response.status, 400)

    async def test_blank_bot_poll_uses_authenticated_loopback_without_discord(self):
        from extensions.tasks import cwl_pool_roles as transport
        from test_cwl_pool_roles import bot_fixture

        bot, _, _, _ = bot_fixture()
        with patch.dict(
            os.environ, {"CWL_DISCORD_BRIDGE_URL": str(self.client.make_url("/"))}
        ):
            await transport.poll_once(bot)
        bot.rest.fetch_roles.assert_not_awaited()
        bot.rest.add_role_to_member.assert_not_awaited()
        bot.rest.remove_role_from_member.assert_not_awaited()

    async def test_duplicate_dashboard_submit_has_one_durable_member_job(self):
        self.assertEqual((await self.configure()).status, 200)
        for _ in range(2):
            response = await self.call(
                "POST",
                f"/seasons/{self.sid}/signups",
                self.member,
                json={
                    "pool": "main",
                    "accounts": [{"tag": "#P2Y", "prefer_crystal_1_or_lower": False}],
                },
            )
            self.assertEqual(response.status, 200, await response.text())
        with self.app["store"].tx() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM cwl_pool_role_jobs").fetchone()[0], 1
            )
        bot, _, _, _ = bot_fixture()
        await process_job(
            bot, claim(self.app["store"]), send=send_for(self.app["store"])
        )
        bot.rest.add_role_to_member.assert_awaited_once()

    async def test_discord_outage_keeps_saved_settings_available_and_can_turn_off(self):
        from aiohttp import web

        self.assertEqual((await self.configure()).status, 200)
        self.discord.side_effect = web.HTTPServiceUnavailable(
            text="Discord unavailable"
        )
        response = await self.call("GET", "/pool-roles?choices=1", self.owner)
        self.assertEqual(response.status, 200)
        state = await response.json()
        self.assertTrue(state["roles_error"])
        row = next(r for r in state["pools"] if r["pool"] == "main")
        self.discord.reset_mock()
        response = await self.call(
            "POST",
            "/pool-roles",
            self.owner,
            json={
                "pool": "main",
                "role_id": None,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        self.assertEqual(response.status, 200)
        self.discord.assert_not_awaited()

    async def test_delegated_seasons_scope_and_live_revocation(self):
        import json

        actor = http.identity.return_value
        actor["user_id"] = USER
        actor["member"] = {"user": {"id": USER}, "roles": ["777777777777777777"]}
        actor["roles"].append(
            {
                "id": "777777777777777777",
                "name": "Staff",
                "position": 10,
                "permissions": 0,
            }
        )
        with self.app["store"].tx() as db:
            db.execute(
                "INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)",
                (USER, OWNER, json.dumps(["cwl_settings"])),
            )
        response = await self.call("GET", "/pool-roles", self.member)
        self.assertEqual(response.status, 200, await response.text())
        state = await response.json()
        row = next(r for r in state["pools"] if r["pool"] == "main")
        response = await self.call(
            "POST",
            "/pool-roles",
            self.member,
            json={
                "pool": "main",
                "role_id": ROLE,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        self.assertEqual(response.status, 200, await response.text())
        with self.app["store"].tx() as db:
            db.execute(
                "UPDATE grants SET permissions=? WHERE user_id=?",
                (json.dumps(["cwl_roster"]), USER),
            )
        self.discord.reset_mock()
        self.assertEqual(
            (await self.call("GET", "/pool-roles", self.member)).status, 403
        )
        self.discord.assert_not_awaited()

    async def test_delegated_actor_cannot_grant_permissions_they_do_not_have(self):
        import json

        actor = http.identity.return_value
        actor["user_id"] = USER
        actor["member"] = {"user": {"id": USER}, "roles": ["777777777777777777"]}
        actor["roles"].append(
            {
                "id": "777777777777777777",
                "name": "Staff",
                "position": 10,
                "permissions": 0,
            }
        )
        next(role for role in actor["roles"] if role["id"] == ROLE)["permissions"] = (
            1 << 1
        )
        with self.app["store"].tx() as db:
            db.execute(
                "INSERT INTO grants(user_id,granted_by,permissions) VALUES (?,?,?)",
                (USER, OWNER, json.dumps(["cwl_settings"])),
            )
        response = await self.call("GET", "/pool-roles?choices=1", self.member)
        self.assertEqual(response.status, 200)
        state = await response.json()
        self.assertNotIn(ROLE, [role["id"] for role in state["roles"]])
        row = next(row for row in state["pools"] if row["pool"] == "main")
        response = await self.call(
            "POST",
            "/pool-roles",
            self.member,
            json={
                "pool": "main",
                "role_id": ROLE,
                "revision": row["revision"],
                "member_basis": row["member_basis"],
            },
        )
        self.assertEqual(response.status, 400)

    async def test_picker_forbidden_missing_and_unavailable_preserve_blank_settings(
        self,
    ):
        from aiohttp import web

        for failure in (
            web.HTTPForbidden,
            web.HTTPNotFound,
            web.HTTPServiceUnavailable,
        ):
            with self.subTest(status=failure.status_code):
                with patch.object(http, "identity", AsyncMock(side_effect=failure())):
                    response = await self.call(
                        "GET", "/pool-roles?choices=1", self.owner
                    )
                self.assertEqual(response.status, 200)
                body = await response.json()
                self.assertTrue(body["roles_error"])
                self.assertEqual(body["roles"], [])
                self.assertTrue(all(row["role_id"] is None for row in body["pools"]))
                self.assertNotIn("worker_warning", body)

    async def test_real_bridge_policy_rejects_a_new_dashboard_grant_before_execution(
        self,
    ):
        from utils.dashboard_access import DOCUMENT_ID
        from test_cwl_pool_roles import signup

        self.assertEqual((await self.configure()).status, 200)
        signup(self.app["store"])
        job = claim(self.app["store"])
        headers = {"X-CWL-Discord-Secret": "s" * 40}

        async def send(action, **body):
            response = await self.call(
                "POST",
                "/discord/pool-roles",
                headers,
                json={"guild_id": str(service.GUILD_ID), "action": action, **body},
            )
            self.assertEqual(response.status, 200, await response.text())
            return await response.json()

        receipt = {key: job[key] for key in ("id", "lease_token", "generation")}
        self.assertTrue((await send("validate", **receipt))["role_allowed"])
        self.app["server_management_mongo"].bot_config.documents[DOCUMENT_ID] = {
            "_id": DOCUMENT_ID,
            "revision": 1,
            "grants": [{"kind": "role", "id": ROLE, "permissions": ["cwl_settings"]}],
        }
        blocked = await send("validate", **receipt)
        self.assertTrue(blocked["valid"])
        self.assertFalse(blocked["role_allowed"])
        bot, _, _, _ = bot_fixture()
        await process_job(bot, job, send=send)
        bot.rest.add_role_to_member.assert_not_awaited()
        bot.rest.remove_role_from_member.assert_not_awaited()

    async def test_busy_worker_health_is_authenticated_and_does_not_claim(self):
        from extensions.tasks import cwl_pool_roles as transport
        from unittest.mock import patch

        self.assertEqual((await self.configure()).status, 200)
        body = {"guild_id": str(service.GUILD_ID), "action": "health"}
        path = "/discord/pool-roles"
        response = await self.call("POST", path, json=body)
        self.assertEqual(response.status, 403)
        store = self.app["store"]
        store.role_last_contact = 0
        with store.tx() as db:
            before = [
                dict(row) for row in db.execute("SELECT * FROM cwl_pool_role_jobs")
            ]
        bot, _, _, _ = bot_fixture()
        with patch.dict(
            os.environ, {"CWL_DISCORD_BRIDGE_URL": str(self.client.make_url("/"))}
        ):
            async with transport.queue_lock():
                await transport.poll_once(bot)
        self.assertGreater(store.role_last_contact, 0)
        with store.tx() as db:
            self.assertEqual(
                [dict(row) for row in db.execute("SELECT * FROM cwl_pool_role_jobs")],
                before,
            )
        bot.rest.fetch_roles.assert_not_awaited()
        bot.rest.add_role_to_member.assert_not_awaited()
        response = await self.call("GET", "/pool-roles", self.owner)
        self.assertNotIn("worker_warning", await response.json())

    async def test_configured_default_read_loads_saved_name_but_status_is_local(self):
        self.assertEqual((await self.configure()).status, 200)
        self.discord.reset_mock()
        response = await self.call("GET", "/pool-roles", self.owner)
        self.assertEqual(response.status, 200)
        state = await response.json()
        self.assertEqual(state["saved_roles"]["main"], {"name": "CWL", "allowed": True})
        self.assertGreater(self.discord.await_count, 0)
        self.discord.reset_mock()
        response = await self.call("GET", "/pool-roles?status=1", self.owner)
        self.assertEqual(response.status, 200)
        self.discord.assert_not_awaited()

    async def test_saved_name_retained_when_role_no_longer_eligible(self):
        self.assertEqual((await self.configure()).status, 200)
        actor = http.identity.return_value
        next(role for role in actor["roles"] if role["id"] == ROLE)["permissions"] = 8
        response = await self.call("GET", "/pool-roles", self.owner)
        state = await response.json()
        self.assertEqual(
            state["saved_roles"]["main"], {"name": "CWL", "allowed": False}
        )
        self.assertNotIn(ROLE, [role["id"] for role in state["roles"]])

    async def test_save_replaces_ineligible_saved_metadata_without_refresh(self):
        store = self.app["store"]
        from test_cwl_pool_roles import save

        save(store, role="444444444444444444")
        response = await self.call("GET", "/pool-roles", self.owner)
        self.assertFalse((await response.json())["saved_roles"]["main"]["allowed"])
        response = await self.configure()
        self.assertEqual(response.status, 200)
        result = await response.json()
        self.assertEqual(
            result["saved_roles"]["main"], {"name": "CWL", "allowed": True}
        )

    async def test_saved_safety_does_not_depend_on_viewer_rank(self):
        import json

        self.assertEqual((await self.configure()).status, 200)
        actor = http.identity.return_value
        actor["user_id"] = USER
        actor["member"] = {"user": {"id": USER}, "roles": []}
        with self.app["store"].tx() as db:
            db.execute(
                "INSERT INTO grants(user_id,granted_by,permissions) VALUES(?,?,?)",
                (USER, OWNER, json.dumps(["cwl_settings"])),
            )
        response = await self.call("GET", "/pool-roles", self.member)
        self.assertEqual(response.status, 200)
        result = await response.json()
        self.assertNotIn(ROLE, [r["id"] for r in result["roles"]])
        self.assertTrue(result["saved_roles"]["main"]["allowed"])

    async def test_blank_pause_clears_flag_and_warning_before_later_configuration(self):
        store = self.app["store"]
        with store.role_tx() as db:
            service.pause_recovery(db)
        store.role_recovery_error = "Fixture recovery pause"
        headers = {"X-CWL-Discord-Secret": "s" * 40}
        response = await self.call(
            "POST",
            "/discord/pool-roles",
            headers,
            json={"action": "claim", "guild_id": str(service.GUILD_ID)},
        )
        self.assertEqual(response.status, 200)
        with store.role_tx(track=False) as db:
            self.assertFalse(service.recovery_paused(db))
        self.assertIsNone(store.role_recovery_error)
        with store.role_tx() as db:
            service.pause_recovery(db)
        store.role_recovery_error = "Fixture recovery pause"
        self.assertEqual((await self.configure()).status, 200)
        with store.role_tx(track=False) as db:
            self.assertFalse(service.recovery_paused(db))
        self.assertIsNone(store.role_recovery_error)

    async def test_settings_bridge_is_authenticated_and_strictly_read_only(self):
        path = "/discord/pool-roles"
        body = {"guild_id": str(service.GUILD_ID), "action": "settings"}
        headers = {"X-CWL-Discord-Secret": "s" * 40}
        self.assertEqual((await self.call("POST", path, json=body)).status, 403)
        self.assertEqual((await self.call("POST", path, headers, json={**body, "guild_id": "1"})).status, 403)
        self.assertEqual((await self.call("POST", path, headers, json={**body, "extra": True})).status, 400)
        store = self.app["store"]
        store.role_last_contact = 123
        with store.read() as db:
            before = service.progress_image(db)
        response = await self.call("POST", path, headers, json=body)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"main": None, "lazy": None})
        with store.read() as db:
            self.assertEqual(service.progress_image(db), before)
        self.assertEqual(store.role_last_contact, 123)
        self.assertEqual((await self.configure()).status, 200)
        with store.tx() as db:
            db.execute("UPDATE cwl_pool_role_settings SET role_id=? WHERE pool='lazy'", ("777777777777777777",))
        with store.read() as db:
            before = service.progress_image(db)
        response = await self.call("POST", path, headers, json=body)
        self.assertEqual(await response.json(), {"main": ROLE, "lazy": "777777777777777777"})
        with store.read() as db:
            self.assertEqual(service.progress_image(db), before)
        self.assertEqual(store.role_last_contact, 123)
