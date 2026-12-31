"""Synthetic modal and large-history regressions for the ticket interaction path."""

import ast
import asyncio
from copy import deepcopy
from datetime import timedelta
import inspect
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from bson import BSON
import pytest

from extensions.commands import ticket_runtime
from extensions.commands.tickets import (
    account_sync, console, lifecycle, link_review, migrate, resolve, store,
    thread_service,
)
from extensions.commands.linked_accounts import AccountsData
from tests.test_ticket_storage_foundation import (
    Collection, Cursor, EffectRest, NOW, _effect_bot, _linked_account, _mongo,
    _ticket,
)


class ProjectedTickets(Collection):
    """Apply Mongo's exclusion projection and reject a full runtime read."""

    def __init__(self, documents):
        super().__init__(documents)
        self.reads = []
        self.require_projection = True

    def project(self, document, projection):
        if self.require_projection:
            assert projection == store.RUNTIME_PROJECTION
        result = deepcopy(document)
        if result is not None and projection:
            for field, include in projection.items():
                if not include:
                    result.pop(field, None)
        self.reads.append(deepcopy(result))
        return result

    async def find_one(self, query, projection=None, **kwargs):
        document = await super().find_one(query, **kwargs)
        return self.project(document, projection)

    def find(self, query, projection=None, **kwargs):
        cursor = super().find(query, **kwargs)
        return Cursor(self.project(document, projection) for document in cursor.documents)

    async def find_one_and_update(self, query, update, *, projection=None, **kwargs):
        document = await super().find_one_and_update(query, update, **kwargs)
        return self.project(document, projection)



class BoundSlots(Collection):
    def __init__(self):
        super().__init__()
        self.transitions = []
        self.released = []

    async def find_one_and_update(self, query, update, **kwargs):
        result = await super().find_one_and_update(query, update, **kwargs)
        if result is not None:
            self.transitions.append(deepcopy(result))
        return result

    async def delete_one(self, query):
        result = await self.find_one(query)
        if result is None:
            return NS(deleted_count=0)
        self.released.append(deepcopy(result))
        del self.documents[result["_id"]]
        return NS(deleted_count=1)

def modal_context(*, user=99, guild=10):
    return NS(
        user=NS(id=user, username="Staff"), member=NS(id=user, guild_id=guild),
        guild_id=guild, respond_with_modal=AsyncMock(), defer=AsyncMock(),
        interaction=NS(edit_initial_response=AsyncMock()),
    )


class UnavailableDatabase:
    def __getattr__(self, name):
        raise AssertionError(f"Database accessed before modal response: {name}")


@pytest.mark.parametrize("kind,title,label,submitted", [
    ("done", "Done", "Note for the member (shown in their thread)", "close"),
    ("close", "Close without a decision", "Reason shown in both threads", "close"),
    ("reopen", "Reopen ticket", "Reason shown in both threads", "reopen"),
])
def test_lifecycle_form_opens_with_database_unavailable(kind, title, label, submitted):
    ctx = modal_context()
    asyncio.run(console.ticket_lifecycle_open(ctx, f"{kind}|state", mongo=UnavailableDatabase()))
    payload = ctx.respond_with_modal.call_args.kwargs
    assert payload["title"] == title
    assert payload["custom_id"] == f"ticket_lifecycle_submit:{submitted}|state"
    assert label in repr(payload["components"])


def test_link_review_form_opens_with_database_unavailable():
    ctx = modal_context()
    asyncio.run(link_review.yes(ctx, "state", mongo=UnavailableDatabase()))
    assert ctx.respond_with_modal.call_args.kwargs["custom_id"] == "ticket_link_review_submit:state"


@pytest.mark.parametrize("module,name", [(console, "ticket_lifecycle_open"), (link_review, "yes")])
def test_form_openers_only_await_the_modal_response(module, name):
    tree = ast.parse(inspect.getsource(module))
    handler = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
    awaits = [node.value for node in ast.walk(handler) if isinstance(node, ast.Await)]
    assert len(awaits) == 1
    assert ast.unparse(awaits[0].func) == "ctx.respond_with_modal"


def test_staff_detail_encodes_done_and_other_types_encode_close():
    for ticket_type, kind in [("staff", "done"), ("main", "close"), ("account", "close")]:
        ticket = _ticket()
        ticket["ticket_type"] = ticket_type
        view = repr(console.build_ticket_detail(ticket, action_id="state", flags=[], history=[]))
        assert f"ticket_lifecycle_open:{kind}|state" in view


