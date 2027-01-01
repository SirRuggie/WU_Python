"""Authenticated HTTP adaptation for the shared Clash of Cards event."""
from __future__ import annotations

import asyncio
from functools import wraps
import time

from aiohttp import web
from pymongo.errors import PyMongoError

from utils import card_event_access as access, card_season
from utils.card_collections import CardCollections
from utils.card_event_settings import CardAccessError, CardConflict, CardEventSettings, revision
from utils.constants import WARRIORS_UNITED_GUILD_ID
from .access_control import OWNER_IDS
from .access_settings import member_roles
from .server_management import discord, mongo

API = "/api/cwl/event-cards"
_membership_clock = time.monotonic


def adapted(handler):
    @wraps(handler)
    async def call(request):
        try:
            from .app import _require as require_session
            require_session(request)
            return await handler(request)
        except CardConflict as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        except CardAccessError as exc:
            raise web.HTTPForbidden(text=str(exc)) from None
        except access.CardServiceUnavailable as exc:
            message = (access.LINKED_ACCOUNTS_UNAVAILABLE
                       if str(exc) == access.LINKED_ACCOUNTS_UNAVAILABLE
                       else "Clash of Cards is unavailable. Try again.")
            raise web.HTTPServiceUnavailable(text=message) from exc
        except (PyMongoError, TimeoutError) as exc:
            raise web.HTTPServiceUnavailable(text="Clash of Cards is unavailable. Try again.") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise web.HTTPBadRequest(text="Review the selected account and cards, then try again.") from exc
    return call


def response(payload):
    return web.json_response(payload, headers={"Cache-Control": "private, no-store"})


def _query(request, allowed=()):
    if set(request.query) - set(allowed) or any(len(request.query.getall(key)) != 1 for key in request.query):
        raise web.HTTPBadRequest(text="Invalid Clash of Cards request.")


def _page(request):
    try:
        offset = int(request.query.get("offset", "0"))
        limit = int(request.query.get("limit", "25"))
    except ValueError:
        raise web.HTTPBadRequest(text="Select a valid page.") from None
    if not 0 <= offset <= 500 or not 1 <= limit <= 50:
        raise web.HTTPBadRequest(text="Select a valid page.")
    return offset, limit


async def _json(request, fields):
    from .app import _json as read_json
    body = await read_json(request)
    if set(body) != set(fields):
        raise web.HTTPBadRequest(text="Review every card field before saving.")
    return body


def _settings(row):
    return {"enabled": row.get("enabled") is True, "role_id": row.get("role_id"),
            "revision": revision(row.get("revision", 0))}


async def _roles(request, uid):
    async def fetch():
        result = await discord(request, "GET", f"/guilds/{WARRIORS_UNITED_GUILD_ID}/members/{uid}")
        if not isinstance(result, dict) or str((result.get("user") or {}).get("id")) != uid:
            raise web.HTTPServiceUnavailable(text="Your server role could not be checked. Try again.")
        return result
    try:
        return await member_roles(request, WARRIORS_UNITED_GUILD_ID, uid, fetch)
    except web.HTTPNotFound:
        raise CardAccessError("Join the Warriors United server to open Clash of Cards.") from None
    except (web.HTTPException, TimeoutError) as exc:
        raise web.HTTPServiceUnavailable(text="Your server role could not be checked. Try again.") from exc


async def _require(request, db):
    from .app import _require as require_session
    actor = require_session(request)
    row = await CardEventSettings(db).read()
    if row.get("enabled") is not True:
        raise CardAccessError("Clash of Cards has ended.")
    uid = actor["user_id"]
    roles = () if uid in OWNER_IDS else await _roles(request, uid)
    access.require_event_access(row, uid, owner_ids=OWNER_IDS, role_ids=roles)
    return actor


async def _accounts(request, uid, family=None):
    provider = request.app["providers"]
    rows = await access.load_accounts(uid, provider.player,
                                      resolver=request.app.get("card_event_link_resolver"))
    return access.account_membership(rows, family) if family is not None else rows


