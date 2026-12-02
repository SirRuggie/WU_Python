"""A post-review change may close only this worker's unstarted declaration claim."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils.declaration_ping_store import DeclarationPingStore, PingConflict


def storage(active):
    collection = SimpleNamespace(
        find_one=AsyncMock(return_value={
            "active": active, "history": [], "last_attempt_at": 0,
        }),
        update_one=AsyncMock(return_value=SimpleNamespace(matched_count=1)),
    )
    return DeclarationPingStore(SimpleNamespace(bot_config=collection), "644963518025826315"), collection


def unstarted():
    return {
        "token": "a" * 32, "runtime": "owned-runtime", "state": "sending",
        "next": 0, "attempting": None, "posted": [], "plan": [],
    }


def test_unstarted_finish_matches_worker_and_zero_delivery_cas():
    owner, collection = storage(unstarted())
    receipt = asyncio.run(owner.finish(
        "lazy", "a" * 32, "failed", "Review changed",
        unstarted_runtime="owned-runtime", now=123,
    ))
    assert receipt["state"] == "failed" and receipt["posted"] == []
    query, changes = collection.update_one.await_args.args
    assert query == {
        "_id": owner.key("lazy"), "active.token": "a" * 32,
        "active.next": 0, "active.attempting": None,
        "active.runtime": "owned-runtime", "active.state": "sending", "active.posted": [],
    }
    assert changes["$set"] == {"active": None}
    assert "last_attempt_at" not in changes["$set"]


@pytest.mark.parametrize("changed", [
    {"runtime": "another-worker"},
    {"state": "uncertain"},
    {"next": 1, "posted": [{"chunk": 0, "message_id": "123456789012345678"}]},
    {"attempting": 0},
])
def test_progress_or_ambiguous_claim_is_preserved(changed):
    active = unstarted() | deepcopy(changed)
    owner, collection = storage(active)
    with pytest.raises(PingConflict):
        asyncio.run(owner.finish("lazy", "a" * 32, "failed", unstarted_runtime="owned-runtime"))
    collection.update_one.assert_not_awaited()
    assert active == unstarted() | changed


def test_progress_racing_the_final_update_is_not_closed():
    owner, collection = storage(unstarted())
    collection.update_one.return_value.matched_count = 0
    with pytest.raises(PingConflict, match="progress changed"):
        asyncio.run(owner.finish("lazy", "a" * 32, "failed", unstarted_runtime="owned-runtime"))
    assert collection.update_one.await_args.args[0]["active.attempting"] is None
