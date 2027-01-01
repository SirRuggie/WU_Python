"""Shared card-event access checks use isolated authoritative provider results."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

from utils import card_event_access as access, recruit_links
from utils.card_event_settings import CardAccessError
from utils.constants import WARRIORS_UNITED_GUILD_ID


@pytest.mark.parametrize("settings,uid,owners,roles,allowed", [
    ({"enabled": False, "role_id": "99"}, "1", ("1",), (), False),
    ({"enabled": True, "role_id": "99"}, "1", ("1",), (), True),
    ({"enabled": True, "role_id": "99"}, "2", (), ("99",), True),
    ({"enabled": True, "role_id": "99"}, "2", (), (), False),
])
def test_event_gate_is_live_for_owners_and_members(settings, uid, owners, roles, allowed):
    if allowed:
        access.require_event_access(settings, uid, owner_ids=owners, role_ids=roles)
    else:
        with pytest.raises(CardAccessError):
            access.require_event_access(settings, uid, owner_ids=owners, role_ids=roles)


def test_wrong_server_never_uses_owner_bypass():
    with pytest.raises(CardAccessError):
        access.require_event_access({"enabled": True}, "1", guild_id=WARRIORS_UNITED_GUILD_ID + 1,
                                    owner_ids=("1",))


@pytest.mark.parametrize("unavailable", [("ClashKing",), ("ClashPerk",)])
def test_one_failed_link_source_keeps_loaded_accounts(unavailable):
    available = "ClashPerk" if unavailable == ("ClashKing",) else "ClashKing"
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": (available,)}, unavailable=unavailable, forward_unavailable=unavailable,
    ))
    player = AsyncMock(return_value={"tag":"#P2Y","name":"Player","current_clan_tag":"#Q2Y"})
    rows = asyncio.run(access.load_accounts("123", player, resolver=resolve))
    assert [row["tag"] for row in rows] == ["#P2Y"]


@pytest.mark.parametrize("unavailable", [("ClashKing",), ("ClashPerk",), ("ClashKing", "ClashPerk")])
def test_failed_link_sources_without_loaded_accounts_remain_unavailable(unavailable):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(unavailable=unavailable))
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123", AsyncMock(), resolver=resolve))


def test_clashperk_only_unverified_account_is_allowed_without_reuse():
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": ("ClashPerk",)}, verified={"#P2Y": False},
    ))
    player = AsyncMock(return_value={"tag": "#P2Y", "name": "Player", "current_clan_tag": "#Q2Y",
                                     "current_clan_name": "Family"})

    async def run():
        first = await access.load_accounts("123", player, resolver=resolve)
        second = await access.load_accounts("123", player, resolver=resolve)
        assert first == second == [{"tag": "#P2Y", "name": "Player", "clan_tag": "#Q2Y", "clan_name": "Family", "town_hall": None}]

    asyncio.run(run())
    assert resolve.await_count == player.await_count == 2
    assert all(call.kwargs == {"verify_owners": False} for call in resolve.await_args_list)


def test_discord_player_object_uses_same_shared_account_shape():
    resolve = AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y": ("ClashKing",)}))
    player = AsyncMock(return_value=SimpleNamespace(
        tag="#P2Y", name="Player", clan=SimpleNamespace(tag="#Q2Y", name="Family"),
    ))
    rows = asyncio.run(access.load_accounts("123", player, resolver=resolve))
    assert rows[0]["clan_tag"] == "#Q2Y"


@pytest.mark.parametrize("player", [{}, {"tag": "#Q2Y", "name": "Other"},
                                    {"tag": "#P2Y", "name": None}])
def test_unavailable_or_wrong_player_never_becomes_no_accounts(player):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y": ("ClashPerk",)}))
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123", AsyncMock(return_value=player), resolver=resolve))


def test_empty_links_are_confirmed_empty_and_other_accounts_are_refused():
    resolve = AsyncMock(return_value=recruit_links.LinksResult())
    player = AsyncMock()
    assert asyncio.run(access.load_accounts("123", player, resolver=resolve)) == []
    player.assert_not_awaited()
    with pytest.raises(CardAccessError):
        access.owned_account([{"tag": "#P2Y"}], "#Q2Y")


def test_family_accounts_keep_only_active_directory_tags():
    accounts = [{"tag": "#P2Y", "clan_tag": "#Q2Y"}, {"tag": "#G2Y", "clan_tag": None},
                {"tag": "#L2Y", "clan_tag": "#J2Y"}]
    assert access.eligible_accounts(accounts, {"#Q2Y": "Family"}) == accounts[:1]


@pytest.mark.parametrize("failure", [web.HTTPNotFound(text="deleted"), TimeoutError("temporary"), RuntimeError("provider error")])
def test_failed_player_is_omitted_when_another_loaded_and_cannot_be_selected(failure):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y":("ClashKing",),"#Q2Y":("ClashPerk",)},
    ))
    async def player(tag):
        if tag == "#Q2Y":
            raise failure
        return {"tag":tag,"name":"Player","current_clan_tag":"#G2Y"}
    rows = asyncio.run(access.load_accounts("123", player, resolver=resolve))
    assert [row["tag"] for row in rows] == ["#P2Y"]
    expected = CardAccessError if getattr(failure,"status",None) == 404 else access.CardServiceUnavailable
    with pytest.raises(expected):
        access.owned_account(rows,"#Q2Y")


@pytest.mark.parametrize("failure", [TimeoutError("temporary")])
def test_all_failed_players_remain_service_failure(failure):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y":("ClashKing",)}))
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123",AsyncMock(side_effect=failure),resolver=resolve))


def test_one_source_and_its_only_player_failure_remain_unavailable():
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y":("ClashPerk",)},unavailable=("ClashKing",),
    ))
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123",AsyncMock(side_effect=TimeoutError()),resolver=resolve))


def test_shared_timeout_keeps_profiles_that_already_loaded(monkeypatch):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y":("ClashKing",),"#Q2Y":("ClashPerk",)},
    ))
    original_wait = asyncio.wait_for
    async def bounded(awaitable, timeout):
        return await original_wait(awaitable, 0.03 if timeout == 20 else timeout)
    monkeypatch.setattr(access.asyncio, "wait_for", bounded)
    async def player(tag):
        if tag == "#Q2Y":
            await asyncio.Event().wait()
        return {"tag":tag,"name":"Loaded player"}
    rows = asyncio.run(access.load_accounts("123",player,resolver=resolve))
    assert [row["tag"] for row in rows] == ["#P2Y"]


@pytest.mark.parametrize("failure", [TimeoutError("temporary"), RuntimeError("unavailable")])
def test_no_family_profile_with_real_player_failure_is_unavailable(failure):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y":("ClashKing",),"#Q2Y":("ClashPerk",)}))
    async def player(tag):
        if tag=="#P2Y":
            raise failure
        return {"tag":tag,"name":"Outside player","current_clan_tag":"#G2Y"}
    rows=asyncio.run(access.load_accounts("123",player,resolver=resolve))
    with pytest.raises(access.CardServiceUnavailable,match="Linked accounts could not be checked. Try again."):
        access.eligible_accounts(rows,{"#L2Y":"Family"})


def test_no_family_profile_with_source_failure_is_unavailable():
    resolve=AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y":("ClashPerk",)},unavailable=("ClashKing",)))
    player=AsyncMock(return_value={"tag":"#P2Y","name":"Outside","current_clan_tag":"#G2Y"})
    rows=asyncio.run(access.load_accounts("123",player,resolver=resolve))
    with pytest.raises(access.CardServiceUnavailable):
        access.eligible_accounts(rows,{"#L2Y":"Family"})


@pytest.mark.parametrize("kind", ["coc", "provider", "http"])
def test_deleted_profile_plus_outside_is_normal_no_family(kind):
    import coc
    from cwl_web.providers import ProviderUnavailable
    if kind=="coc":
        failure=coc.NotFound(SimpleNamespace(status=404,reason="Not found"),{"reason":"notFound"})
    elif kind=="provider":
        failure=ProviderUnavailable("Clash API returned 404")
        failure.status_code=404
    else:
        failure=web.HTTPNotFound()
    resolve=AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y":("ClashKing",),"#Q2Y":("ClashPerk",)}))
    async def player(tag):
        if tag=="#P2Y":
            raise failure
        return {"tag":tag,"name":"Outside","current_clan_tag":"#G2Y"}
    rows=asyncio.run(access.load_accounts("123",player,resolver=resolve))
    assert access.eligible_accounts(rows,{"#L2Y":"Family"})==[]
    with pytest.raises(CardAccessError):
        access.owned_account(rows,"#P2Y")


@pytest.mark.parametrize("level, expected", [(1, 1), (18, 18), (99, 99), (None, None),
                                            (True, None), (False, None), (18.0, None),
                                            ("18", None), (0, None), (100, None), ({}, None)])
@pytest.mark.parametrize("source", ["mapping", "player"])
def test_town_hall_is_optional_strict_integer(level, expected, source):
    player = {"tag": "#P2Y", "name": "Player", "town_hall": level}
    if source == "player":
        player = SimpleNamespace(**player)
    assert access._account(player, "#P2Y")["town_hall"] == expected


def test_loaded_accounts_order_by_town_hall_then_casefold_name_and_tag():
    profiles = {
        "#P2Y": {"name": "Zulu", "town_hall": 18},
        "#Q2Y": {"name": "beta", "town_hall": 18},
        "#G2Y": {"name": "Alpha", "town_hall": 17},
        "#L2Y": {"name": "BETA", "town_hall": 18},
        "#J2Y": {"name": "Alpha", "town_hall": None},
        "#R2Y": {"name": "Alpha", "town_hall": 1},
    }
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={tag: ("ClashPerk",) for tag in profiles},
    ))
    async def player(tag):
        return {"tag": tag, **profiles[tag]}
    rows = asyncio.run(access.load_accounts("123", player, resolver=resolve))
    assert [row["tag"] for row in rows] == ["#L2Y", "#Q2Y", "#P2Y", "#G2Y", "#R2Y", "#J2Y"]


def test_partial_link_source_keeps_missing_selected_account_recoverable():
    accounts = access.LinkedAccounts([{"tag": "#Q2Y"}], source_failed=True)
    with pytest.raises(access.CardServiceUnavailable, match="Linked accounts could not be checked"):
        access.owned_account(accounts, "#P2Y")
    assert access.owned_account(accounts, "#Q2Y") == {"tag": "#Q2Y"}
    with pytest.raises(CardAccessError):
        access.owned_account(access.LinkedAccounts([{"tag": "#Q2Y"}]), "#P2Y")


def test_deleted_linked_profile_is_confirmed_empty_when_both_sources_answered():
    resolver = AsyncMock(return_value=recruit_links.LinksResult(sources={"#P2Y": ("ClashPerk",)}))
    accounts = asyncio.run(access.load_accounts("123", AsyncMock(side_effect=web.HTTPNotFound()), resolver=resolver))
    assert accounts == [] and not accounts.failed_tags and not accounts.source_failed
    assert access.account_membership(accounts, {"#G2Y": "Family"}) == []


@pytest.mark.parametrize("failure", [web.HTTPForbidden(), web.HTTPTooManyRequests(),
                                    web.HTTPServiceUnavailable(), TimeoutError(), {"tag": "#Q2Y"}])
def test_deleted_plus_real_failed_profile_is_unavailable(failure):
    resolver = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": ("ClashPerk",), "#Q2Y": ("ClashKing",)}))
    async def player(tag):
        if tag == "#P2Y":
            raise web.HTTPNotFound()
        if isinstance(failure, Exception):
            raise failure
        return failure
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123", player, resolver=resolver))


def test_deleted_profile_with_failed_link_source_is_unavailable():
    resolver = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": ("ClashPerk",)}, unavailable=("ClashKing",)))
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123", AsyncMock(side_effect=web.HTTPNotFound()), resolver=resolver))
