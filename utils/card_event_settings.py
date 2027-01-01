"""Revisioned event switch shared by Discord and dashboard adapters."""
from __future__ import annotations

from numbers import Integral
import time

import pymongo
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils.constants import WARRIORS_UNITED_GUILD_ID

TIMEOUT_SECONDS = 8


class CardConflict(ValueError):
    """Another request changed the saved cards or event settings."""


class CardAccessError(ValueError):
    """The event or selected identity cannot be accessed."""


def revision(value) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 0:
        raise ValueError("A valid revision is required.")
    return int(value)


def discord_id(value) -> str:
    if isinstance(value, bool):
        raise ValueError("Invalid Discord identity.")
    text = str(value)
    if not text.isascii() or not text.isdigit() or not 1 <= len(text) <= 22 or int(text) <= 0:
        raise ValueError("Invalid Discord identity.")
    return text


def require_access(settings: dict, user_id, *, owner_ids=(), role_ids=()) -> None:
    if settings.get("enabled") is not True:
        raise CardAccessError("Clash of Cards has ended.")
    uid = discord_id(user_id)
    if uid in {str(item) for item in owner_ids}:
        return
    role = settings.get("role_id")
    if role is None or str(role) not in {str(item) for item in role_ids}:
        raise CardAccessError("Clash of Cards is available to WU family members.")


class CardEventSettings:
    def __init__(self, mongo, guild_id=WARRIORS_UNITED_GUILD_ID):
        self.guild_id = int(discord_id(guild_id))
        if self.guild_id != WARRIORS_UNITED_GUILD_ID:
            raise CardAccessError("Clash of Cards is available in Warriors United.")
        self.collection = mongo.bot_config
        if hasattr(self.collection, "with_options"):
            self.collection = self.collection.with_options(write_concern=WriteConcern(w="majority", j=True))
        self.key = f"card-event:{self.guild_id}"

    def empty(self):
        return {"_id": self.key, "kind": "card_event", "guild_id": self.guild_id,
                "revision": 0, "enabled": False, "role_id": None}

    async def read(self):
        with pymongo.timeout(TIMEOUT_SECONDS):
            row = await self.collection.find_one({"_id": self.key})
        if row is None:
            return self.empty()
        if row.get("kind") != "card_event" or row.get("guild_id") != self.guild_id:
            raise CardAccessError("Clash of Cards settings are unavailable. Try again.")
        return row

    async def configure(self, expected_revision, enabled, role_id, actor_id):
        expected_revision = revision(expected_revision)
        actor_id = discord_id(actor_id)
        if type(enabled) is not bool:
            raise ValueError("Select whether Clash of Cards is shown.")
        role_id = discord_id(role_id) if role_id not in (None, "") else None
        if enabled and role_id is None:
            raise ValueError("Select the WU family member role first.")
        before = await self.read()
        if revision(before.get("revision")) != expected_revision:
            raise CardConflict("Event settings changed. Refresh and try again.")
        changes = {"enabled": enabled, "role_id": role_id, "updated_by": actor_id, "updated_at": int(time.time())}
        with pymongo.timeout(TIMEOUT_SECONDS):
            if expected_revision == 0:
                try:
                    row = {**self.empty(), **changes, "revision": 1}
                    await self.collection.insert_one(row)
                    return row
                except DuplicateKeyError:
                    raise CardConflict("Event settings changed. Refresh and try again.") from None
            result = await self.collection.update_one(
                {"_id": self.key, "kind": "card_event", "guild_id": self.guild_id, "revision": expected_revision},
                {"$set": changes, "$inc": {"revision": 1}},
            )
        if not result.matched_count:
            raise CardConflict("Event settings changed. Refresh and try again.")
        return {**before, **changes, "revision": expected_revision + 1}
