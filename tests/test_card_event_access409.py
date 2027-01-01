"""Shared card-event access checks use isolated authoritative provider results."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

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


@pytest.mark.parametrize("unavailable", [("ClashKing",), ("ClashPerk",), ("ClashKing", "ClashPerk")])
def test_partial_links_are_service_failure_even_with_accounts(unavailable):
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": ("ClashPerk",)}, unavailable=unavailable,
    ))
    player = AsyncMock()
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.load_accounts("123", player, resolver=resolve))
    player.assert_not_awaited()


def test_clashperk_only_unverified_account_is_allowed_without_reuse():
    resolve = AsyncMock(return_value=recruit_links.LinksResult(
        sources={"#P2Y": ("ClashPerk",)}, verified={"#P2Y": False},
    ))
    player = AsyncMock(return_value={"tag": "#P2Y", "name": "Player", "current_clan_tag": "#Q2Y",
                                     "current_clan_name": "Family"})

    async def run():
        first = await access.load_accounts("123", player, resolver=resolve)
        second = await access.load_accounts("123", player, resolver=resolve)
        assert first == second == [{"tag": "#P2Y", "name": "Player", "clan_tag": "#Q2Y", "clan_name": "Family"}]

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