@pytest.mark.parametrize("change", ["owner", "guild", "expired", "permission", "rev", "status"])
def test_lifecycle_submit_revalidates_every_boundary(monkeypatch, change):
    ticket = _ticket()
    mongo = _mongo(ticket)
    data = {"type": "ticket_v2_console_detail", "owner_id": 99, "guild_id": 10,
            "ticket_id": ticket["_id"], "expected_rev": 0, "expected_status": "open"}
    if change == "owner": data["owner_id"] = 98
    if change == "guild": data["guild_id"] = 11
    if change == "expired": data = None
    if change == "rev": mongo.tickets.documents[ticket["_id"]]["rev"] = 1
    if change == "status": mongo.tickets.documents[ticket["_id"]]["status"] = "approved"
    before = deepcopy(mongo.tickets.documents)
    monkeypatch.setattr(console, "get_state", AsyncMock(return_value=data))
    monkeypatch.setattr(console, "_modal_value", lambda *_: "Request complete")
    monkeypatch.setattr(lifecycle.perms, "is_ticket_staff", AsyncMock(return_value=change != "permission"))
    monkeypatch.setattr(lifecycle.perms, "can_handle", AsyncMock(return_value=True))
    monkeypatch.setattr(console, "_transition_result_panel", AsyncMock(return_value=[]))
    asyncio.run(console.ticket_lifecycle_submit(modal_context(), "close|state", mongo=mongo, bot=NS()))
    assert mongo.tickets.documents == before


@pytest.mark.parametrize("change", ["owner", "guild", "expired", "permission", "rev", "status", "conflict", "duplicate"])
def test_link_review_submit_revalidates_every_boundary(monkeypatch, change):
    ticket = _ticket()
    ticket["linked_accounts"] = {"revision": 1, "conflict_key": "key", "conflicting_tags": ["#PYY"], "unavailable_sources": []}
    mongo = _mongo(ticket)
    data = {"type": "ticket_link_review", "owner_id": 99, "guild_id": 10,
            "ticket_id": ticket["_id"], "user_id": ticket["user_id"], "ticket_rev": 0,
            "status": "open", "conflict_key": "key", "conflicting_tags": ["#PYY"]}
    if change == "owner": data["owner_id"] = 98
    if change == "guild": data["guild_id"] = 11
    if change == "expired": data = None
    saved = mongo.tickets.documents[ticket["_id"]]
    if change == "rev": saved["rev"] = 1
    if change == "status": saved["status"] = "approved"
    if change == "conflict": saved["linked_accounts"]["conflict_key"] = "new"
    if change == "duplicate": saved["linked_accounts"]["conflict_review"] = {"conflict_key": "key"}
    before = deepcopy(mongo.tickets.documents)
    monkeypatch.setattr(link_review, "get_state", AsyncMock(return_value=data))
    monkeypatch.setattr(link_review.perms, "can_handle", AsyncMock(return_value=change != "permission"))
    monkeypatch.setattr(console, "_modal_value", lambda *_: "Reviewed all accounts")
    approval = AsyncMock()
    monkeypatch.setattr(resolve, "approve_ticket", approval)
    asyncio.run(link_review.submit(modal_context(), "state", mongo=mongo, bot=NS()))
    approval.assert_not_awaited()
    assert mongo.tickets.documents == before


def large_ticket():
    ticket = _ticket()
    entries = tuple(_linked_account(f"#P{index:08d}") for index in range(76))
    accounts = [account_sync._entry_document(entry) for entry in entries]
    tags = [item["tag"] for item in accounts]
    ticket["linked_accounts"] = {"version": 2, "state": "ready", "revision": 2,
        "current": accounts, "current_tags": tags, "last_attempt_at": NOW,
        "last_success_at": NOW, "retry_required": False, "unavailable_sources": [], "conflicting_tags": []}
    ticket["linked_account_identities"] = [{"tag": tag} for tag in tags]
    ticket["account_identity_audit"] = [
        {"event": "linked_accounts_synced", "current_tags": tags, "at": NOW,
         "source": "automatic_retry", "account_revision": index + 1}
        for index in range(200)
    ]
    assert 300_000 <= len(BSON.encode(ticket)) <= 400_000
    return ticket, entries


