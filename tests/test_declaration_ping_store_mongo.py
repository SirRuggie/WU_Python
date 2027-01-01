"""Opt-in real Mongo fixture, never the default production endpoint."""

import asyncio
import os
from types import SimpleNamespace as S
from uuid import uuid4
import pytest
from pymongo import AsyncMongoClient
from utils.declaration_ping_store import DeclarationPingStore, PingConflict

URI = os.getenv("WU_DECLARATION_TEST_MONGO_URI")
pytestmark = pytest.mark.skipif(
    not URI, reason="isolated declaration Mongo fixture not supplied"
)
GUILD = "644963518025826315"
ACTOR = "123456789012345678"
CHANNEL = "234567890123456789"
GROUPS = [dict(accounts=[{}], unlinked=[])]
PLAN = [dict(payload="fixture")]


def test_real_revision_claim_double_click_cooldown_and_restart():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_fixture_" + uuid4().hex]
        a = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)
        b = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)
        try:
            assert (await a.read("main"))["revision"] == 0
            await a.configure("main", CHANNEL, "fixture", ACTOR, 0, now=1000)
            with pytest.raises(PingConflict):
                await b.configure("main", CHANNEL, "other", ACTOR, 0, now=1001)
            preview = await a.preview("main", ACTOR, 1, GROUPS, 3, "hash", 1, now=1000)

            async def claim(store):
                return await store.claim(
                    "main", ACTOR, 1, preview["token"], "hash", PLAN, "first", now=1001
                )

            results = await asyncio.gather(claim(a), claim(b))
            assert sum(bool(r[0]) for r in results) == 1
            await a.begin_chunk("main", preview["token"], 0)
            await a.posted("main", preview["token"], 0, "345678901234567890")
            result = await a.finish("main", preview["token"], "done", now=1002)
            assert result["posted"] == [dict(chunk=0, message_id="345678901234567890")]
            assert not (await claim(b))[0]
            other = await a.preview("main", ACTOR, 1, GROUPS, 3, "hash", 1, now=1003)
            with pytest.raises(PingConflict):
                await a.claim(
                    "main",
                    ACTOR,
                    1,
                    other["token"],
                    "hash",
                    PLAN,
                    "first",
                    send_again=True,
                    now=1004,
                )
            later = await a.preview("main", ACTOR, 1, GROUPS, 3, "hash", 1, now=1400)
            with pytest.raises(PingConflict):
                await a.claim(
                    "main", ACTOR, 1, later["token"], "hash", PLAN, "first", now=1401
                )
            assert (
                await a.claim(
                    "main",
                    ACTOR,
                    1,
                    later["token"],
                    "hash",
                    PLAN,
                    "first",
                    send_again=True,
                    now=1401,
                )
            )[0]
            await a.begin_chunk("main", later["token"], 0)
            await b.recover_other_process("main", "second", now=1402)
            recovered = await b.receipt("main", later["token"])
            assert recovered["state"] == "uncertain" and recovered["attempting"] == 0
            assert not (await b.read("main"))["active"]
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())


def test_test_mode_consumes_review_without_receipt_or_cooldown():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_test_fixture_" + uuid4().hex]
        store = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)
        try:
            await store.configure("lazy", CHANNEL, "fixture", ACTOR, 0, now=1000)
            preview = await store.preview(
                "lazy",
                ACTOR,
                1,
                GROUPS,
                3,
                "hash",
                1,
                test_channel={"id": CHANNEL, "name": "test"},
                now=1000,
            )
            with pytest.raises(PingConflict):
                await store.consume_test(
                    "lazy", ACTOR, 1, preview["token"], "stale", now=1001
                )
            await store.consume_test(
                "lazy", ACTOR, 1, preview["token"], "hash", now=1001
            )
            with pytest.raises(PingConflict):
                await store.consume_test(
                    "lazy", ACTOR, 1, preview["token"], "hash", now=1002
                )
            await store.release_test("lazy", preview["token"])
            lane = await store.read("lazy")
            assert (
                lane["history"] == []
                and lane["last_attempt_at"] == 0
                and lane["active"] is None
            )
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())


def test_pool_isolation_history_bound_and_preview_ownership():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_retention_" + uuid4().hex]
        store = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)
        try:
            for pool in ("main", "lazy"):
                await store.configure(pool, CHANNEL, "fixture", ACTOR, 0, now=1000)
            first = None
            for index in range(22):
                at = 1000 + index * 301
                preview = await store.preview(
                    "main", ACTOR, 1, GROUPS, 3, "hash", 1, now=at
                )
                if first is None:
                    first = preview
                with pytest.raises(PingConflict):
                    await store.review(
                        "main", "456789012345678901", 1, preview["token"], now=at
                    )
                await store.claim(
                    "main",
                    ACTOR,
                    1,
                    preview["token"],
                    "hash",
                    PLAN,
                    "runtime",
                    send_again=index > 0,
                    now=at,
                )
                if index == 0:
                    other = await store.preview(
                        "lazy", ACTOR, 1, GROUPS, 3, "hash", 1, now=at
                    )
                    assert (
                        await store.claim(
                            "lazy",
                            ACTOR,
                            1,
                            other["token"],
                            "hash",
                            PLAN,
                            "runtime",
                            now=at,
                        )
                    )[0]
                    await store.finish("lazy", other["token"], "failed", now=at)
                await store.begin_chunk("main", preview["token"], 0)
                await store.posted("main", preview["token"], 0, "345678901234567890")
                await store.finish("main", preview["token"], "done", now=at)
            lane = await store.read("main")
            assert len(lane["history"]) == 20
            assert all(
                "plan" not in row and "runtime" not in row for row in lane["history"]
            )
            assert not await store.receipt("main", first["token"])
            with pytest.raises(PingConflict):
                await store.review("main", ACTOR, 1, first["token"], now=9000)
            assert (await store.read("lazy"))["last_attempt_at"] == 0
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())


