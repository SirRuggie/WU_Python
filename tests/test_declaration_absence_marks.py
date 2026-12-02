"""Per-season Declaration marks preserve roster, publication and policy results."""

import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import pytest

from cwl_web.store import Store
from utils import declaration_absence_marks as marks
from utils.declaration_pings import missing_groups, review_fingerprint
from tests import test_cwl_web_roster as _fixtures


def test_schema_cas_noop_audit_and_restart_are_season_scoped(tmp_path):
    path = tmp_path / "fixture.sqlite"
    store = Store(path)
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES (1,'one'),(2,'two')")
        db.execute("INSERT INTO roster_meta(season_id,revision) VALUES (1,7),(2,11)")
        before = [tuple(row) for row in db.execute("SELECT * FROM roster_meta")]
        assert marks.marks(db, 1) == {}
        empty, saved = marks.save(db, 1, "#P2Y", True, 0, "staff")
        assert empty["revision"] == 0 and saved["revision"] == 1
        assert bool(saved["didnt_join"])
        with pytest.raises(marks.MarkConflict):
            marks.save(db, 1, "#P2Y", False, 0, "other")
        assert marks.save(db, 1, "#P2Y", True, 1, "staff") == (saved, saved)
        assert len(marks.marks(db, 1)) == 1
        assert marks.marks(db, 2) == {}
        assert [tuple(row) for row in db.execute("SELECT * FROM roster_meta")] == before
        audit = [dict(row) for row in db.execute("SELECT * FROM declaration_absence_mark_audit")]
        assert len(audit) == 1 and audit[0]["season_id"] == 1 and audit[0]["actor_id"] == "staff"
        _, cleared = marks.save(db, 1, "#P2Y", False, 1, "staff")
        assert cleared["revision"] == 2 and not cleared["didnt_join"]
    Store(path)
    with store.read() as db:
        assert marks.mark(db, 1, "#P2Y")["revision"] == 2
        assert marks.mark(db, 2, "#P2Y")["revision"] == 0
        assert db.execute("SELECT COUNT(*) FROM declaration_absence_mark_audit").fetchone()[0] == 2


@pytest.mark.parametrize("value, revision", [(1, 0), ("true", 0), (None, 0), (True, True), (True, -1), (True, 2**63)])
def test_malformed_values_never_write(tmp_path, value, revision):
    store = Store(tmp_path / "fixture.sqlite")
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES (1,'one')")
        with pytest.raises(ValueError):
            marks.save(db, 1, "#P2Y", value, revision, "staff")
        assert marks.marks(db, 1) == {}
        assert not db.execute("SELECT 1 FROM declaration_absence_mark_audit").fetchone()


def test_missing_groups_and_fingerprint_include_saved_mark_revisions():
    row = dict(tag="#P2Y", pool="lazy", assigned_clan_tag="#J2Y", arrival_status="missing",
               player_name="Player", user_id="123456789012345678", didnt_join=False, didnt_join_revision=0)
    first = missing_groups([row], "lazy")
    marked = dict(row, didnt_join=True, didnt_join_revision=1)
    assert missing_groups([marked], "lazy") == []
    initial = marks.review_signature([row], "lazy")
    assert initial != marks.review_signature([marked], "lazy")
    cleared = dict(row, didnt_join_revision=2)
    assert initial != marks.review_signature([cleared], "lazy")
    # Even an arrived player's mark invalidates a review with unchanged missing groups.
    arrived = dict(row, tag="#Q2Y", arrival_status="arrived")
    a = marks.review_signature([row, arrived], "lazy")
    b = marks.review_signature([row, dict(arrived, didnt_join=True, didnt_join_revision=1)], "lazy")
    assert review_fingerprint(first, version="lineup:" + a, channel_id="channel", revision=1) != review_fingerprint(
        first, version="lineup:" + b, channel_id="channel", revision=1
    )
    assert marks.review_signature([row, dict(arrived, pool="main", didnt_join=True)], "lazy") == initial


