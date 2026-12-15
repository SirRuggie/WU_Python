"""Read-only member role cards and transport, using synthetic Discord data."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions.commands import member_roles as card, profile
from extensions.commands import linked_accounts
from extensions.tasks import cwl_pool_roles as transport
from utils.constants import NO_MENTIONS, WARRIORS_UNITED_GUILD_ID as GUILD
from utils import member_role_reads, info_channel_content
from tests.test_profile import _built, _text, _walk, _custom_ids


def role(value, *, position=0, name="Member", permissions=0):
    return NS(id=value, position=position, name=name, permissions=permissions)


def identity():
    return profile.Identity(123, "Fixture member", "fixture_member")


def context(guild=GUILD):
    ctx = NS(user=NS(id=456), interaction=NS(guild_id=guild, member=NS(role_ids=[77])))
    ctx.respond = AsyncMock()
    ctx.interaction.app = NS(rest=NS(edit_message=AsyncMock(side_effect=AssertionError("public edit"))))
    return ctx


def prepared(monkeypatch, *, target=True, staff=False):
    roles = {i: role(i, position=i) for i in (1, 2, 3, 4, 5)}
    member = NS(id=123, username="fixture_member", global_name="Fixture member", role_ids=[1, 2, 3, 4, 5])
    monkeypatch.setattr(card, "role_snapshot", AsyncMock(return_value=(roles, member if target else None)))
    monkeypatch.setattr(card, "role_choices", AsyncMock(side_effect=lambda _db, _guild, kind:
        [{"role_id": "3", "level": 19}] if kind == "th" else [{"role_id": "4"}] ))
    monkeypatch.setattr(card, "active_clan_role_ids", AsyncMock(return_value=["1"]))
    monkeypatch.setattr(card, "configured_roles", AsyncMock(return_value={"main": "2", "lazy": None}))
    monkeypatch.setattr(card, "dashboard_allowed", AsyncMock(return_value=staff))
    monkeypatch.setattr(profile, "resolve_identity", AsyncMock(return_value=identity()))
    return NS(rest=object()), context()


def test_group_precedence_counts_and_other_order():
    rows = [role(i, position=i) for i in range(1, 9)]
    rows += [role(GUILD, name="@everyone"), role(9, name="━ STAFF ━"), role(10, name="War-ready")]
    sources = {"Clans": [1, "2"], "CWL": [2, 3], "Town Hall levels": ["3", "4"], "Server roles": [4, 5]}
    groups = card.grouped_roles(rows, [GUILD, *range(1, 12)], sources)
    assert list(groups) == list(card.GROUPS)
    assert groups == {"Clans": ["1", "2"], "CWL": ["3"], "Town Hall levels": ["4"],
                      "Server roles": ["5"], "Other": ["8", "7", "6", "10"]}
    text = _text(_built(card.render_roles(identity(), rows, groups)))
    assert "9 roles" in text and "<@&9>" not in text and "<@&10>" in text
    assert text.index("### Clans") < text.index("### CWL") < text.index("### Other")


@pytest.mark.parametrize(("ids", "text"), [([], "No server roles"), ([1], "1 role")])
def test_empty_and_singular(ids, text):
    rows = [role(1)]
    payload = _built(card.render_roles(identity(), rows, card.grouped_roles(rows, ids, {})))
    assert text in _text(payload)
    assert "### Clans" not in _text(payload)


def test_text_budget_cuts_other_explicitly():
    rows = [role(100000000000000000 + i, position=i) for i in range(250)]
    groups = card.grouped_roles(rows, [row.id for row in rows], {"Clans": [rows[0].id]})
    text = _text(_built(card.render_roles(identity(), rows, groups)))
    assert linked_accounts.text_units(text) < profile.MESSAGE_TEXT_LIMIT
    assert "more" in text and f"<@&{rows[0].id}>" in text
    assert "250 roles" in text


def test_staff_links_use_exact_targets():
    for staff in (False, True):
        payload = _built(card.render_roles(identity(), [], {}, staff))
        links = {node.get("label"): node["url"] for node in _walk(payload) if "url" in node}
        assert ("Open in dashboard" in links) is staff
        if staff:
            assert links["Open in dashboard"] == "https://dash.warriorsunited.cc/server/members?member=123"
            assert links["Member history ↗"] == "https://dash.warriorsunited.cc/server/moderation/member/123"


@pytest.mark.parametrize("bad", ["", "0", "-1", "a", "１２３", str(2**64), "123:0", "1:extra"])
def test_restart_safe_id_validation(bad):
    assert profile.parse_user_id(bad) is None


@pytest.mark.parametrize("guild", [None, 1])
def test_foreign_guild_never_fetches(monkeypatch, guild):
    snapshot = AsyncMock(side_effect=AssertionError("fetch"))
    monkeypatch.setattr(card, "role_snapshot", snapshot)
    ctx = context(guild)
    asyncio.run(card.show_roles(ctx, 123, object(), object()))
    ctx.respond.assert_awaited_once_with("Use this in Warriors United.", ephemeral=True, **NO_MENTIONS)
    snapshot.assert_not_awaited()


def test_render_reads_target_and_evaluates_actual_viewer_permission(monkeypatch):
    bot, ctx = prepared(monkeypatch, staff=True)
    asyncio.run(card.show_roles(ctx, 123, object(), bot))
    card.role_snapshot.assert_awaited_once_with(bot.rest, GUILD, 123)
    args = card.dashboard_allowed.call_args.args
    assert args[:2] == ({"user_id": "456", "role_ids": [77]}, "roles")
    kwargs = ctx.respond.call_args.kwargs
    assert kwargs["ephemeral"] and "edit" not in kwargs
    assert all(kwargs[key] is False for key in NO_MENTIONS)
    assert "Open in dashboard" in str(_built(kwargs["components"]))


def test_town_halls_sort_descending_and_other_snapshot_is_fresh(monkeypatch):
    bot, ctx = prepared(monkeypatch)
    card.role_choices.side_effect = lambda _db, _guild, kind: [
        {"role_id": "3", "level": 15}, {"role_id": "4", "level": 19}
    ] if kind == "th" else []
    asyncio.run(card.show_roles(ctx, 123, object(), bot, edit=True))
    text = _text(_built(ctx.respond.call_args.kwargs["components"]))
    assert text.index("<@&4>") < text.index("<@&3>")
    assert ctx.respond.call_args.kwargs["edit"] is True
    assert "ephemeral" not in ctx.respond.call_args.kwargs


def test_registry_failure_falls_back_to_other(monkeypatch):
    bot, ctx = prepared(monkeypatch)
    card.active_clan_role_ids.side_effect = RuntimeError("private upstream details")
    asyncio.run(card.show_roles(ctx, 123, object(), bot))
    text = _text(_built(ctx.respond.call_args.kwargs["components"]))
    assert card.GROUPING_NOTE in text and "<@&1>" in text
    assert "private upstream" not in text and "### Other" in text


def test_nonmember_keeps_identity_without_registry_reads(monkeypatch):
    bot, ctx = prepared(monkeypatch, target=False)
    asyncio.run(card.show_roles(ctx, 123, object(), bot))
    text = _text(_built(ctx.respond.call_args.kwargs["components"]))
    assert "Fixture member" in text and "Not in the server" in text
    card.role_choices.assert_not_awaited()


def test_admin_without_grant_has_no_links(monkeypatch):
    bot, ctx = prepared(monkeypatch)
    ctx.interaction.member.permissions = hikari.Permissions.ADMINISTRATOR
    asyncio.run(card.show_roles(ctx, 123, object(), bot))
    assert "Open in dashboard" not in str(_built(ctx.respond.call_args.kwargs["components"]))


def test_fetch_error_red_card_retains_refresh(monkeypatch):
    monkeypatch.setattr(card, "role_snapshot", AsyncMock(side_effect=RuntimeError("secret")))
    ctx = context()
    asyncio.run(card.show_roles(ctx, 123, object(), NS(rest=object())))
    payload = _built(ctx.respond.call_args.kwargs["components"])
    assert "Discord did not answer. Select Refresh." in _text(payload)
    assert "roles_card:123" in _custom_ids(payload)
    assert "secret" not in str(payload)


def test_roles_button_and_accounts_are_new_private_replies(monkeypatch):
    bot, ctx = prepared(monkeypatch)
    asyncio.run(profile.profile_roles_handler(ctx=ctx, action_id="123", mongo=object(), bot=bot))
    assert ctx.respond.call_args.kwargs["ephemeral"] is True
    assert "edit" not in ctx.respond.call_args.kwargs
    ctx.respond.reset_mock()
    monkeypatch.setattr(profile, "load_profile_accounts", AsyncMock(return_value=linked_accounts.AccountsData()))
    asyncio.run(card.roles_accounts(ctx=ctx, action_id="123", coc_client=object()))
    assert ctx.respond.call_args.kwargs["ephemeral"] is True
    assert "edit" not in ctx.respond.call_args.kwargs
    assert all(ctx.respond.call_args.kwargs[key] is False for key in NO_MENTIONS)
    ctx.interaction.app.rest.edit_message.assert_not_awaited()


def test_dead_token_never_falls_back_to_public_edit(monkeypatch):
    bot, ctx = prepared(monkeypatch)
    ctx.respond.side_effect = hikari.NotFoundError("https://invalid", {}, b"", "expired")
    asyncio.run(card.show_roles(ctx, 123, object(), bot, edit=True))
    ctx.interaction.app.rest.edit_message.assert_not_awaited()


@pytest.mark.parametrize("handler", [card.refresh_roles, card.roles_accounts, profile.profile_roles_handler])
def test_malformed_component_replies_privately_without_fetch(monkeypatch, handler):
    snapshot = AsyncMock(side_effect=AssertionError("unexpected read"))
    monkeypatch.setattr(card, "role_snapshot", snapshot)
    ctx = context()
    asyncio.run(handler(ctx=ctx, action_id="123:extra", mongo=object(), bot=object(), coc_client=object()))
    ctx.respond.assert_awaited_once_with("Run /roles again.", ephemeral=True, **NO_MENTIONS)
    snapshot.assert_not_awaited()


def test_snapshot_fetches_roles_and_target_and_preserves_missing_member():
    rest = NS(fetch_roles=AsyncMock(return_value=[role(1)]), fetch_member=AsyncMock(
        side_effect=hikari.NotFoundError("https://invalid", {}, b"", "missing")))
    roles, member = asyncio.run(member_role_reads.role_snapshot(rest, GUILD, 123))
    assert list(roles) == [1] and member is None
    rest.fetch_roles.assert_awaited_once_with(GUILD)
    rest.fetch_member.assert_awaited_once_with(GUILD, 123)


def test_early_groups_omit_explicitly_without_exceeding_text_budget():
    rows = [role(100000000000000000 + i, position=i) for i in range(250)]
    sources = {"Clans": [row.id for row in rows[:200]], "CWL": [rows[200].id],
               "Town Hall levels": [row.id for row in rows[201:220]]}
    text = _text(_built(card.render_roles(identity(), rows, card.grouped_roles(
        rows, [row.id for row in rows], sources))))
    assert linked_accounts.text_units(text) < profile.MESSAGE_TEXT_LIMIT
    assert all(f"### {group}" in text for group in ("Clans", "CWL", "Town Hall levels", "Other"))
    assert "more" in text


def test_shared_role_choices_normalizes_and_filters_overlap(monkeypatch):
    monkeypatch.setattr(member_role_reads.town_halls, "role_choices", AsyncMock(return_value=[
        {"role_id": 1, "level": 19, "emoji": "⚔️"}]))
    monkeypatch.setattr(member_role_reads.server_roles, "panel_roles", AsyncMock(return_value=[
        {"role_id": "1"}, {"role_id": 2}]))
    th = asyncio.run(member_role_reads.role_choices(object(), GUILD, "th"))
    server = asyncio.run(member_role_reads.role_choices(object(), GUILD, "server", town_hall_ids=[1]))
    assert th[0]["role_id"] == "1" and th[0]["emoji"] == "⚔️"
    assert server == [{"role_id": "2"}]


def test_clan_reader_tolerates_rows_and_retains_awaiting_membership():
    class Rows:
        async def to_list(self, **kwargs):
            return [{"type": "FWA", "name": "F", "role_id": 4},
                    {"type": "Tactical", "name": "T", "role_id": "1", "leader_role_id": "2"},
                    {"type": "Awaiting", "name": "A", "role_id": "5"},
                    {"type": "CWL", "role_id": True}, {"type": "CWL", "role_id": "bad"},
                    {"type": "FWA", "role_id": "6", "archived": True}]
    mongo = NS(clans=NS(find=lambda query: Rows()))
    assert asyncio.run(info_channel_content.active_clan_role_ids(mongo)) == ["1", "2", "4", "5"]


def test_cwl_settings_success_cache_and_expiry(monkeypatch):
    clock = [1.0]
    monkeypatch.setattr(transport, "_settings_cache", None)
    monkeypatch.setattr(transport, "_settings_cache_at", 0)
    monkeypatch.setattr(transport.time, "monotonic", lambda: clock[0])
    request = AsyncMock(return_value={"main": "1", "lazy": None})
    monkeypatch.setattr(transport, "bridge", request)
    first = asyncio.run(transport.configured_roles())
    first["main"] = "99"
    assert asyncio.run(transport.configured_roles())["main"] == "1"
    request.assert_awaited_once_with("settings")
    clock[0] = 62
    asyncio.run(transport.configured_roles())
    assert request.await_count == 2


@pytest.mark.parametrize("failure", [transport.BridgeUnavailable("400"), TimeoutError()])
def test_cwl_settings_failure_is_not_cached(monkeypatch, failure):
    monkeypatch.setattr(transport, "_settings_cache", None)
    request = AsyncMock(side_effect=failure)
    monkeypatch.setattr(transport, "bridge", request)
    with pytest.raises(type(failure)):
        asyncio.run(transport.configured_roles())
    assert transport._settings_cache is None
