"""Projection coverage across the shared slot and Warrior ticket boundaries."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from extensions.commands import ticket_runtime
from extensions.commands.tickets import store
from extensions.warrior import core
from tests.test_ticket_form_latency import ProjectedTickets, large_ticket
from utils.ticket_projection import RUNTIME_PROJECTION


def authority_ticket(route, *, status="open"):
    ticket, _ = large_ticket()
    ticket.update(
        _id=f"ticket_{route}", status=status,
        venue="thread" if route == ticket_runtime.ROUTE_THREAD else "channel",
        runtime=ticket_runtime.THREAD_RUNTIME if route == ticket_runtime.ROUTE_THREAD else ticket_runtime.LEGACY_RUNTIME,
        open_slot_id="ticket-open:30:main", creation_workflow_id=f"workflow:{route}",
    )
    return ticket


def test_all_ticket_runtimes_share_one_projection_definition():
    assert store.RUNTIME_PROJECTION is RUNTIME_PROJECTION
    assert ticket_runtime.RUNTIME_PROJECTION is RUNTIME_PROJECTION
    assert RUNTIME_PROJECTION == {"account_identity_audit": 0}


@pytest.mark.parametrize("route", [ticket_runtime.ROUTE_THREAD, ticket_runtime.ROUTE_LEGACY])
@pytest.mark.parametrize("ticket_id", ["bound", "stale", None])
def test_bound_slot_lookup_projects_both_exact_and_fallback_reads(route, ticket_id):
    ticket = authority_ticket(route, status="closed")
    collection = ProjectedTickets([ticket])
    mongo = NS(tickets=collection, button_store=collection)
    slot = {"_id": ticket["open_slot_id"], "workflow_id": ticket["creation_workflow_id"], "route": route}
    if ticket_id is not None:
        slot["ticket_id"] = ticket["_id"] if ticket_id == "bound" else "old-ticket"
    result = asyncio.run(ticket_runtime._ticket_for_slot(mongo, slot))
    assert result["_id"] == ticket["_id"]
    assert "account_identity_audit" not in result
    assert len(collection.reads) == (2 if ticket_id == "stale" else 1)
    assert collection.documents[ticket["_id"]] == ticket


def test_conflict_terminal_proof_projects_both_ticket_authorities():
    thread = authority_ticket(ticket_runtime.ROUTE_THREAD, status="approved")
    legacy = authority_ticket(ticket_runtime.ROUTE_LEGACY, status="denied")
    mongo = NS(tickets=ProjectedTickets([thread]), button_store=ProjectedTickets([legacy]))
    refs = {(ticket_runtime.ROUTE_THREAD, thread["_id"]), (ticket_runtime.ROUTE_LEGACY, legacy["_id"])}
    assert asyncio.run(ticket_runtime._all_conflict_refs_terminal(mongo, refs))
    mongo.tickets.documents[thread["_id"]]["status"] = "open"
    assert not asyncio.run(ticket_runtime._all_conflict_refs_terminal(mongo, refs))
    for collection in (mongo.tickets, mongo.button_store):
        assert all("account_identity_audit" not in row for row in collection.reads)
    assert mongo.button_store.documents[legacy["_id"]] == legacy
    assert mongo.tickets.documents[thread["_id"]]["account_identity_audit"] == thread["account_identity_audit"]


def test_open_authority_scan_preserves_slot_fields_and_omits_history():
    thread = authority_ticket(ticket_runtime.ROUTE_THREAD)
    legacy = authority_ticket(ticket_runtime.ROUTE_LEGACY)
    mongo = NS(tickets=ProjectedTickets([thread]), button_store=ProjectedTickets([legacy]))
    rows = asyncio.run(ticket_runtime._open_authoritative_tickets(
        mongo, user_id=30, ticket_type="main", limit=4,
    ))
    assert {route for route, _ in rows} == {ticket_runtime.ROUTE_THREAD, ticket_runtime.ROUTE_LEGACY}
    for _, row in rows:
        assert row["open_slot_id"] == "ticket-open:30:main"
        assert row["creation_workflow_id"].startswith("workflow:")
        assert "account_identity_audit" not in row
    assert mongo.tickets.documents[thread["_id"]] == thread
    assert mongo.button_store.documents[legacy["_id"]] == legacy


@pytest.mark.parametrize("selection", ["bound", "open", "approved"])
def test_warrior_ticket_selection_projects_every_read(selection):
    ticket = authority_ticket(ticket_runtime.ROUTE_THREAD, status="approved" if selection == "approved" else "open")
    ticket["handled_at"] = ticket["created_at"]
    collection = ProjectedTickets([ticket])
    before = deepcopy(collection.documents)
    result = asyncio.run(core.open_ticket(
        NS(tickets=collection), ticket["guild_id"], ticket["user_id"],
        **({"ticket_id": ticket["_id"]} if selection == "bound" else {}),
    ))
    assert result["_id"] == ticket["_id"]
    assert "account_identity_audit" not in result
    assert collection.documents == before
    assert all("account_identity_audit" not in row for row in collection.reads if row)