@pytest.mark.parametrize("kind", ["close", "close_restart", "approve", "deny"])
def test_large_ticket_completes_decision_and_effects_without_loading_history(monkeypatch, kind):
    restart = kind == "close_restart"
    if restart:
        kind = "close"
    ticket, entries = large_ticket()
    if kind == "close":
        ticket["ticket_type"] = "staff"
    ticket["open_slot_id"] = f"ticket-open:{ticket['user_id']}:{ticket['ticket_type']}"
    ticket["creation_workflow_id"] = f"thread:{ticket['user_id']}:{ticket['ticket_type']}"
    audit = deepcopy(ticket["account_identity_audit"])
    mongo = _mongo()
    mongo.tickets = ProjectedTickets([ticket])
    mongo.ticket_open_slots = BoundSlots()
    rest = EffectRest()
    edit_channel = rest.edit_channel
    interrupted = False

    async def interrupt_archive(channel, **kwargs):
        nonlocal interrupted
        if restart and channel == 102 and kwargs.get("archived") and not interrupted:
            interrupted = True
            raise RuntimeError("Synthetic restart before staff archive")
        return await edit_channel(channel, **kwargs)

    rest.edit_channel = interrupt_archive
    notices = []

    async def create_message(*args, **kwargs):
        notices.append((args, kwargs))
        return NS(id=700 + len(notices))

    rest.create_message = create_message
    bot = _effect_bot(rest)
    monkeypatch.setattr(lifecycle.perms, "is_ticket_staff", AsyncMock(return_value=True))
    monkeypatch.setattr(lifecycle.perms, "is_recruiter", AsyncMock(return_value=True))
    monkeypatch.setattr(lifecycle.perms, "can_handle", AsyncMock(return_value=True))
    monkeypatch.setattr(thread_service, "mark_creation_complete_for_terminal_ticket", AsyncMock())
    monkeypatch.setattr(account_sync, "configured_coc_client", lambda: object())
    monkeypatch.setattr(account_sync, "load_accounts", AsyncMock(return_value=AccountsData(entries=entries)))
    monkeypatch.setattr(console, "request_hub_refresh_best_effort", AsyncMock(return_value=True))

    async def context(*args, **kwargs):
        mongo.ticket_automation_state.documents[f"ticket_staff_context:{ticket['_id']}"] = {
            "_id": f"ticket_staff_context:{ticket['_id']}", "kind": "ticket_staff_context",
            "delivery_state": "delivered", "refresh_requested_at": NOW, "delivered_at": NOW}
        return 800

    monkeypatch.setattr(console, "deliver_staff_identity_context", context)
    monkeypatch.setattr(resolve, "_decision_template", AsyncMock(return_value=None))
    monkeypatch.setattr(console, "_transition_result_panel", AsyncMock(return_value=[]))
    data = {"type": "ticket_v2_console_detail", "owner_id": 99, "guild_id": 10,
            "ticket_id": ticket["_id"], "expected_rev": 0, "expected_status": "open"}
    monkeypatch.setattr(console, "get_state", AsyncMock(return_value=data))
    monkeypatch.setattr(console, "_modal_value", lambda *_: "Request complete")

    async def run():
        claim = await ticket_runtime._insert_open_slot(
            mongo, user_id=ticket["user_id"], ticket_type=ticket["ticket_type"],
            route=ticket_runtime.ROUTE_THREAD, guild_id=ticket["guild_id"],
            workflow_id=ticket["creation_workflow_id"], rollout_revision=1,
            ticket_number=ticket["ticket_number"], now=NOW,
        )
        assert claim.won
        bound = await ticket_runtime.bind_open_slot(
            mongo, slot_id=ticket["open_slot_id"], owner_token=claim.owner_token,
            ticket_id=ticket["_id"], location_id=ticket["location"]["id"], now=NOW,
        )
        assert bound["state"] == ticket_runtime.SLOT_OPEN
        if kind == "close":
            # Exercise the older Close button on a Contact staff request too.
            ctx = modal_context()
            await console.ticket_lifecycle_open(ctx, "close|state", mongo=mongo)
            assert ctx.respond_with_modal.call_args.kwargs["title"] == "Close without a decision"
            # Applicant activity is allowed while the form is open and never overwritten.
            activity = await store.append_candidate_activity(mongo, ticket["_id"],
                message_id=500, author_id=ticket["user_id"], content="Still here", occurred_at=NOW)
            assert activity.won
            await console.ticket_lifecycle_submit(ctx, "close|state", mongo=mongo, bot=bot)
            await console.ticket_lifecycle_submit(ctx, "close|state", mongo=mongo, bot=bot)
        elif kind == "approve":
            assert (await resolve.approve_ticket(bot, mongo, ticket_id=ticket["_id"],
                member=modal_context().member, actor_name="Staff", coc_client=object())).won
        else:
            assert (await resolve.deny_ticket(bot, mongo, ticket_id=ticket["_id"],
                member=modal_context().member, actor_name="Staff", kind=resolve.KIND_DENY_CUSTOM,
                reason="Not eligible", coc_client=object())).won
        await resolve.wait_for_background_effects()
        if restart:
            pending = await store.find_one(mongo, {"_id": ticket["_id"]})
            assert pending["resolution_effects"]["complete"] is False
            assert len(notices) == 2
            assert (await resolve.process_resolution_effects(bot, mongo, pending)).won

    asyncio.run(run())
    saved = mongo.tickets.documents[ticket["_id"]]
    assert saved["status"] == {"close": "closed", "approve": "approved", "deny": "denied"}[kind]
    assert saved["resolution_effects"]["complete"] is True
    assert len(notices) == 2
    assert {kwargs["channel"] for _, kwargs in notices} == {101, 102}
    assert {channel for channel, kwargs in rest.edits if "name" in kwargs} == {101, 102}
    if kind == "close":
        assert rest.channels[101].is_archived and not rest.channels[101].is_locked
        assert rest.channels[102].is_archived and rest.channels[102].is_locked
        assert saved["answer_count"] == 1
    else:
        assert all(not channel.is_archived and not channel.is_locked for channel in rest.channels.values())
    assert mongo.ticket_open_slots.documents == {}
    assert [row["state"] for row in mongo.ticket_open_slots.transitions] == [
        ticket_runtime.SLOT_OPEN, ticket_runtime.SLOT_RELEASE_PENDING,
    ]
    assert len(mongo.ticket_open_slots.released) == 1
    assert mongo.ticket_open_slots.released[0]["ticket_id"] == ticket["_id"]
    assert saved["account_identity_audit"] == audit
    assert mongo.tickets.reads
    assert all("account_identity_audit" not in row for row in mongo.tickets.reads if row)


