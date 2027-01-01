"""Declaration reads stay query-only and independent of the writer queue."""

import asyncio
from datetime import datetime, timezone
import sqlite3
import threading
import unittest
from unittest.mock import patch

from cwl_web.exports import EXPORT_BASES, EXPORT_KINDS, _export_snapshot
from cwl_web.participation_display import decorate_export_snapshot
import test_cwl_web_bonuses as bonus_fixtures
import test_declaration_extras as extras_fixtures


class ExportReadTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = bonus_fixtures.BonusTests.asyncSetUp
    asyncTearDown = bonus_fixtures.BonusTests.asyncTearDown
    auth = bonus_fixtures.BonusTests.auth
    call = bonus_fixtures.BonusTests.call
    revision = bonus_fixtures.BonusTests.revision
    signup = bonus_fixtures.BonusTests.signup
    setup_published = bonus_fixtures.BonusTests.setup_published

    async def test_every_kind_and_basis_is_query_only_with_identical_response(self):
        await self.setup_published()
        store = self.app["store"]
        instant = datetime(2027, 1, 1, tzinfo=timezone.utc)
        # These optional bonus tables are created by initialization or write
        # paths, never by the export's shared bonus projection.
        with store.tx() as db:
            for name in (
                "bonus_main_settings", "bonus_main_exclusions", "bonus_main_draw_awards",
            ):
                db.execute(f"DROP TABLE {name}")
            before = list(db.iterdump())
        actual_read = store.run_read
        observed = []

        async def checked_read(operation):
            def checked(db):
                self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
                changes = db.total_changes
                result = operation(db)
                self.assertEqual(db.total_changes, changes)
                observed.append(True)
                return result
            return await actual_read(checked)

        store.run_read = checked_read
        with patch("cwl_web.exports.datetime", wraps=datetime) as clock:
            clock.now.return_value = instant
            for kind in sorted(EXPORT_KINDS):
                for basis in sorted(EXPORT_BASES):
                    with self.subTest(kind=kind, basis=basis):
                        with store.read() as db:
                            expected = decorate_export_snapshot(
                                db, self.sid,
                                _export_snapshot(db, self.sid, kind, basis, instant.isoformat()),
                            )
                        response = await self.call(
                            "GET", f"/seasons/{self.sid}/export-preview?kind={kind}&basis={basis}",
                            self.owner,
                        )
                        self.assertEqual(response.status, 200, await response.text())
                        self.assertEqual(await response.json(), expected)
        self.assertEqual(len(observed), len(EXPORT_KINDS) * len(EXPORT_BASES))
        with store.read() as db:
            self.assertEqual(list(db.iterdump()), before)

    async def test_absent_required_table_does_not_trigger_hidden_creation(self):
        await self.setup_published()
        store = self.app["store"]
        with store.tx() as db:
            db.execute("DROP TABLE bonus_imported_winners")
            before = list(db.iterdump())
        for basis in sorted(EXPORT_BASES):
            with self.subTest(basis=basis):
                def read(db):
                    self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
                    return _export_snapshot(db, self.sid, "bonus-history", basis, "fixture")
                with self.assertRaisesRegex(sqlite3.OperationalError, "no such table"):
                    await store.run_read(read)
                with store.read() as db:
                    self.assertEqual(list(db.iterdump()), before)

    async def test_export_reads_last_committed_snapshot_while_writer_is_saving(self):
        await self.setup_published()
        store = self.app["store"]
        entered, release = threading.Event(), threading.Event()
        before_revision = await self.revision()
        with store.read() as db:
            publication_revision = db.execute(
                "SELECT revision FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1",
                (self.sid,),
            ).fetchone()[0]
            old_name = db.execute(
                "SELECT player_name FROM signups WHERE season_id=? AND tag='#P2Y'",
                (self.sid,),
            ).fetchone()[0]
        def slow_save(db):
            db.execute("UPDATE signups SET player_name='Unconfirmed edit' WHERE season_id=?", (self.sid,))
            db.execute("UPDATE roster_meta SET revision=revision+1 WHERE season_id=?", (self.sid,))
            entered.set()
            self.assertTrue(release.wait(10))
        pending = asyncio.create_task(store.run_tx(slow_save))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            for kind in sorted(EXPORT_KINDS):
                for basis in sorted(EXPORT_BASES):
                    response = await asyncio.wait_for(self.call(
                        "GET", f"/seasons/{self.sid}/export-preview?kind={kind}&basis={basis}", self.owner,
                    ), 2)
                    self.assertEqual(response.status, 200, await response.text())
                    body = await response.json()
                    self.assertEqual(
                        body["summary"]["roster_revision"],
                        publication_revision if basis == "published" else before_revision,
                    )
                    if kind == "accounts":
                        self.assertEqual(body["rows"][0]["player_name"], old_name)
                    self.assertFalse(pending.done())
        finally:
            release.set()
            await pending
        with store.read() as db:
            self.assertEqual(db.execute("SELECT player_name FROM signups WHERE season_id=?", (self.sid,)).fetchone()[0], "Unconfirmed edit")


class ExtrasReadTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = extras_fixtures.DeclarationExtrasHTTP.asyncSetUp
    asyncTearDown = extras_fixtures.DeclarationExtrasHTTP.asyncTearDown
    auth = extras_fixtures.DeclarationExtrasHTTP.auth
    call = extras_fixtures.DeclarationExtrasHTTP.call
    revision = extras_fixtures.DeclarationExtrasHTTP.revision
    signup = extras_fixtures.DeclarationExtrasHTTP.signup
    prepare = extras_fixtures.DeclarationExtrasHTTP.prepare
    publish = extras_fixtures.DeclarationExtrasHTTP.publish

    async def test_member_check_reads_last_committed_marks_during_slow_save(self):
        await self.prepare()
        store = self.app["store"]
        before_revision = await self.revision()
        entered, release = threading.Event(), threading.Event()
        actual_read = store.run_read
        observed = []
        async def checked_read(operation):
            def checked(db):
                self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
                result = operation(db)
                self.assertEqual(db.total_changes, 0)
                observed.append(True)
                return result
            return await actual_read(checked)
        store.run_read = checked_read
        def slow_save(db):
            from utils.roster_player_marks import save
            save(db, "#V2Y", True, 0, "fixture")
            entered.set()
            self.assertTrue(release.wait(10))
        pending = asyncio.create_task(store.run_tx(slow_save))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            response = await asyncio.wait_for(
                self.call("GET", self.path + "?source=draft", self.owner), 2,
            )
            self.assertEqual(response.status, 200, await response.text())
            body = await response.json()
            self.assertEqual(body["revision"], before_revision)
            target = next(row for row in body["clans"] if row["tag"] == "#C2Y")
            self.assertIn("#V2Y", {row["tag"] for row in target["extras"]})
            self.assertEqual(target["fillers"], [])
            self.assertFalse(pending.done())
            self.assertEqual(observed, [True])
        finally:
            release.set()
            await pending

    async def test_marks_and_revision_share_snapshot_and_new_commit_returns_conflict(self):
        from utils.roster_player_marks import marks, save
        await self.prepare()
        store = self.app["store"]
        # WAL lets this adversarial fixture commit while the first snapshot
        # remains open, exposing any accidental split between revision/marks.
        with sqlite3.connect(store.path) as writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        revisions, captured_marks = [], []
        from cwl_web.declaration_extras import _snapshot
        def observed_snapshot(db, sid, source):
            value = _snapshot(db, sid, source)
            if source == "draft":
                revisions.append(value[2])
            return value
        def commit_before_marks(db):
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            if not captured_marks:
                with store.tx() as writer:
                    save(writer, "#V2Y", True, 0, "fixture")
            saved = marks(db)
            captured_marks.append(saved)
            return saved
        old_revision = await self.revision()
        with patch("cwl_web.declaration_extras._snapshot", side_effect=observed_snapshot), patch(
            "utils.roster_player_marks.marks", side_effect=commit_before_marks,
        ):
            response = await self.call("GET", self.path + "?source=draft", self.owner)
        self.assertEqual(response.status, 409, await response.text())
        self.assertEqual(revisions[:2], [old_revision, old_revision])
        self.assertNotIn("#V2Y", captured_marks[0])
        self.assertEqual(await self.revision(), old_revision + 1)

    async def test_absent_mark_table_fails_without_creating_or_writing(self):
        from utils.roster_player_marks import marks
        await self.prepare()
        store = self.app["store"]
        with store.tx() as db:
            db.execute("DROP TABLE roster_player_marks")
            before = list(db.iterdump())
        with self.assertRaisesRegex(sqlite3.OperationalError, "no such table"):
            await store.run_read(marks)
        with store.read() as db:
            self.assertEqual(list(db.iterdump()), before)