async def _owned(request, db):
    actor = await _require(request, db)
    family = await access.family_clans(db)
    accounts = await _accounts(request, actor["user_id"])
    account = access.owned_account(access.account_membership(accounts, family), request.match_info["tag"])
    return actor, account, family, [row["tag"] for row in accounts]


async def _membership(request, family):
    cache = request.app["card_event_membership_cache"]
    tags = tuple(sorted(family))
    async with cache["lock"]:
        now = _membership_clock()
        if cache.get("tags") == tags and now < cache.get("until", 0):
            return cache["members"].copy()
        cache.pop("members", None)
        cache["until"] = 0
        members = await access.current_membership(family, request.app["providers"].clan_roster)
        cache.update(tags=tags, until=now + 30, members=members)
        return members.copy()


def _public(row, family, *, account=None):
    value = {key: row.get(key) for key in (
        "season", "tag", "player_name", "clan_tag", "discord_id", "groups",
        "visible", "visibility_revision", "updated_at",
    )}
    if account is not None:
        value.update(player_name=account["name"], clan_tag=account["clan_tag"])
    value["clan_name"] = family.get(value["clan_tag"])
    value["summaries"] = [card_season.group_summary(row, group["id"]) for group in card_season.GROUPS]
    return value


@adapted
async def availability(request):
    from .app import _require as require_session
    _query(request)
    actor = require_session(request)
    owner = actor["user_id"] in OWNER_IDS
    async with mongo(request) as db:
        row = await CardEventSettings(db).read()
    result = {"enabled": row.get("enabled") is True, "can_open": False,
              "is_owner": owner, "season": card_season.SEASON}
    if owner:
        result["settings"] = _settings(row)
    if not result["enabled"]:
        return response(result)
    roles = () if owner else await _roles(request, actor["user_id"])
    try:
        access.require_event_access(row, actor["user_id"], owner_ids=OWNER_IDS, role_ids=roles)
    except CardAccessError as exc:
        result["reason"] = str(exc)
        options = await _role_options(request)
        role_name = next((option["name"] for option in options if option["id"] == str(row.get("role_id"))), None)
        if role_name:
            result["role_name"] = role_name
            result["reason"] = f"The {role_name} role is required to open Clash of Cards."
    else:
        result["can_open"] = True
    return response(result)


@adapted
async def settings(request):
    from .app import _require as require_session
    _query(request)
    actor = require_session(request, "owner")
    async with mongo(request) as db:
        owner = CardEventSettings(db)
        if request.method == "GET":
            return response(_settings(await owner.read()))
        body = await _json(request, {"revision", "enabled", "role_id"})
        if body["role_id"] not in (None, ""):
            options = await _role_options(request)
            if str(body["role_id"]) not in {row["id"] for row in options}:
                raise web.HTTPBadRequest(text="Select an available WU family member role.")
        saved = await owner.configure(body["revision"], body["enabled"], body["role_id"], actor["user_id"])
    return response(_settings(saved))


async def _role_options(request):
    rows = await discord(request, "GET", f"/guilds/{WARRIORS_UNITED_GUILD_ID}/roles")
    if not isinstance(rows, list):
        raise web.HTTPServiceUnavailable(text="Server roles could not be checked. Try again.")
    if any(not isinstance(row, dict) or not str(row.get("id", "")).isdigit()
           or not isinstance(row.get("name"), str) for row in rows):
        raise web.HTTPServiceUnavailable(text="Server roles could not be checked. Try again.")
    options = [{"id": str(row["id"]), "name": str(row["name"])} for row in rows
               if isinstance(row, dict) and row.get("id") and isinstance(row.get("name"), str)
               and str(row["id"]) != str(WARRIORS_UNITED_GUILD_ID) and not row.get("managed")]
    return sorted(options, key=lambda row: (row["name"].casefold(), row["id"]))


@adapted
async def roles(request):
    from .app import _require as require_session
    _query(request)
    require_session(request, "owner")
    return response({"roles": await _role_options(request)})


