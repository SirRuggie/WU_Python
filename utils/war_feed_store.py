"""The persistent owner of war-feed settings, status and permanent board claims."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import re
from uuid import UUID, uuid4

import pymongo
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils.mongo_routes import collection_from
from utils.war_reminder_health import checked_settings, settings_identity, timestamp
from utils.war_reminders import war_identity

DEFAULTS = {"enabled": False, "channel_id": "", "cwl_channel_id": ""}


class SettingsConflict(Exception):
    """The saved settings changed after the caller read them."""


def settings(row=None):
    return {key: (row or {}).get(key, default) for key, default in DEFAULTS.items()}


def validate(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULTS):
        raise ValueError("Check the war feed settings.")
    if type(value["enabled"]) is not bool:
        raise ValueError("Select whether the war feed is on.")
    for name in ("channel_id", "cwl_channel_id"):
        channel = value[name]
        if not isinstance(channel, str) or (channel and not re.fullmatch(r"[0-9]{15,22}", channel)):
            raise ValueError("Select a Discord channel.")
    if value["enabled"] and not value["channel_id"]:
        raise ValueError("Select a channel before turning the war feed on.")
    return dict(value)


def health(config, status, board, now):
    """Use the reminder check identity and liveness rules with feed vocabulary."""
    if not config or not config.get("channel_id"):
        return "not_configured", "Not set up", "Select a war feed channel."
    if not config.get("enabled"):
        return "off", "Off", "War feed is off."
    if board and any(part.get("state") in ("sending", "editing", "unconfirmed", "failed", "attention")
                     for part in board.get("parts", [])):
        return "attention", "Check board", "A board update was not confirmed. Check the channel."
    status = status or {}
    checked = timestamp(status.get("checked_at"))
    updated = settings_identity(config.get("updated_at"), config.get("version"))[0]
    if checked is None or not checked_settings(config, status) or (updated and checked < updated):
        if updated and 0 <= (now - updated).total_seconds() <= 180:
            return "pending", "Awaiting check", "Waiting for a check of these settings."
        return "attention", "No recent check", "No check has confirmed the current settings."
    if not -60 <= (now - checked).total_seconds() <= 180:
        return "attention", "Check overdue", "The latest check is out of date."
    if status.get("error") == "Maintenance":
        return "maintenance", "Clash maintenance", "War feed continues when maintenance ends."
    if status.get("error"):
        return "attention", "Check failed", status.get("detail") or "Could not update the war board."
    return "tracking", "Monitoring", status.get("detail") or "Monitoring this clan."


def collection(db, name):
    return collection_from(db.bot_config, name, write_concern=WriteConcern(w="majority"))


def board_key(snapshot):
    start = war_identity(snapshot["start"])
    milliseconds = int(start.timestamp() * 1000)
    suffix = ":" + snapshot["war_tag"] if snapshot.get("is_cwl") else ""
    return f'{snapshot["tag"]}:{milliseconds}{suffix}'


class WarFeedStore:
    def __init__(self, db):
        self.db = db
        self.settings = collection(db, "war_feed_settings")
        self.boards = collection(db, "war_feed_boards")
        self.status = collection(db, "war_feed_status")

    async def ensure_indexes(self):
        with pymongo.timeout(30):
            await self.settings.create_index("enabled", name="enabled_war_feed")
            await self.boards.create_index([("clan_tag", 1), ("created_at", -1)], name="clan_board_history")

    async def clan(self, tag):
        return await self.db.clans.find_one({"tag": tag})

    async def clan_exists(self, tag):
        return await self.db.clans.find_one({"tag": tag}, {"_id": 1}) is not None

    async def get_settings(self, tag):
        return await self.settings.find_one({"_id": tag})

    async def enabled_settings(self):
        with pymongo.timeout(30):
            return await self.settings.find({"enabled": True}).to_list(length=None)

    async def save_settings(self, tag, before, values, actor, **_history):
        values = validate(values)
        query = {"_id": tag, "version": before.get("version") if before else {"$exists": False}}
        try:
            result = await self.settings.update_one(
                query, {"$set": {**values, "updated_by": actor,
                                 "updated_at": datetime.now(timezone.utc)}, "$inc": {"version": 1}},
                upsert=before is None)
        except DuplicateKeyError:
            raise SettingsConflict from None
        if not result.matched_count and result.upserted_id is None:
            raise SettingsConflict

    async def copy_targets(self):
        clans = await self.db.clans.find({}).sort("name", 1).to_list(length=None)
        configs = {row["_id"]: row for row in await self.settings.find(
            {"_id": {"$in": [row["tag"] for row in clans]}}).to_list(length=None)}
        return [(row, configs.get(row["tag"])) for row in clans]

    async def family_overview(self):
        pairs = await self.copy_targets()
        tags = [row["tag"] for row, _ in pairs]
        states = {row["_id"]: row for row in await self.status.find(
            {"_id": {"$in": tags}}).to_list(length=None)}
        latest = {}
        # One aggregation, bounded to the current family, without exposing test records.
        cursor = await self.boards.aggregate([
            {"$match": {"clan_tag": {"$in": tags}, "test": {"$ne": True}}},
            {"$sort": {"clan_tag": 1, "created_at": -1}},
            {"$group": {"_id": "$clan_tag", "latest": {"$first": "$$ROOT"}}},
        ], maxTimeMS=10000)
        for row in await cursor.to_list(length=None):
            latest[row["_id"]] = row["latest"]
        return [(row, config, states.get(row["tag"]), latest.get(row["tag"])) for row, config in pairs]

    async def recent_boards(self, tag, limit=15):
        return await self.boards.find({"clan_tag": tag, "test": {"$ne": True}}, {"_id": 0}).sort(
            "created_at", -1).limit(limit).to_list(length=limit)

    async def latest_board(self, tag):
        rows = await self.recent_boards(tag, 1)
        return rows[0] if rows else None

    async def get_status(self, tag):
        return await self.status.find_one({"_id": tag}, {"_id": 0})

    async def record_status(self, tag, *, settings_updated_at=None, settings_version=None, **values):
        identity = settings_identity(settings_updated_at, settings_version)
        for _ in range(8):
            before = await self.status.find_one({"_id": tag})
            old_identity = settings_identity((before or {}).get("settings_updated_at"),
                                             (before or {}).get("settings_version"))
            if before and old_identity[1] is not None:
                if identity[1] is None or identity[1] < old_identity[1]:
                    return False
                if identity[1] == old_identity[1] and old_identity[0] and (
                        identity[0] is None or identity[0] < old_identity[0]):
                    return False
            checked = timestamp(values.get("checked_at"))
            old_checked = timestamp((before or {}).get("checked_at"))
            if identity == old_identity and old_checked and checked and checked < old_checked:
                return False
            content = {key: value for key, value in values.items() if key != "checked_at"}
            if (before and identity == old_identity and old_checked and checked
                    and 0 <= (checked - old_checked).total_seconds() < 120
                    and all((settings_identity(before.get(key), None)[0] == settings_identity(value, None)[0]
                             if isinstance(value, datetime) else before.get(key) == value)
                            for key, value in content.items())):
                return False
            query = {"_id": tag, "revision": before.get("revision") if before else {"$exists": False}}
            row = {**values, "settings_updated_at": identity[0], "settings_version": identity[1]}
            try:
                result = await self.status.update_one(
                    query, {"$set": row, "$inc": {"revision": 1}}, upsert=before is None)
            except DuplicateKeyError:
                continue
            if result.matched_count or result.upserted_id is not None:
                return True
        return False

    async def claim_test(self, request_id, *, clan_tag, channel_id, actor):
        """Permanently claim one explicit sample request, separate from wars."""
        key = "test:" + str(UUID(str(request_id)))
        try:
            await self.boards.insert_one({
                "_id": key, "test": True, "clan_tag": clan_tag,
                "channel_id": str(channel_id), "actor": actor,
                "state": "sending", "message_ids": [],
                "created_at": datetime.now(timezone.utc),
            })
        except DuplicateKeyError:
            return False
        return True

    async def finish_test(self, request_id, *, state="sending", message_ids=None, detail=None):
        """Record progress or terminal receipt; never reopen a finished test."""
        if state not in ("sending", "sent", "unconfirmed", "failed"):
            raise ValueError("Invalid test delivery state.")
        key = "test:" + str(UUID(str(request_id)))
        values = {"state": state, "updated_at": datetime.now(timezone.utc)}
        if message_ids is not None:
            values["message_ids"] = [str(value) for value in message_ids]
        if detail is not None:
            values["detail"] = detail
        result = await self.boards.update_one(
            {"_id": key, "test": True, "state": "sending"}, {"$set": values})
        return bool(result.matched_count)

    async def get_board(self, key):
        return await self.boards.find_one({"_id": key})

    async def ensure_board(self, snapshot, channel_id, opponent):
        key = board_key(snapshot)
        row = {"_id": key, "clan_tag": snapshot["tag"], "war_start": war_identity(snapshot["start"]),
               "war_tag": snapshot.get("war_tag", ""), "channel_id": str(channel_id),
               "round_number": snapshot.get("round_number"), "opponent": opponent,
               "opponent_state": "complete" if opponent is not None else "pending",
               "parts": [], "message_ids": [], "last_order": 0, "state": snapshot["state"],
               "revision": 1, "created_at": datetime.now(timezone.utc)}
        try:
            await self.boards.insert_one(row)
            return row
        except DuplicateKeyError:
            return await self.get_board(key)

    async def claim_opponent(self, key):
        def change(board):
            if board.get("opponent_state") != "pending":
                return None
            board["opponent_state"] = "fetching"
            return True
        return await self._change(key, change)

    async def finish_opponent(self, key, opponent):
        def change(board):
            if board.get("opponent_state") != "fetching":
                return None
            board.update(opponent=opponent, opponent_state="complete")
            return True
        return await self._change(key, change)

    async def _change(self, key, change):
        for _ in range(8):
            row = await self.get_board(key)
            if row is None:
                return None
            updated = deepcopy(row)
            result = change(updated)
            if result is None:
                return None
            updated["revision"] = row["revision"] + 1
            updated["updated_at"] = datetime.now(timezone.utc)
            saved = await self.boards.replace_one({"_id": key, "revision": row["revision"]}, updated)
            if saved.matched_count:
                return result
        return None

    async def claim_part(self, key, index, digest):
        token = uuid4().hex
        def change(board):
            parts = board["parts"]
            if (board["state"] == "final" or index != len(parts)
                    or any(part["state"] != "sent" for part in parts)):
                return None
            parts.append({"state": "sending", "hash": digest, "token": token,
                          "message_id": None, "reposts": 0})
            return {"token": token}
        return await self._change(key, change)

    async def claim_edit(self, key, index, digest):
        token = uuid4().hex
        def change(board):
            if board["state"] == "final" or index >= len(board["parts"]):
                return None
            part = board["parts"][index]
            if part["state"] != "sent" or part["hash"] == digest:
                return None
            part.update(state="editing", token=token, pending_hash=digest)
            return {"token": token, "message_id": part["message_id"]}
        return await self._change(key, change)

    async def claim_replacement(self, key, index, token, digest):
        """Replace one confirmed missing message at most once."""
        next_token = uuid4().hex
        def change(board):
            part = board["parts"][index]
            if part.get("token") != token or part["state"] != "editing":
                return None
            if part.get("reposts", 0) >= 1:
                part["state"] = "attention"
                return {"blocked": True}
            part.update(state="sending", token=next_token, hash=digest,
                        reposts=part.get("reposts", 0) + 1)
            part.pop("pending_hash", None)
            return {"token": next_token, "reposts": part["reposts"]}
        return await self._change(key, change)

    async def finish_part(self, key, index, token, *, state, digest=None, message_id=None):
        assert state in ("sent", "unconfirmed", "failed", "attention")
        def change(board):
            if index >= len(board["parts"]):
                return None
            part = board["parts"][index]
            if part.get("token") != token or part["state"] not in ("sending", "editing"):
                return None
            part.update(state=state)
            if digest is not None:
                part["hash"] = digest
            if message_id is not None:
                part["message_id"] = str(message_id)
            part.pop("pending_hash", None)
            board["message_ids"] = [p["message_id"] for p in board["parts"]]
            return True
        return await self._change(key, change)

    async def finish_scan(self, key, snapshot, hashes):
        def change(board):
            if board["state"] == "final":
                return None
            if len(board["parts"]) != len(hashes) or any(
                    part["state"] != "sent" or part["hash"] != digest
                    for part, digest in zip(board["parts"], hashes)):
                return None
            last_order = max((attack["order"] for attack in snapshot["attacks"]), default=0)
            if last_order < board["last_order"]:
                return None
            board.update(last_order=last_order,
                         state="final" if snapshot["state"] == "warEnded" else snapshot["state"])
            return True
        return await self._change(key, change)

    @staticmethod
    def nonce(key, index, reposts=0):
        return "f" + hashlib.sha256(f"{key}:{index}:{reposts}".encode()).hexdigest()[:23]
