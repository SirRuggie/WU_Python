"""One bounded Mongo owner for January card groups and durable Ask records."""
from __future__ import annotations

from copy import deepcopy
import re
import time
from uuid import uuid4

import pymongo
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils import card_season
from utils.card_event_settings import CardAccessError, CardConflict, discord_id, revision
from utils.clash_tags import normalize

TIMEOUT_SECONDS = 8
ASK_SECONDS = 24 * 60 * 60
MAX_ASKS = 10


def player_tag(value) -> str:
    tag = normalize(value)
    if not re.fullmatch(r"#[0289PYLQGRJCUV]{3,15}", tag):
        raise ValueError("Select a valid player account.")
    return tag


def metadata(actor_id, player_name, clan_tag):
    if not isinstance(player_name, str) or not player_name.strip() or len(player_name) > 100:
        raise ValueError("The player name is unavailable. Refresh and try again.")
    return {"discord_id": discord_id(actor_id), "player_name": player_name.strip(),
            "clan_tag": player_tag(clan_tag) if clan_tag else None}


def group_revision(row, group_id):
    card_season.card_ids(group_id)
    return revision(row.get("groups", {}).get(group_id, {}).get("revision", 0))


def ask_return_cards(card_id, match):
    """Return suggestions obey the group of the card being requested."""
    group = card_season.CARDS_BY_ID[card_id]["group_id"]
    return [value for value in match["return_cards"]
            if not card_season.TRADE_WITHIN_GROUP_ONLY
            or card_season.CARDS_BY_ID[value]["group_id"] == group]


