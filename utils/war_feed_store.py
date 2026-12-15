"""The persistent owner of war-feed settings, status and permanent board claims."""
from utils.clan_directory import clan_rows, active_clan_query, active_clan_tag
from copy import deepcopy
from datetime import datetime, timedelta, timezone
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
PLANNING_LEASE_SECONDS = 45
_PHASE = {"preparation": 0, "inWar": 1, "warEnded": 2, "final": 2}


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


def board_needs_attention(board):
    """An in-flight/ambiguous or failed receipt remains actionable across boards."""
    return ((board or {}).get("guard", {}).get("phase") == "attempting"
            or any(part.get("state") in ("unconfirmed", "failed", "attention")
                   or (part.get("state") in ("sending", "editing") and part.get("attempted") is not False)
                   for part in (board or {}).get("parts", [])))


def health(config, status, board, now):
    """Use the reminder check identity and liveness rules with feed vocabulary."""
    if not config or not config.get("channel_id"):
        return "not_configured", "Not set up", "Select a war feed channel."
    if not config.get("enabled"):
        return "off", "Off", "War feed is off."
    parts = (board or {}).get("parts", [])
    if board_needs_attention(board):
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
    if any(part.get("state") == "missing" or part.get("attempted") is False for part in parts):
        return "pending", "Awaiting update", "Waiting for the next check to update the board."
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

    async def clan_active(self, clan_tag):
        return await active_clan_tag(self.db, clan_tag)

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

    async def copy_targets(self, *, clan_tag=None):
        clans = await clan_rows(self.db.clans, exact_tag=clan_tag)
        configs = {row["_id"]: row for row in await self.settings.find(
            {"_id": {"$in": [row["tag"] for row in clans]}}).to_list(length=None)}
        return [(row, configs.get(row["tag"])) for row in clans]

    async def family_overview(self, *, clan_tag=None):
        pairs = await self.copy_targets(clan_tag=clan_tag)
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

    async def record_status(self, tag, *, settings_updated_at=None, settings_version=None,
                            observation_sequence=None, **values):
        identity = settings_identity(settings_updated_at, settings_version)
        for _ in range(8):
            before = await self.status.find_one({"_id": tag})
            latest_sequence = (before or {}).get("scan_sequence")
            # The counter advances before provider I/O, including quiet scans
            # whose unchanged liveness result is throttled. Never let a late
            # older observation overwrite a newer failure or ambiguity.
            if latest_sequence is not None and observation_sequence != latest_sequence:
                return False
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
            query = {"_id": tag, "revision": before.get("revision") if before else {"$exists": False},
                     "scan_sequence": before["scan_sequence"] if before and "scan_sequence" in before else {"$exists": False}}
            row = {**values, "settings_updated_at": identity[0], "settings_version": identity[1]}
            if observation_sequence is not None:
                row["checked_sequence"] = observation_sequence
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

    async def next_scan(self, tag):
        """Order observations before provider I/O, including independent workers."""
        for _ in range(8):
            try:
                row = await self.status.find_one_and_update(
                    {"_id": tag}, {"$inc": {"scan_sequence": 1}}, upsert=True,
                    return_document=pymongo.ReturnDocument.AFTER)
            except DuplicateKeyError:
                continue
            return row["scan_sequence"]
        raise RuntimeError("Could not order the war feed scan.")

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

    @staticmethod
    def _guard_matches(board, token, *, phase=None):
        guard = board.get("guard") or {}
        return guard.get("token") == token and (phase is None or guard.get("phase") == phase)

    @staticmethod
    def _abort_part(board, index, token):
        """Revert only a claim whose transport was durably never started."""
        if index >= len(board["parts"]):
            return False
        part = board["parts"][index]
        if part.get("token") != token or part.get("attempted") is not False:
            return False
        kind = part.get("kind")
        if kind == "create" and index == len(board["parts"]) - 1:
            board["parts"].pop()
        elif kind in ("edit", "replacement"):
            part["state"] = "missing" if kind == "replacement" else "sent"
            for field in ("pending_hash", "token", "attempted", "kind", "guard"):
                part.pop(field, None)
        else:
            return False
        board["message_ids"] = [part["message_id"] for part in board["parts"]]
        return True

    @classmethod
    def _abort_planning(cls, board, guard):
        for index in reversed(range(len(board["parts"]))):
            part = board["parts"][index]
            if part.get("guard") == guard:
                cls._abort_part(board, index, part.get("token"))

    async def acquire_guard(self, key, snapshot, sequence, *, now=None):
        """Fence a complete publication; never expire an in-flight Discord call."""
        now = timestamp(now) or datetime.now(timezone.utc)
        token = uuid4().hex
        phase = _PHASE[snapshot["state"]]
        order = max((attack["order"] for attack in snapshot["attacks"]), default=0)
        def change(board):
            if (board["state"] == "final" or sequence <= board.get("observed_sequence", 0)
                    or phase < board.get("observed_phase", _PHASE[board["state"]])
                    or order < max(board["last_order"], board.get("observed_order", 0))):
                return None
            old = board.get("guard")
            if old:
                if old["phase"] != "planning" or timestamp(old["until"]) > now:
                    return None
                self._abort_planning(board, old["token"])
            board.update(observed_sequence=sequence, observed_phase=phase, observed_order=order,
                         guard={"token": token, "phase": "planning", "sequence": sequence,
                                "until": now + timedelta(seconds=PLANNING_LEASE_SECONDS)})
            return token
        return await self._change(key, change)

    async def release_guard(self, key, guard):
        def change(board):
            if not self._guard_matches(board, guard, phase="planning"):
                return None
            self._abort_planning(board, guard)
            board.pop("guard", None)
            return True
        return await self._change(key, change)

    async def abort_part(self, key, index, token, *, guard):
        def change(board):
            if not self._guard_matches(board, guard, phase="planning"):
                return None
            return True if self._abort_part(board, index, token) else None
        return await self._change(key, change)

    async def abort_admission(self, key, index, token, *, guard):
        """Caller knows REST was never invoked, even if attempt-write ack failed."""
        def change(board):
            if not self._guard_matches(board, guard) or index >= len(board["parts"]):
                return None
            part = board["parts"][index]
            if part.get("token") != token:
                return None
            if board["guard"]["phase"] == "attempting":
                if part.get("attempted") is not True:
                    return None
                if part.get("kind") == "replacement":
                    part["reposts"] -= 1
                part["attempted"] = False
                board["guard"]["phase"] = "planning"
            return True if self._abort_part(board, index, token) else None
        return await self._change(key, change)

    async def begin_attempt(self, key, index, token, *, guard):
        """Last durable boundary before REST; a crash beyond here is ambiguous."""
        def change(board):
            if not self._guard_matches(board, guard, phase="planning"):
                return None
            part = board["parts"][index]
            if part.get("token") != token or part.get("attempted") is not False:
                return None
            part["attempted"] = True
            if part["kind"] == "replacement":
                part["reposts"] = part.get("reposts", 0) + 1
            board["guard"]["phase"] = "attempting"
            return True
        return await self._change(key, change)

    async def claim_part(self, key, index, digest, *, guard):
        token = uuid4().hex
        def change(board):
            parts = board["parts"]
            if (not self._guard_matches(board, guard, phase="planning")
                    or board["state"] == "final" or index != len(parts)
                    or any(part["state"] != "sent" for part in parts)):
                return None
            parts.append({"state": "sending", "hash": digest, "token": token,
                          "message_id": None, "reposts": 0, "attempted": False,
                          "kind": "create", "guard": guard})
            return {"token": token}
        return await self._change(key, change)

    async def claim_edit(self, key, index, digest, *, guard):
        token = uuid4().hex
        def change(board):
            if (not self._guard_matches(board, guard, phase="planning")
                    or board["state"] == "final" or index >= len(board["parts"])):
                return None
            part = board["parts"][index]
            if part["state"] != "sent" or part["hash"] == digest:
                return None
            part.update(state="editing", token=token, pending_hash=digest,
                        attempted=False, kind="edit", guard=guard)
            return {"token": token, "message_id": part["message_id"]}
        return await self._change(key, change)

    async def claim_replacement(self, key, index, token, digest, *, guard):
        """Replace a confirmed missing message once; no attempt, no allowance used."""
        next_token = uuid4().hex
        def change(board):
            if not self._guard_matches(board, guard):
                return None
            part = board["parts"][index]
            missing = part["state"] == "missing" and token is None
            confirmed_404 = part.get("token") == token and part["state"] == "editing" and part.get("attempted")
            if not (missing or confirmed_404):
                return None
            board["guard"].update(phase="planning", until=datetime.now(timezone.utc) + timedelta(seconds=PLANNING_LEASE_SECONDS))
            if part.get("reposts", 0) >= 1:
                part["state"] = "attention"
                return {"blocked": True}
            part.update(state="sending", token=next_token, pending_hash=digest,
                        attempted=False, kind="replacement", guard=guard)
            return {"token": next_token, "reposts": part.get("reposts", 0) + 1}
        return await self._change(key, change)

    async def finish_part(self, key, index, token, *, guard, state, digest=None, message_id=None):
        assert state in ("sent", "unconfirmed", "failed", "attention")
        def change(board):
            if not self._guard_matches(board, guard, phase="attempting") or index >= len(board["parts"]):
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
            board["guard"].update(phase="planning", until=datetime.now(timezone.utc) + timedelta(seconds=PLANNING_LEASE_SECONDS))
            return True
        return await self._change(key, change)

    async def finish_scan(self, key, snapshot, hashes, *, guard):
        def change(board):
            if not self._guard_matches(board, guard, phase="planning") or board["state"] == "final":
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