@pytest.mark.parametrize("change", ["unchanged", "name", "reordered", "first", "after_failure", "added", "removed", "state", "conflict", "unavailable", "failed"])
def test_sync_history_only_records_identity_changes(monkeypatch, change):
    ticket, entries = large_ticket()
    accounts = deepcopy(ticket["linked_accounts"]["current"])
    kwargs = {}
    linked = ticket["linked_accounts"]
    if change == "name": accounts[0].update(name="New name", town_hall=18)
    if change == "reordered": accounts.reverse()
    if change == "first": linked.pop("last_attempt_at")
    if change == "after_failure": linked["state"] = "failed"
    if change == "added": accounts.append({"tag": "#NEW123"})
    if change == "removed": accounts.pop()
    if change == "state": linked["state"] = "empty"
    if change == "conflict": kwargs["conflicts"] = ("#QCC",)
    if change == "unavailable": kwargs["unavailable"] = ("ClashKing",)
    linked.update(flag_refresh_required=True, context_refresh_required=True)
    later = NOW + timedelta(minutes=1)
    if change == "failed":
        update, _, _ = account_sync._failed_update(ticket, source="automatic_retry", at=later, error="timeout")
    else:
        update, _, _ = account_sync._success_update(ticket, source="automatic_retry", at=later, accounts=accounts, **kwargs)
    events = update.get("$push", {}).get("account_identity_audit", {}).get("$each", [])
    assert len(events) == (0 if change in {"unchanged", "name", "reordered"} else 1)
    assert update["$set"]["linked_accounts.revision"] == 3
    assert update["$set"]["linked_accounts.last_attempt_at"] == later
    assert update["$set"]["linked_accounts.fetched_at"] == later
    assert update["$set"]["linked_accounts.flag_refresh_revision"] == 3
    assert update["$set"]["linked_accounts.context_refresh_revision"] == 3
    assert update["$set"]["linked_accounts.source"] == "automatic_retry"
    assert update["$set"]["updated_at"] == later


def test_diagnostic_read_and_migration_replacement_preserve_full_history(monkeypatch):
    ticket, _ = large_ticket()
    ticket = BSON.encode(ticket).decode()
    mongo = _mongo()
    mongo.button_store = Collection([ticket])
    mongo.tickets = ProjectedTickets([ticket])
    mongo.tickets.require_projection = False
    ctx = modal_context()
    ctx.respond = AsyncMock()
    monkeypatch.setattr(migrate.perms, "is_target_admin", AsyncMock(return_value=True))
    monkeypatch.setattr(store, "ensure_indexes", AsyncMock(return_value=[]))
    activate = AsyncMock()
    monkeypatch.setattr(migrate, "activate_canonical_store", activate)

    async def run():
        raw = await store.find(mongo, {}, include_legacy=True)
        assert raw[0]["account_identity_audit"] == ticket["account_identity_audit"]
        command = NS(confirm=True, closed_ticket_id=None, closed_status=None)
        await migrate.MigrateStore.invoke(command, ctx, mongo=mongo)

    asyncio.run(run())
    activate.assert_awaited_once()
    assert mongo.tickets.documents[ticket["_id"]]["account_identity_audit"] == ticket["account_identity_audit"]
    assert mongo.button_store.documents[ticket["_id"]] == ticket
