"""Shared Clash of Cards access and linked-account reads."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
import re

import pymongo
import coc

from utils import recruit_links
from utils.card_event_settings import CardAccessError, discord_id, require_access
from utils.clan_directory import active_clan_query, is_active_clan
from utils.clash_tags import normalize
from utils.constants import WARRIORS_UNITED_GUILD_ID


LINKED_ACCOUNTS_UNAVAILABLE = "Linked accounts could not be checked. Try again."


class CardServiceUnavailable(Exception):
    """A required upstream could not provide an authoritative result."""


class LinkedAccounts(list):
    """Loaded profiles with omitted upstream failures retained for access decisions."""
    def __init__(self, rows=(), *, failed_tags=(), source_failed=False):
        super().__init__(rows)
        self.failed_tags = frozenset(failed_tags)
        self.source_failed = source_failed


def _not_found(error):
    return (isinstance(error, coc.NotFound) or getattr(error, "status", None) == 404
            or getattr(error, "status_code", None) == 404)


def require_event_access(settings, user_id, *, guild_id=WARRIORS_UNITED_GUILD_ID,
                         owner_ids=(), role_ids=()):
    if str(guild_id) != str(WARRIORS_UNITED_GUILD_ID):
        raise CardAccessError("Clash of Cards is available in Warriors United.")
    require_access(settings, user_id, owner_ids=owner_ids, role_ids=role_ids)


async def family_clans(mongo):
    """Current family tags, excluding Awaiting, archived and removed clans."""
    with pymongo.timeout(8):
        rows = await mongo.clans.find(
            active_clan_query(), {"tag": 1, "name": 1, "type": 1,
                                  "archived": 1, "removed": 1},
        ).to_list(length=501)
    if not isinstance(rows, list) or len(rows) > 500:
        raise CardServiceUnavailable("Family clans could not be checked. Try again.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise CardServiceUnavailable("Family clans could not be checked. Try again.")
        tag = normalize(row.get("tag"))
        if is_active_clan(row) and not re.fullmatch(r"#[0289PYLQGRJCUV]{3,15}", tag):
            raise CardServiceUnavailable("Family clans could not be checked. Try again.")
        if tag and is_active_clan(row):
            result[tag] = str(row.get("name") or tag)[:100]
    return result


def _account(player, tag):
    if isinstance(player, Mapping):
        actual = normalize(player.get("tag"))
        clan_tag = normalize(player.get("current_clan_tag") or player.get("clan_tag")) or None
        clan_name = player.get("current_clan_name") or player.get("clan_name")
        name = player.get("name")
        town_hall = player.get("town_hall")
    else:
        actual = normalize(getattr(player, "tag", None))
        clan = getattr(player, "clan", None)
        clan_tag = normalize(getattr(clan, "tag", None)) or None
        clan_name = getattr(clan, "name", None)
        name = getattr(player, "name", None)
        town_hall = getattr(player, "town_hall", None)
    if actual != tag or not isinstance(name, str) or not name.strip():
        raise CardServiceUnavailable(LINKED_ACCOUNTS_UNAVAILABLE)
    return {"tag": tag, "name": name[:100], "clan_tag": clan_tag,
            "clan_name": str(clan_name)[:100] if clan_name else None,
            "town_hall": town_hall if type(town_hall) is int and 1 <= town_hall <= 99 else None}


async def load_accounts(user_id, fetch_player, *, resolver=None):
    """Read both link sources afresh, as profile Refresh does, without verification gates."""
    uid = discord_id(user_id)
    try:
        links = await asyncio.wait_for(
            (resolver or recruit_links.resolve)(int(uid), verify_owners=False), 20,
        )
        source_failed = bool(links.unavailable or links.forward_unavailable)
        tags = list(links.sources)
        if len(tags) > 100:
            raise CardServiceUnavailable("Too many linked accounts. Try again.")
        semaphore = asyncio.Semaphore(5)
        completed = []
        deleted = set()

        async def read(tag):
            async with semaphore:
                try:
                    player = await asyncio.wait_for(fetch_player(tag), 10)
                except Exception as exc:
                    if _not_found(exc):
                        deleted.add(tag)
                        return None
                    raise
                account = _account(player, tag)
                completed.append(account)
                return account

        try:
            rows = await asyncio.wait_for(
                asyncio.gather(*(read(tag) for tag in tags), return_exceptions=True), 20,
            )
        except TimeoutError as exc:
            rows = [*completed, exc]
        for row in rows:
            if isinstance(row, asyncio.CancelledError):
                raise row
        loaded = [row for row in rows if isinstance(row, dict)]
        failed_tags = set(tags) - deleted - {row["tag"] for row in loaded}
        if not loaded and (source_failed or failed_tags):
            raise CardServiceUnavailable(LINKED_ACCOUNTS_UNAVAILABLE)
    except CardServiceUnavailable:
        raise
    except Exception as exc:
        raise CardServiceUnavailable(LINKED_ACCOUNTS_UNAVAILABLE) from exc
    return LinkedAccounts(sorted(loaded, key=lambda row: (-(row["town_hall"] or 0),
                                                         row["name"].casefold(), row["tag"])),
                          failed_tags=failed_tags, source_failed=source_failed)


def account_membership(accounts, family):
    """Keep every owned profile and derive its family flag from the current directory."""
    return LinkedAccounts(
        [dict(row, in_family=row["clan_tag"] in family) for row in accounts],
        failed_tags=getattr(accounts, "failed_tags", ()),
        source_failed=getattr(accounts, "source_failed", False),
    )


def require_family(account, family, current=None):
    if account["clan_tag"] not in family or (current is not None and current.get(account["tag"]) not in family):
        raise CardAccessError("This account is not in a family clan")


def eligible_accounts(accounts, family):
    rows = [row for row in accounts if row["clan_tag"] in family]
    failed_tags = getattr(accounts, "failed_tags", ())
    source_failed = getattr(accounts, "source_failed", False)
    if not rows and (failed_tags or source_failed):
        raise CardServiceUnavailable(LINKED_ACCOUNTS_UNAVAILABLE)
    return LinkedAccounts(rows, failed_tags=failed_tags, source_failed=source_failed)


async def current_membership(family, fetch_roster):
    """Read a complete bounded current family snapshot; failures remain unavailable."""
    gate = asyncio.Semaphore(3)

    async def read(clan_tag):
        async with gate:
            roster = await asyncio.wait_for(fetch_roster(clan_tag), 8)
        if not isinstance(roster, dict) or normalize(roster.get("tag")) != clan_tag:
            raise CardServiceUnavailable("Family membership could not be checked. Try again.")
        members = roster.get("members")
        if not isinstance(members, list) or len(members) > 50:
            raise CardServiceUnavailable("Family membership could not be checked. Try again.")
        tags = []
        for member in members:
            tag = normalize(member.get("tag")) if isinstance(member, dict) else ""
            if not re.fullmatch(r"#[0289PYLQGRJCUV]{3,15}", tag) or tag in tags:
                raise CardServiceUnavailable("Family membership could not be checked. Try again.")
            tags.append(tag)
        return clan_tag, tags

    try:
        rows = await asyncio.wait_for(asyncio.gather(
            *(read(tag) for tag in family), return_exceptions=True,
        ), 20)
        if any(isinstance(row, BaseException) for row in rows):
            raise CardServiceUnavailable("Family membership could not be checked. Try again.")
        result = {}
        for clan, tags in rows:
            for tag in tags:
                if tag in result:
                    raise CardServiceUnavailable("Family membership changed. Try again.")
                result[tag] = clan
        return result
    except CardServiceUnavailable:
        raise
    except Exception as exc:
        raise CardServiceUnavailable("Family membership could not be checked. Try again.") from exc


def owned_account(accounts, tag):
    tag = normalize(tag)
    account = next((row for row in accounts if row["tag"] == tag), None)
    if account is None:
        if tag in getattr(accounts, "failed_tags", ()) or getattr(accounts, "source_failed", False):
            raise CardServiceUnavailable(LINKED_ACCOUNTS_UNAVAILABLE)
        raise CardAccessError("Select one of your linked accounts.")
    return account
