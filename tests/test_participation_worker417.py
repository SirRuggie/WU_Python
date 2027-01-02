"""The automatic result checker survives recoverable faults in isolated storage."""
import asyncio
from copy import deepcopy
import logging
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from cwl_web import participation_sync
from cwl_web.store import Store
from test_cwl_dashboard_state import Collection
from utils.cwl_dashboard_state import DashboardDurabilityError, MongoDashboardState


class RecoveryCollection(Collection):
    def find_one(self, query):
        return deepcopy(self.doc) if self.matches(query) else None


class Interval:
    """Release one real worker iteration at a time without changing its interval."""
    def __init__(self):
        self.entered = asyncio.Queue()
        self.release = asyncio.Queue()
        self.intervals = []

    async def sleep(self, seconds):
        self.intervals.append(seconds)
        await self.entered.put(len(self.intervals))
        await self.release.get()

    async def waiting(self):
        return await asyncio.wait_for(self.entered.get(), 2)

    async def tick(self):
        await self.release.put(None)


def worker_asyncio(interval, tasks=None):
    def start(coroutine, **kwargs):
        task = asyncio.create_task(coroutine, **kwargs)
        if tasks is not None:
            tasks.append(task)
        return task

    return SimpleNamespace(
        sleep=interval.sleep,
        CancelledError=asyncio.CancelledError,
        create_task=start,
        Lock=asyncio.Lock,
        Semaphore=asyncio.Semaphore,
        timeout=asyncio.timeout,
        gather=asyncio.gather,
        as_completed=asyncio.as_completed,
        wait_for=asyncio.wait_for,
    )


def storage_fixture(tmp_path, *, seasons=1):
    store = Store(str(tmp_path / "working.sqlite"))
    with store.tx() as db:
        for sid in range(1, seasons + 1):
            db.execute("INSERT INTO seasons(id,label) VALUES (?,?)", (sid, f"Fixture season {sid}"))
            db.execute(
                "INSERT INTO participation_sync_settings"
                "(season_id,cycle,enabled,status,last_checked_at,updated_by,updated_at) "
                "VALUES (?,'2027-01',1,'never',NULL,'fixture','2027-01-01T00:00:00+00:00')",
                (sid,),
            )
    collection = RecoveryCollection()
    owner = MongoDashboardState(collection)
    owner.seed(Path(store.path))
    owner.acquire()
    store.durability = owner
    app = {
        "store": store,
        "participation_sync_locks": {},
        "providers": SimpleNamespace(),
    }
    return app, owner, collection


def sqlite_snapshot(store):
    with sqlite3.connect(store.path) as db:
        return "\n".join(db.iterdump())


async def stop(task, store):
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        # Base failure is asserted by the test, without leaking an unobserved task.
        pass
    await store.close_writer()


@pytest.mark.parametrize("fault_checks", [1, 3], ids=["one-fault", "three-faults"])
def test_real_storage_recovery_does_not_end_result_worker(tmp_path, monkeypatch, caplog, fault_checks):
    async def scenario():
        app, owner, collection = storage_fixture(tmp_path)
        interval = Interval()
        monkeypatch.setattr(participation_sync, "asyncio", worker_asyncio(interval))
        caplog.set_level(logging.WARNING, logger=participation_sync.__name__)
        before = sqlite_snapshot(app["store"])
        old_revision = collection.doc["revision"]
        owner.poisoned = True
        task = asyncio.create_task(participation_sync._worker(app))
        try:
            await interval.waiting()
            for index in range(fault_checks):
                await interval.tick()
                try:
                    await interval.waiting()
                except TimeoutError:
                    assert not task.done(), "Storage recovery ended the automatic result-check task"
                    raise
                assert not task.done()
                assert sqlite_snapshot(app["store"]) == before
                assert collection.doc["revision"] == old_revision
                records = [record for record in caplog.records if record.name == participation_sync.__name__]
                assert len(records) == index + 1
                assert all(record.levelno == logging.ERROR for record in records)
                assert all("DashboardDurabilityError" in record.getMessage() for record in records)

            image = owner.recovery_image()
            owner.confirm_recovery(image)
            owner.finish_recovery(image)
            assert not owner.poisoned
            await interval.tick()
            await interval.waiting()
            saved = app["store"].one(
                "SELECT last_checked_at,status FROM participation_sync_settings WHERE season_id=1"
            )
            assert saved["last_checked_at"] is not None
            assert saved["status"] == "unassigned"
            assert collection.doc["revision"] > old_revision
            assert interval.intervals == [participation_sync.INTERVAL_SECONDS] * (fault_checks + 2)
            assert not task.done()
        finally:
            await stop(task, app["store"])

    asyncio.run(scenario())


