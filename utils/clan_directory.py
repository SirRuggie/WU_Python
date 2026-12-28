"""Shared eligibility for current clan lists; history and membership are separate."""
from copy import deepcopy

import pymongo

from utils.clash_tags import normalize

AWAITING = "Awaiting"


def active_clan_query(extra=None):
    """Compose filters without allowing a caller to weaken active eligibility."""
    required = {"type": {"$ne": AWAITING}, "archived": {"$ne": True}, "removed": {"$ne": True}}
    if not extra:
        return required
    extra = deepcopy(extra)
    # Preserve simple native queries when the caller already narrows eligibility.
    compatible = all(key not in required or value == required[key] or
                     key == "type" and isinstance(value, str) and value != AWAITING
                     for key, value in extra.items())
    if compatible:
        return {**required, **extra}
    return {"$and": [required, extra]}


def is_active_clan(doc):
    return isinstance(doc, dict) and doc.get("type") != AWAITING and not doc.get("archived") and not doc.get("removed")


async def active_directory(provider, *, strict=False):
    """Filter public family membership data for current choice lists."""
    result = await provider.family_clans(strict=True) if strict else await provider.family_clans()
    return {**result, "clans": [row for row in result.get("clans", []) if is_active_clan(row)]}


async def active_clan_tag(db, clan_tag):
    """Fresh exact-tag eligibility read at a scheduled cycle boundary."""
    clan_tag = normalize(clan_tag)
    if not clan_tag:
        return False
    row = await db.clans.find_one({"tag": clan_tag})
    if row is None:
        row = await db.clans.find_one({"tag": clan_tag[1:]})
    return is_active_clan(row)


async def lazy_cwl_host_tag(db, clan_tag):
    """Allow a Lazy host unless a kept Family clans row excludes it."""
    clan_tag = normalize(clan_tag)
    if not clan_tag:
        return False
    row = await db.clans.find_one({"tag": clan_tag})
    if row is None:
        row = await db.clans.find_one({"tag": clan_tag[1:]})
    return row is None or is_active_clan(row)


async def awaiting_clan_tags(mongo):
    """Read kept tags excluded from inferred departures."""
    # Awaiting allowlist: preserve paused activity and history boundaries.
    with pymongo.timeout(30):
        rows = await mongo.clans.find(
            {"type": AWAITING, "archived": {"$ne": True}, "removed": {"$ne": True}},
            {"tag": 1, "type": 1},
        ).to_list(length=None)
    return frozenset(
        normalize(row["tag"])
        for row in rows
        if row.get("type") == AWAITING and isinstance(row.get("tag"), str) and row["tag"].strip()
    )


async def clan_rows(collection, *, exact_tag=None, extra=None):
    """Exact selected-clan history/editor reads retain kept identities."""
    if exact_tag is not None:
        row = await collection.find_one({"tag": exact_tag})
        return [row] if row else []
    return await collection.find(active_clan_query(extra)).sort("name", 1).to_list(length=None)