class CardCollections:
    """Constructing or reading this store creates no collection or index."""
    def __init__(self, mongo, *, season=card_season.SEASON):
        if season != card_season.SEASON:
            raise ValueError("Unsupported card season.")
        self.season = season
        self.collection = mongo.card_collections
        if hasattr(self.collection, "with_options"):
            self.collection = self.collection.with_options(write_concern=WriteConcern(w="majority", j=True))

    def empty(self, tag):
        tag = player_tag(tag)
        return {"_id": f"{self.season}:{tag}", "season": self.season, "tag": tag,
                "player_name": "", "clan_tag": None, "discord_id": None,
                "groups": {}, "visible": True, "visibility_revision": 0,
                "updated_at": None, "asks": []}

    async def read(self, tag):
        empty = self.empty(tag)
        with pymongo.timeout(TIMEOUT_SECONDS):
            row = await self.collection.find_one({"_id": empty["_id"], "season": self.season})
        return row or empty

    async def save_group(self, tag, actor_id, expected_revision, group_id, missing, spare, *, player_name, clan_tag):
        expected_revision = revision(expected_revision)
        missing = card_season.checked_cards(group_id, missing)
        spare = card_season.checked_cards(group_id, spare)
        if set(missing) & set(spare):
            raise ValueError("A card cannot be both missing and spare.")
        before = await self.read(tag)
        if group_revision(before, group_id) != expected_revision:
            raise CardConflict("These cards changed somewhere else.")
        at = int(time.time())
        group = {"missing": missing, "spare": spare, "revision": expected_revision + 1, "saved_at": at}
        changes = {**metadata(actor_id, player_name, clan_tag), "updated_at": at, f"groups.{group_id}": group}
        with pymongo.timeout(TIMEOUT_SECONDS):
            if before["discord_id"] is None:
                row = {**before, **metadata(actor_id, player_name, clan_tag), "updated_at": at, "groups": {group_id: group}}
                try:
                    await self.collection.insert_one(row)
                except DuplicateKeyError:
                    raise CardConflict("These cards changed somewhere else.") from None
                return await self.read(tag)
            query = {"_id": before["_id"], "season": self.season,
                     f"groups.{group_id}.revision": expected_revision if expected_revision else {"$exists": False}}
            result = await self.collection.find_one_and_update(query, {"$set": changes}, return_document=ReturnDocument.AFTER)
        if result is None:
            raise CardConflict("These cards changed somewhere else.")
        return result

    async def set_visible(self, tag, actor_id, expected_revision, visible, *, player_name, clan_tag):
        expected_revision = revision(expected_revision)
        if type(visible) is not bool:
            raise ValueError("Select whether to show your cards.")
        before = await self.read(tag)
        if revision(before.get("visibility_revision", 0)) != expected_revision:
            raise CardConflict("Visibility changed somewhere else. Refresh and try again.")
        changes = {**metadata(actor_id, player_name, clan_tag), "visible": visible,
                   "visibility_revision": expected_revision + 1, "updated_at": int(time.time())}
        with pymongo.timeout(TIMEOUT_SECONDS):
            if before["discord_id"] is None:
                row = {**before, **changes}
                try:
                    await self.collection.insert_one(row)
                except DuplicateKeyError:
                    raise CardConflict("Visibility changed somewhere else. Refresh and try again.") from None
                return await self.read(tag)
            result = await self.collection.find_one_and_update(
                {"_id": before["_id"], "season": self.season,
                 "$or": [{"visibility_revision": expected_revision}, {"visibility_revision": {"$exists": False}}] if expected_revision == 0 else [{"visibility_revision": expected_revision}]},
                {"$set": changes}, return_document=ReturnDocument.AFTER,
            )
        if result is None:
            raise CardConflict("Visibility changed somewhere else. Refresh and try again.")
        return result

    async def _visible_rows(self, family_tags, current_membership=None):
        family = {player_tag(tag) for tag in family_tags}
        if not family:
            return []
        with pymongo.timeout(TIMEOUT_SECONDS):
            rows = await self.collection.find(
                {"_id": {"$gte": f"{self.season}:", "$lt": f"{self.season};"}},
                {"asks": 0},
            ).sort([("_id", 1)]).to_list(length=5000)
        if current_membership is not None:
            rows = [dict(row, clan_tag=current_membership.get(row["tag"])) for row in rows]
        return [row for row in rows if row.get("visible") is True and row.get("clan_tag") in family]

    async def matches(self, tag, family_tags, *, offset=0, limit=50, own_account=None, owned_tags=(), current_membership=None):
        """Match saved card states using caller-verified current identity metadata."""
        offset, limit = revision(offset), min(max(revision(limit), 1), 100)
        own = await self.read(tag)
        if own_account is not None:
            if player_tag(own_account.get("tag")) != own["tag"]:
                raise CardAccessError("Select one of your linked accounts.")
            own = {**own, **metadata(own_account.get("discord_id"), own_account.get("player_name"),
                                    own_account.get("clan_tag"))}
        if current_membership is not None:
            own = dict(own, clan_tag=current_membership.get(own["tag"]))
        family_tags = tuple(family_tags)
        excluded = {player_tag(value) for value in owned_tags}
        rows = [row for row in await self._visible_rows(family_tags, current_membership) if row["tag"] not in excluded]
        found = card_season.find_matches(own, rows, family_tags, limit=5000)
        return {"have": found["have"][offset:offset + limit], "need": found["need"][offset:offset + limit],
                "have_total": len(found["have"]), "need_total": len(found["need"]), "offset": offset, "limit": limit}

    async def browse(self, family_tags, *, search="", card_id=None, member_ids=(), offset=0, limit=50, current_membership=None):
        if not isinstance(search, str) or len(search) > 100:
            raise ValueError("Enter a shorter search.")
        if card_id is not None and card_id not in card_season.CARDS_BY_ID:
            raise ValueError("Select a valid card.")
        offset, limit = revision(offset), min(max(revision(limit), 1), 100)
        rows = await self._visible_rows(family_tags, current_membership)
        needle = search.strip().casefold()
        member_ids = {str(value) for value in member_ids}
        result = []
        for row in rows:
            if not row.get("groups"):
                continue
            entered = card_season.entered_cards(row, "missing") | card_season.entered_cards(row, "spare")
            if card_id is not None and card_id not in entered:
                continue
            names = [str(row.get("player_name") or ""), str(row.get("tag") or "")]
            names.extend(card_season.CARDS_BY_ID[item]["name"] for item in entered)
            if needle and str(row.get("discord_id")) not in member_ids and not any(needle in name.casefold() for name in names):
                continue
            result.append({key: deepcopy(value) for key, value in row.items() if key not in {"asks", "_id"}})
        result.sort(key=lambda row: (str(row.get("player_name") or "").casefold(), row["tag"]))
        card_results = []
        if needle:
            for card in card_season.CARDS_BY_ID.values():
                if needle not in card["name"].casefold():
                    continue
                card_results.append({
                    "card": dict(card),
                    "have_spare": sum(card["id"] in card_season.entered_cards(row, "spare") for row in rows),
                    "need": sum(card["id"] in card_season.entered_cards(row, "missing") for row in rows),
                })
        return {"rows": result[offset:offset + limit], "total": len(result), "offset": offset, "limit": limit,
                "card_results": card_results[:20]}

    async def public_account(self, tag, family_tags, *, current_membership=None):
        row = await self.read(tag)
        family = {player_tag(item) for item in family_tags}
        if current_membership is not None:
            row = dict(row, clan_tag=current_membership.get(row["tag"]))
        if row.get("visible") is not True or row.get("clan_tag") not in family or not row.get("groups"):
            raise CardAccessError("This member's cards are unavailable.")
        return {key: deepcopy(value) for key, value in row.items() if key not in {"asks", "_id"}}

    async def record_ask(self, tag, actor_id, holder_tag, card_id, family_tags, *, now=None, own_account=None, current_membership=None):
        """Atomically record one send attempt; group revisions stay independent."""
        actor_id = discord_id(actor_id)
        family_tags = tuple(family_tags)
        at = int(time.time()) if now is None else int(now)
        for _ in range(3):
            before = await self.read(tag)
            own = before
            if own_account is not None:
                if player_tag(own_account.get("tag")) != before["tag"] or str(own_account.get("discord_id")) != actor_id:
                    raise CardAccessError("Select one of your linked accounts.")
                own = {**before, **metadata(actor_id, own_account.get("player_name"), own_account.get("clan_tag"))}
            elif str(before.get("discord_id")) != actor_id:
                raise CardAccessError("Refresh your account before asking.")
            if current_membership is not None:
                own = dict(own, clan_tag=current_membership.get(own["tag"]))
            holder = await self.public_account(holder_tag, family_tags, current_membership=current_membership)
            pair = card_season.find_matches(own, [holder], family_tags)["have"]
            if not pair or card_id not in pair[0]["wanted"]:
                raise CardConflict("The cards changed. Find trades again.")
            recent = [item for item in before.get("asks", []) if isinstance(item, dict) and item.get("at", 0) > at - ASK_SECONDS]
            if any(item.get("holder_tag") == holder["tag"] and item.get("card_id") == card_id for item in recent):
                raise CardConflict("You already asked for this card in the last 24 hours.")
            if len(recent) >= MAX_ASKS:
                raise CardConflict("You can send at most 10 card asks in 24 hours.")
            record = {"token": uuid4().hex, "holder_tag": holder["tag"], "card_id": card_id, "at": at}
            with pymongo.timeout(TIMEOUT_SECONDS):
                result = await self.collection.update_one(
                    {"_id": before["_id"], "season": self.season, "discord_id": before.get("discord_id"),
                     "asks": before.get("asks", [])},
                    {"$set": {"asks": recent + [record], **({key: own[key] for key in ("discord_id", "player_name", "clan_tag")} if own_account is not None else {})}},
                )
            if result.matched_count:
                return {"ask": record, "holder": holder, "return_cards": ask_return_cards(card_id, pair[0])}
        raise CardConflict("Your asks changed. Try again.")

    async def clear_refused_ask(self, tag, actor_id, token):
        """Only a definitive Discord refusal clears its exact attempt marker."""
        tag, actor_id = player_tag(tag), discord_id(actor_id)
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
            raise ValueError("Invalid Ask receipt.")
        with pymongo.timeout(TIMEOUT_SECONDS):
            result = await self.collection.update_one(
                {"_id": self.empty(tag)["_id"], "season": self.season, "discord_id": actor_id},
                {"$pull": {"asks": {"token": token}}},
            )
        return bool(result.matched_count)
