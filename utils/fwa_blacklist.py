# utils/fwa_blacklist.py
"""Ongoing list of opponent clans blacklisted from FWA wars.

Staff-maintained: ChocolateClash is Cloudflare-blocked with no API (see
docs/fwa-sites-access.md style notes), so there is no automated way to detect
"this opponent is a known blacklisted clan" - entries only get in when staff
pick "Blacklisted" in /fwa war-plans (which records the opponent CoC returns
for the current war) or add one by hand in /manage → FWA → Blacklist.

Documents are keyed by the sanitized tag (no '#', uppercase - see
utils.fwa_points_parser.sanitize_tag) and stored in mongo.fwa_blacklist:

    {
        "_id": "ABC123",
        "name": "Some Clan",
        "added_at": "2026-09-08T12:00:00+00:00",   # ISO, set once, never overwritten
        "added_by_id": 123456789012345678,
        "added_by_name": "SomeStaffer",
        "source": "war-plans" | "manual",           # set once, never overwritten
        "last_seen_clan_tag": "ABCDE",                # our clan tag, most recent sighting
        "last_war_end_time": "2026-09-08T20:00:00",   # ISO, most recent sighting
    }
"""

from datetime import datetime, timezone
from typing import Iterable, Optional

from utils.fwa_points_parser import sanitize_tag


async def add_blacklisted(
    mongo,
    tag: str,
    name: str,
    added_by_id,
    added_by_name: str,
    source: str,
    our_clan_tag: Optional[str] = None,
    war_end_time: Optional[str] = None,
) -> Optional[str]:
    """Add (or refresh) a blacklist entry. Returns the sanitized tag, or None
    if `tag` is invalid.

    On an existing entry, `added_at`/`added_by_id`/`added_by_name`/`source`
    are left untouched (set only on first insert via $setOnInsert) while
    `name` and the last-seen fields are always refreshed to the latest
    sighting.
    """
    t = sanitize_tag(tag)
    if not t:
        return None

    now = datetime.now(timezone.utc).isoformat()
    await mongo.fwa_blacklist.update_one(
        {"_id": t},
        {
            "$set": {
                "name": name,
                "last_seen_clan_tag": our_clan_tag,
                "last_war_end_time": war_end_time,
            },
            "$setOnInsert": {
                "added_at": now,
                "added_by_id": added_by_id,
                "added_by_name": added_by_name,
                "source": source,
            },
        },
        upsert=True,
    )
    return t


async def add_scanned_blacklisted(
    mongo,
    tag: str,
    name: str,
    classification: str,
    imported_from: str,
    retrieved_at: str,
) -> bool:
    """Insert one complete scan entry, preserving any concurrently existing row."""
    sanitized = sanitize_tag(tag)
    if not sanitized:
        return False
    result = await mongo.fwa_blacklist.update_one(
        {"_id": sanitized},
        {
            "$setOnInsert": {
                "name": name,
                "last_seen_clan_tag": None,
                "last_war_end_time": None,
                "added_at": datetime.now(timezone.utc).isoformat(),
                "added_by_id": 0,
                "added_by_name": "clanlist-scan",
                "source": "clanlist-scan",
                "classification": classification,
                "imported_from": imported_from,
                "retrieved_at": retrieved_at,
            }
        },
        upsert=True,
    )
    return result.upserted_id is not None


_UNSET = object()


async def remove_blacklisted(mongo, tag: str, *, expected_added_at=_UNSET) -> bool:
    """Remove an entry, optionally only if its original insertion still matches."""
    t = sanitize_tag(tag)
    if not t:
        return False
    query = {"_id": t}
    if expected_added_at is not _UNSET:
        query["added_at"] = expected_added_at
    result = await mongo.fwa_blacklist.delete_one(query)
    return bool(getattr(result, "deleted_count", 0))


async def is_blacklisted(mongo, tag: str) -> bool:
    t = sanitize_tag(tag)
    if not t:
        return False
    doc = await mongo.fwa_blacklist.find_one({"_id": t})
    return doc is not None


async def auto_post_policy(mongo, tag: str) -> tuple[bool, Optional[str]]:
    """Read the bound opponent's current eligibility and any reps-only label.

    A recorded positive verdict still needs a present entry. Read failures
    propagate so delivery can route to the reps without posting a plan.
    """
    t = sanitize_tag(tag)
    if not t:
        return False, None
    doc = await mongo.fwa_blacklist.find_one({"_id": t})
    if doc is None:
        return False, None
    if "classification" not in doc:
        return True, None
    classification = doc["classification"]
    if classification in ("FWA Blacklisted", "Cross-League Blacklisted"):
        return True, None
    return False, classification if isinstance(classification, str) else "Unknown classification"


async def blacklisted_tags(mongo, tags: Iterable[str]) -> set[str]:
    """Which of `tags` (any format) are on the blacklist, as sanitized tags."""
    sanitized = {sanitize_tag(t) for t in tags}
    sanitized.discard("")
    if not sanitized:
        return set()
    docs = await mongo.fwa_blacklist.find(
        {"_id": {"$in": list(sanitized)}}, {"_id": 1}
    ).to_list(length=None)
    return {doc["_id"] for doc in docs}


async def list_blacklisted(mongo) -> list[dict]:
    """Every blacklist entry, sorted by name."""
    return await mongo.fwa_blacklist.find({}).sort("name", 1).to_list(length=None)
