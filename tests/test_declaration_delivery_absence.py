"""Worker timing checks use local SQLite and a fake transport only."""

from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from cwl_web import declaration_delivery as delivery
from cwl_web.store import Store
from extensions.cwl_declaration_transport import PingUncertain
from utils import declaration_absence_marks as marks


class DeliveryAbsenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "fixture.sqlite")
        with self.store.tx() as db:
            db.execute("INSERT INTO seasons(id,label) VALUES (1,'one'),(2,'two')")
        version = {"lineup": [("#P2Y", "123456789012345678", "#J2Y")],
                   "absence": marks.review_signature([{"tag": "#P2Y", "pool": "lazy"}], "lazy"),
                   "absence_tags": ["#P2Y"]}
        self.active = {
            "token": "a" * 32, "pool": "lazy", "season_id": 1,
            "actor_id": "123456789012345678", "runtime": "fixture-runtime",
            "channel": {"id": "234567890123456789"}, "publication_version": version,
            "state": "sending", "next": 0, "attempting": None, "posted": [],
        }
        self.saved = deepcopy(self.active)
        self.transport = SimpleNamespace(send=AsyncMock(return_value="345678901234567890"))
        self.request = SimpleNamespace(app={"store": self.store, "declaration_transport": self.transport})

        async def begin(_pool, _token, index):
            self.saved["attempting"] = index

        async def rejected(_pool, _token, index):
            self.assertEqual(self.saved["attempting"], index)
            self.saved["attempting"] = None

        async def posted(_pool, _token, index, message):
            self.saved["posted"].append({"chunk": index, "message_id": message})
            self.saved.update(next=index + 1, attempting=None)

        async def finish(_pool, _token, state, error):
            self.saved.update(state=state, error=error)
            return deepcopy(self.saved)

        self.storage = SimpleNamespace(
            begin_chunk=AsyncMock(side_effect=begin),
            rejected=AsyncMock(side_effect=rejected),
            posted=AsyncMock(side_effect=posted),
            receipt=AsyncMock(side_effect=lambda *_: deepcopy(self.saved)),
            finish=AsyncMock(side_effect=finish),
            release_test=AsyncMock(),
        )

        @asynccontextmanager
        async def mongo(_request):
            yield SimpleNamespace()

        self.authorized = AsyncMock(return_value=True)
        for target, value in {
            "cwl_web.declaration_delivery.mongo": mongo,
            "cwl_web.declaration_delivery.DeclarationPingStore": lambda *_: self.storage,
            "cwl_web.declaration_delivery.declaration_destinations.authorized": self.authorized,
            "cwl_web.declaration_delivery.declaration_destinations.destination": AsyncMock(),
        }.items():
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def mark(self, tag="#P2Y", season=1):
        with self.store.tx() as db:
            marks.save(db, season, tag, True, 0, "staff")

    async def test_mark_during_authorization_prevents_first_transport_call(self):
        async def authorize(*_):
            self.mark()
            return True

        self.authorized.side_effect = authorize
        await delivery.deliver(self.request, self.active, [{"fixture": 1}])
        self.transport.send.assert_not_awaited()
        self.storage.rejected.assert_awaited_once_with("lazy", self.active["token"], 0)
        self.assertEqual((self.saved["state"], self.saved["next"], self.saved["posted"],
                          self.saved["attempting"]), ("failed", 0, [], None))

    async def test_mark_during_begin_chunk_is_rechecked_before_transport(self):
        async def begin(_pool, _token, index):
            self.saved["attempting"] = index
            self.mark()

        self.storage.begin_chunk.side_effect = begin
        await delivery.deliver(self.request, self.active, [{"fixture": 1}])
        self.transport.send.assert_not_awaited()
        self.assertEqual(self.saved["state"], "failed")
        self.assertIsNone(self.saved["attempting"])

    async def test_mark_after_confirmed_chunk_stops_rest_and_keeps_posted_receipt(self):
        count = 0

        async def authorize(*_):
            nonlocal count
            count += 1
            if count == 2:
                self.mark()
            return True

        self.authorized.side_effect = authorize
        plan = [{"fixture": 1}, {"fixture": 2}]
        await delivery.deliver(self.request, self.active, plan)
        self.transport.send.assert_awaited_once()
        self.assertEqual(self.transport.send.await_args.args[1], plan[0])
        self.assertEqual((self.saved["state"], self.saved["next"], self.saved["attempting"]),
                         ("partial", 1, None))
        self.assertEqual(self.saved["posted"], [{"chunk": 0, "message_id": "345678901234567890"}])

    async def test_test_mode_mark_drift_unlocks_without_transport(self):
        async def authorize(*_):
            self.mark()
            return True

        self.authorized.side_effect = authorize
        await delivery.deliver(self.request, self.active, [{"fixture": 1}], test=True)
        self.transport.send.assert_not_awaited()
        self.storage.release_test.assert_awaited_once_with("lazy", self.active["token"])
        self.storage.finish.assert_not_awaited()
        self.assertEqual((self.active["state"], self.active["attempting"]), ("failed", None))

    async def test_failed_local_cancellation_keeps_uncertain_attempt_and_never_transports(self):
        self.authorized.side_effect = lambda *_: (self.mark(), True)[1]
        self.storage.rejected.side_effect = RuntimeError("fixture receipt unavailable")
        await delivery.deliver(self.request, self.active, [{"fixture": 1}])
        self.transport.send.assert_not_awaited()
        self.assertEqual((self.saved["state"], self.saved["attempting"]), ("uncertain", 0))

    async def test_inflight_transport_failure_remains_uncertain(self):
        self.transport.send.side_effect = PingUncertain("May have posted")
        await delivery.deliver(self.request, self.active, [{"fixture": 1}])
        self.transport.send.assert_awaited_once()
        self.storage.rejected.assert_not_awaited()
        self.assertEqual((self.saved["state"], self.saved["attempting"]), ("uncertain", 0))

    async def test_other_pool_accounts_and_other_season_marks_do_not_change_review(self):
        self.mark("#Q2Y")
        self.mark(season=2)
        await delivery.deliver(self.request, self.active, [{"fixture": 1}])
        self.transport.send.assert_awaited_once()
        self.assertEqual(self.saved["state"], "done")