@pytest.mark.parametrize("status_attribute", ["status", "status_code"])
@pytest.mark.parametrize("status_value", [503, "private response body Player Sensitive 123456789012345678"])
def test_failed_season_is_logged_once_and_next_season_runs(
    tmp_path, monkeypatch, caplog, status_attribute, status_value,
):
    async def scenario():
        app, _, _ = storage_fixture(tmp_path, seasons=2)
        interval = Interval()
        monkeypatch.setattr(participation_sync, "asyncio", worker_asyncio(interval))
        caplog.set_level(logging.WARNING, logger=participation_sync.__name__)
        visited = []

        class UpstreamFault(Exception):
            pass

        error = UpstreamFault("private response body Player Sensitive 123456789012345678")
        setattr(error, status_attribute, status_value)

        async def check(application, sid):
            visited.append(sid)
            if sid == 1:
                raise error
            await application["store"].run_tx(
                lambda db: db.execute(
                    "UPDATE participation_sync_settings SET last_checked_at='checked' WHERE season_id=?", (sid,)
                ).rowcount
            )

        monkeypatch.setattr(participation_sync, "sync_season", check)
        task = asyncio.create_task(participation_sync._worker(app))
        try:
            await interval.waiting()
            await interval.tick()
            await interval.waiting()
            assert visited == [1, 2]
            rows = app["store"].rows(
                "SELECT season_id,last_checked_at FROM participation_sync_settings ORDER BY season_id"
            )
            assert rows == [{"season_id": 1, "last_checked_at": None},
                            {"season_id": 2, "last_checked_at": "checked"}]
            records = [record for record in caplog.records if record.name == participation_sync.__name__]
            assert len(records) == 1 and records[0].levelno == logging.WARNING
            message = records[0].getMessage()
            assert "season_id=1" in message and "UpstreamFault" in message
            assert f"http_status={503 if type(status_value) is int else None}" in message
            assert all(value not in message for value in (
                "private response body", "Player Sensitive", "123456789012345678"
            ))
            assert records[0].exc_info is None
        finally:
            await stop(task, app["store"])

    asyncio.run(scenario())


@pytest.mark.parametrize("stage", ["sleep", "season-read", "season-check"])
def test_lifecycle_cancellation_is_immediate_at_each_worker_await(tmp_path, monkeypatch, caplog, stage):
    async def scenario():
        app, _, _ = storage_fixture(tmp_path)
        interval = Interval()
        tasks = []
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        monkeypatch.setattr(participation_sync, "asyncio", worker_asyncio(interval, tasks))
        original_read = app["store"].run_tx

        async def blocked(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        if stage == "season-read":
            monkeypatch.setattr(app["store"], "run_tx", blocked)
        elif stage == "season-check":
            monkeypatch.setattr(participation_sync, "sync_season", blocked)

        lifecycle = participation_sync.lifecycle(app)
        await anext(lifecycle)
        try:
            await interval.waiting()
            if stage != "sleep":
                await interval.tick()
                await asyncio.wait_for(entered.wait(), 2)
            await asyncio.wait_for(lifecycle.aclose(), 0.5)
            assert len(tasks) == 1 and tasks[0].cancelled()
            if stage != "sleep":
                assert cancelled.is_set()
            assert not [record for record in caplog.records
                        if record.name == participation_sync.__name__ and record.levelno >= logging.WARNING]
        finally:
            await lifecycle.aclose()
            monkeypatch.setattr(app["store"], "run_tx", original_read)
            await stop(tasks[0], app["store"])

    asyncio.run(scenario())


def test_lifecycle_cleans_up_worker_that_already_failed(tmp_path, monkeypatch, caplog):
    async def scenario():
        app, _, _ = storage_fixture(tmp_path)
        tasks = []
        finished = asyncio.Event()

        async def previously_failed(application):
            finished.set()
            raise RuntimeError("private old worker body Player Sensitive 123456789012345678")

        def start(coroutine, **kwargs):
            task = asyncio.create_task(coroutine, **kwargs)
            tasks.append(task)
            return task

        monkeypatch.setattr(participation_sync, "_worker", previously_failed)
        monkeypatch.setattr(
            participation_sync, "asyncio",
            SimpleNamespace(create_task=start, CancelledError=asyncio.CancelledError),
        )
        caplog.set_level(logging.ERROR, logger=participation_sync.__name__)
        lifecycle = participation_sync.lifecycle(app)
        await anext(lifecycle)
        try:
            await asyncio.wait_for(finished.wait(), 2)
            assert tasks[0].done()
            await lifecycle.aclose()
            assert isinstance(tasks[0].exception(), RuntimeError)
            records = [record for record in caplog.records if record.name == participation_sync.__name__]
            assert len(records) == 1
            assert "RuntimeError" in records[0].getMessage()
            assert all(value not in records[0].getMessage() for value in (
                "private old worker body", "Player Sensitive", "123456789012345678",
            ))
            assert records[0].exc_info is None
        finally:
            await lifecycle.aclose()
            await app["store"].close_writer()

    asyncio.run(scenario())