class AbsenceHTTP(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = _fixtures.RosterTests.asyncSetUp
    asyncTearDown = _fixtures.RosterTests.asyncTearDown
    auth = _fixtures.RosterTests.auth
    call = _fixtures.RosterTests.call
    revision = _fixtures.RosterTests.revision
    signup = _fixtures.RosterTests.signup
    host = _fixtures.RosterTests.host

    def path(self, tag="P2Y", sid=None):
        return f"/seasons/{sid or self.sid}/declaration-absence/%23{tag}"

    async def publish(self):
        response = await self.call("POST", f"/seasons/{self.sid}/publication", self.owner,
                                   json={"revision": await self.revision(), "acknowledge_unassigned": True,
                                         "joining_instructions": "Fixture instructions"})
        self.assertEqual(response.status, 201, await response.text())

    async def test_explicit_save_clear_noop_and_scoped_permissions(self):
        await self.signup("main", "#P2Y")
        body = {"didnt_join": True, "mark_revision": 0}
        self.assertEqual((await self.call("PATCH", self.path(), self.member, json=body)).status, 403)
        headers = self.auth("777")
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO grants(user_id,granted_by,permissions) VALUES ('777','owner',?)",
                       (json.dumps(["cwl_signups"]),))
        self.assertEqual((await self.call("PATCH", self.path(), headers, json=body)).status, 403)
        with self.app["store"].tx() as db:
            db.execute("UPDATE grants SET permissions=? WHERE user_id='777'", (json.dumps(["cwl_roster"]),))
        response = await self.call("PATCH", self.path(), headers, json=body)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(await response.json(), {"tag": "#P2Y", "didnt_join": True, "mark_revision": 1})
        self.assertEqual((await self.call("PATCH", self.path(), headers, json=body)).status, 409)
        same = await self.call("PATCH", self.path(), headers, json={"didnt_join": True, "mark_revision": 1})
        self.assertEqual((await same.json())["mark_revision"], 1)
        clear = await self.call("PATCH", self.path(), headers, json={"didnt_join": False, "mark_revision": 1})
        self.assertEqual((await clear.json())["mark_revision"], 2)
        with self.app["store"].read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM declaration_absence_mark_audit").fetchone()[0], 2)

    async def test_concurrent_same_revision_has_one_change_and_one_conflict(self):
        import asyncio

        await self.signup("main", "#P2Y")
        body = {"didnt_join": True, "mark_revision": 0}
        responses = await asyncio.gather(
            self.call("PATCH", self.path(), self.owner, json=body),
            self.call("PATCH", self.path(), self.owner, json=body),
        )
        self.assertEqual(sorted(response.status for response in responses), [200, 409])
        with self.app["store"].read() as db:
            self.assertEqual(marks.mark(db, self.sid, "#P2Y")["revision"], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM declaration_absence_mark_audit").fetchone()[0], 1)

    async def test_patch_waits_for_the_shared_season_delivery_boundary(self):
        import asyncio

        await self.signup("main", "#P2Y")
        lock = self.app["declaration_absence_coordinator"].season(self.sid)
        async with lock:
            pending = asyncio.create_task(self.call(
                "PATCH", self.path(), self.owner,
                json={"didnt_join": True, "mark_revision": 0},
            ))
            await asyncio.sleep(0.02)
            self.assertFalse(pending.done())
            with self.app["store"].read() as db:
                self.assertFalse(marks.mark(db, self.sid, "#P2Y")["didnt_join"])
        response = await asyncio.wait_for(pending, 1)
        self.assertEqual(response.status, 200, await response.text())
        self.assertFalse(lock.locked())

    async def test_waiting_patch_rechecks_expired_session_before_writing(self):
        import asyncio

        await self.signup("main", "#P2Y")
        lock = self.app["declaration_absence_coordinator"].season(self.sid)
        async with lock:
            pending = asyncio.create_task(self.call(
                "PATCH", self.path(), self.owner,
                json={"didnt_join": True, "mark_revision": 0},
            ))
            await asyncio.sleep(0.02)
            self.assertFalse(pending.done())
            with self.app["store"].local.tx() as db:
                db.execute("UPDATE sessions SET expires_at=0")
        response = await asyncio.wait_for(pending, 1)
        self.assertEqual(response.status, 401, await response.text())
        self.assertFalse(lock.locked())
        with self.app["store"].read() as db:
            self.assertEqual(marks.marks(db, self.sid), {})

    async def test_bad_body_nonroster_and_archived_are_rejected(self):
        await self.signup("main", "#P2Y")
        for body in ({}, {"didnt_join": True, "mark_revision": 0, "revision": 0},
                     {"didnt_join": 1, "mark_revision": 0}, {"didnt_join": True, "mark_revision": True}):
            response = await self.call("PATCH", self.path(), self.owner, json=body)
            self.assertEqual(response.status, 400, await response.text())
        body = {"didnt_join": True, "mark_revision": 0}
        self.assertEqual((await self.call("PATCH", self.path("Q2Y"), self.owner, json=body)).status, 404)
        self.assertEqual((await self.call("PATCH", self.path("invalid"), self.owner, json=body)).status, 400)
        with self.app["store"].tx() as db:
            db.execute("UPDATE seasons SET status='archived' WHERE id=?", (self.sid,))
        self.assertEqual((await self.call("PATCH", self.path(), self.owner, json=body)).status, 423)
        with self.app["store"].read() as db:
            self.assertEqual(marks.marks(db, self.sid), {})

    async def test_arrival_and_publication_membership_leave_all_roster_state_unchanged(self):
        await self.signup("main", "#P2Y")
        await self.publish()
        with self.app["store"].read() as db:
            before = {table: [tuple(row) for row in db.execute("SELECT * FROM " + table)]
                      for table in ("roster_meta", "roster_publications", "publication_accounts", "roster_undo", "signups", "roster_entries")}
        response = await self.call("PATCH", self.path(), self.owner, json={"didnt_join": True, "mark_revision": 0})
        self.assertEqual(response.status, 200)
        snapshot = await (await self.call("GET", f"/seasons/{self.sid}/arrival-check?source=published", self.owner)).json()
        self.assertFalse(snapshot["publication_outdated"])
        self.assertTrue(snapshot["accounts"][0]["didnt_join"])
        self.assertEqual(snapshot["accounts"][0]["didnt_join_revision"], 1)
        with self.app["store"].read() as db:
            after = {table: [tuple(row) for row in db.execute("SELECT * FROM " + table)] for table in before}
        self.assertEqual(before, after)
        # Removed signup remains markable through the latest published account.
        with self.app["store"].tx() as db:
            db.execute("DELETE FROM signups WHERE season_id=?", (self.sid,))
        response = await self.call("PATCH", self.path(), self.owner, json={"didnt_join": False, "mark_revision": 1})
        self.assertEqual(response.status, 200)

    async def test_other_season_and_participation_policy_are_unchanged(self):
        await self.signup("lazy", "#P2Y")
        with self.app["store"].tx() as db:
            db.execute("INSERT INTO seasons(id,label) VALUES (999,'Other')")
            from cwl_web.participation_display import decorate_participation_accounts
            from utils.cwl_participation_status import ParticipationEvidence
            account = {"tag": "#P2Y", "assigned_clan_tag": "#J2Y", "source_no_show": True}
            evidence = {"#J2Y": ParticipationEvidence(group_state="ENDED")}
            from cwl_web.bonuses import _view as bonus_view
            before_bonus = bonus_view(db, self.sid)
            before = decorate_participation_accounts([account], evidence)
            marks.save(db, self.sid, "#P2Y", True, 0, "staff")
            after = decorate_participation_accounts([account], evidence)
            self.assertEqual(before, after)
            self.assertEqual(before_bonus, bonus_view(db, self.sid))
            self.assertEqual(marks.marks(db, 999), {})
        snapshot = await (await self.call("GET", f"/seasons/{self.sid}/arrival-check", self.owner)).json()
        self.assertTrue(snapshot["accounts"][0]["didnt_join"])


@pytest.mark.parametrize("marked", [False, True])
def test_fresh_groups_keeps_real_lineup_signature_type_and_binds_absence(marked):
    import asyncio
    from types import SimpleNamespace
    from cwl_web import declaration_lineup, declaration_pings

    rows = [dict(tag="#P2Y", pool="lazy", hosting_pool="lazy", assigned_clan_tag="#J2Y",
                 arrival_status="missing", user_id="123456789012345678",
                 didnt_join=marked, didnt_join_revision=int(marked))]
    signature = declaration_lineup.signature(rows, "lazy", {"#J2Y": "lazy"})
    assert isinstance(signature, list)
    snapshot = {"publication_available": True, "source": "published", "accounts": rows}
    with patch("cwl_web.app.arrival_snapshot", AsyncMock(return_value=snapshot)):
        with patch("cwl_web.declaration_lineup.current", return_value={
            "available": True, "changes": [], "signature": signature, "pools": {"#J2Y": "lazy"},
        }):
            groups, version, unknown, reviewed = asyncio.run(
                declaration_pings.fresh_groups(SimpleNamespace(), "lazy")
            )
    assert reviewed == signature
    assert version == {"lineup": signature, "absence": marks.review_signature(rows, "lazy"),
                       "absence_tags": ["#P2Y"]}
    assert unknown == 0
    assert bool(groups) is not marked