def test_season_reset_keeps_pool_cooldown_and_existing_receipts():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_seasons_" + uuid4().hex]
        store = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)

        async def review(pool, season, at):
            return await store.preview(pool, ACTOR, season, GROUPS, 3, "hash", 1, now=at)

        async def claim(pool, season, at, *, again=False):
            row = await review(pool, season, at)
            return row, await store.claim(pool, ACTOR, season, row["token"], "hash", PLAN,
                                          "fixture", send_again=again, now=at)

        async def posted(pool, row, at):
            await store.begin_chunk(pool, row["token"], 0)
            await store.posted(pool, row["token"], 0, "345678901234567890")
            return await store.finish(pool, row["token"], "done", now=at)

        try:
            for pool in ("main", "lazy"):
                await store.configure(pool, CHANNEL, "fixture", ACTOR, 0, now=1000)
            december, result = await claim("main", 12, 1000)
            assert result[0]
            december_receipt = await posted("main", december, 1001)
            with pytest.raises(PingConflict, match="five-minute pool cooldown"):
                await claim("main", 13, 1100)
            january, result = await claim("main", 13, 1302)
            assert result[0]
            # Another season cannot bypass the single pool lock.
            with pytest.raises(PingConflict, match="Another send"):
                await claim("main", 14, 1302)
            lazy, result = await claim("lazy", 13, 1302)
            assert result[0]
            await store.finish("lazy", lazy["token"], "failed", now=1302)
            await posted("main", january, 1303)
            with pytest.raises(PingConflict, match="Review Send again deliberately"):
                await claim("main", 13, 1604)
            again, result = await claim("main", 13, 1604, again=True)
            assert result[0]
            await store.finish("main", again["token"], "failed", now=1604)
            lane = await store.read("main")
            assert store.sent_this_season(lane, 13)
            assert store.season_history(lane, 12) == [december_receipt]
            assert await store.receipt("main", december["token"]) == december_receipt
            assert [r["token"] for r in store.season_history(lane, 13)] == [again["token"], january["token"]]
            assert not store.sent_this_season(lane, 14)
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())


def test_failed_and_uncertain_receipts_use_delivery_evidence_for_the_season():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_attempts_" + uuid4().hex]
        store = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)

        async def claim(at):
            row = await store.preview("main", ACTOR, 13, GROUPS, 3, "hash", 1, now=at)
            await store.claim("main", ACTOR, 13, row["token"], "hash", PLAN, "fixture", now=at)
            return row

        try:
            await store.configure("main", CHANNEL, "fixture", ACTOR, 0, now=1000)
            failed = await claim(1000)
            await store.finish("main", failed["token"], "failed", now=1001)
            lane = await store.read("main")
            assert len(store.season_history(lane, 13)) == 1
            assert not store.sent_this_season(lane, 13)
            uncertain = await claim(1002)
            await store.begin_chunk("main", uncertain["token"], 0)
            await store.finish("main", uncertain["token"], "uncertain", now=1003)
            lane = await store.read("main")
            assert store.sent_this_season(lane, 13)
            assert not store.sent_this_season(lane, 12)
            late = await store.preview("main", ACTOR, 13, GROUPS, 3, "hash", 1, now=1400)
            with pytest.raises(PingConflict, match="Review Send again deliberately"):
                await store.claim("main", ACTOR, 13, late["token"], "hash", PLAN, "fixture", now=1400)
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())


def test_first_new_season_claim_does_not_require_repeat_consent():
    assert URI == "mongodb://127.0.0.1:27154"

    async def run():
        client = AsyncMongoClient(URI)
        db = client["wu_declaration_first_season_" + uuid4().hex]
        store = DeclarationPingStore(S(bot_config=db.bot_config), GUILD)
        try:
            await store.configure("main", CHANNEL, "fixture", ACTOR, 0, now=1000)
            old = await store.preview("main", ACTOR, 12, GROUPS, 3, "hash", 1, now=1000)
            await store.claim("main", ACTOR, 12, old["token"], "hash", PLAN, "fixture", now=1000)
            await store.begin_chunk("main", old["token"], 0)
            await store.posted("main", old["token"], 0, "345678901234567890")
            await store.finish("main", old["token"], "done", now=1001)
            fresh = await store.preview("main", ACTOR, 13, GROUPS, 3, "hash", 1, now=1302)
            claimed, active = await store.claim(
                "main", ACTOR, 13, fresh["token"], "hash", PLAN, "fixture", now=1302)
            assert claimed and active["season_id"] == 13
            await store.finish("main", fresh["token"], "failed", now=1302)
        finally:
            await client.drop_database(db.name)
            await client.close()

    asyncio.run(run())