@adapted
async def mine(request):
    _query(request)
    async with mongo(request) as db:
        actor = await _require(request, db)
        family = await access.family_clans(db)
        accounts = await _accounts(request, actor["user_id"], family)
        store = CardCollections(db)
        rows = await asyncio.gather(*(store.read(account["tag"]) for account in accounts))
        await _require(request, db)
    return response({"season": card_season.SEASON, "groups": card_season.GROUPS,
                     "accounts": accounts,
                     "accounts_incomplete": bool(accounts.failed_tags or accounts.source_failed),
                     "collections": [
                         _public(row, family, account=account) for row, account in zip(rows, accounts)
                     ]})


@adapted
async def save_group(request):
    _query(request)
    body = await _json(request, {"revision", "missing", "spare"})
    async with mongo(request) as db:
        actor, account, family, _owned_tags = await _owned(request, db)
        await _require(request, db)
        row = await CardCollections(db).save_group(
            account["tag"], actor["user_id"], body["revision"], request.match_info["group"],
            body["missing"], body["spare"], player_name=account["name"], clan_tag=account["clan_tag"],
        )
    return response({"collection": _public(row, family, account=account)})


@adapted
async def visibility(request):
    _query(request)
    body = await _json(request, {"revision", "visible"})
    async with mongo(request) as db:
        actor, account, family, _owned_tags = await _owned(request, db)
        await _require(request, db)
        row = await CardCollections(db).set_visible(
            account["tag"], actor["user_id"], body["revision"], body["visible"],
            player_name=account["name"], clan_tag=account["clan_tag"],
        )
    return response({"collection": _public(row, family, account=account)})


@adapted
async def matches(request):
    _query(request, {"offset", "limit"})
    offset, limit = _page(request)
    async with mongo(request) as db:
        actor, account, family, owned_tags = await _owned(request, db)
        access.require_family(account, family)
        membership = await _membership(request, family)
        access.require_family(account, family, membership)
        found = await CardCollections(db).matches(
            account["tag"], family, offset=offset, limit=limit, owned_tags=owned_tags,
            current_membership=membership,
            own_account={"tag": account["tag"], "player_name": account["name"],
                         "clan_tag": account["clan_tag"], "discord_id": actor["user_id"]},
        )
    for kind in ("have", "need"):
        found[kind] = [dict(row, clan_name=family.get(row.get("clan_tag"))) for row in found[kind]]
    return response({**found, "offset": offset, "limit": limit})


@adapted
async def everyone(request):
    _query(request, {"search", "card", "offset", "limit"})
    offset, limit = _page(request)
    search = request.query.get("search", "").strip()
    if len(search) > 100:
        raise web.HTTPBadRequest(text="Enter a shorter search.")
    async with mongo(request) as db:
        await _require(request, db)
        family = await access.family_clans(db)
        members = ()
        if search:
            from .manage_roles import searchable_members, search_text
            needle = search_text(search)
            directory = await searchable_members(request)
            members = [str(row["user"]["id"]) for row in directory if any(
                needle in search_text(value) for value in (
                    row.get("nick"), row["user"].get("global_name"), row["user"].get("username"),
                )
            )]
        membership = await _membership(request, family)
        found = await CardCollections(db).browse(
            family, search=search, card_id=request.query.get("card") or None,
            member_ids=members, offset=offset, limit=limit, current_membership=membership,
        )
    return response({"accounts": [_public(row, family) for row in found["rows"]],
                     "card_results": found["card_results"],
                     "offset": offset, "limit": limit,
                     "has_more": offset + len(found["rows"]) < found["total"]})


@adapted
async def person(request):
    _query(request)
    async with mongo(request) as db:
        await _require(request, db)
        family = await access.family_clans(db)
        membership = await _membership(request, family)
        row = await CardCollections(db).public_account(request.match_info["tag"], family,
                                                       current_membership=membership)
    return response({"collection": _public(row, family)})


def routes():
    return [
        web.get(API + "/access", availability),
        web.get(API + "/settings", settings), web.patch(API + "/settings", settings),
        web.get(API + "/roles", roles), web.get(API + "/me", mine),
        web.patch(API + "/accounts/{tag}/groups/{group}", save_group),
        web.patch(API + "/accounts/{tag}/visibility", visibility),
        web.get(API + "/accounts/{tag}/matches", matches),
        web.get(API + "/everyone", everyone), web.get(API + "/everyone/{tag}", person),
    ]
