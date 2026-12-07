"""The server-owned Town Hall registry and its read-only bot snapshot.

The migration creates the document. Ordinary saves are revision-checked
replacements and never create a missing registry or modify legacy weight data.
"""

import asyncio
from weakref import WeakValueDictionary
from copy import deepcopy
from datetime import datetime, timezone
import logging
import re

from bson import BSON
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from utils.mongo_routes import collection_from
from utils.ints import strict_int


BASE_CONFLICT_MESSAGE = "This base changed. Refresh and review your edit."
BASE_PATHS = ("war_image", "active_image", "merged.link", "merged.instructions", "merged.upgrade_notes", "non_merged.link", "non_merged.instructions", "non_merged.upgrade_notes")

CONFLICT_MESSAGE = "Town Halls changed. Refresh and review your edit."
MISSING_MESSAGE = "Town Halls not migrated"
_EMOJI = re.compile(r"<a?:[A-Za-z0-9_]{2,32}:[0-9]{15,22}>")
_LEVEL = re.compile(r"[1-9][0-9]?")
_LOG = logging.getLogger(__name__)
_snapshot = None
_snapshot_guild = None


class TownHallsConflict(ValueError):
    """The supplied revision no longer owns the registry document."""


class TownHallsMissing(ValueError):
    """The separately authorized registry migration has not created a row."""


class TownHallRoleOverlap(ValueError):
    """The proposed TH mapping overlaps the separately owned server list."""
    def __init__(self, conflicts):
        super().__init__("This role is already a server role.")
        self.conflicts = deepcopy(conflicts)


class _RoleConfigurationGuard:
    """Serialize related saves within this process, including nested owner calls."""
    def __init__(self):
        self.lock = asyncio.Lock()
        self.task = None
        self.depth = 0

    async def __aenter__(self):
        task = asyncio.current_task()
        if self.task is not task:
            await self.lock.acquire()
            self.task = task
        self.depth += 1
        return self

    async def __aexit__(self, *_args):
        self.depth -= 1
        if not self.depth:
            self.task = None
            self.lock.release()


_role_configuration_guards = WeakValueDictionary()


def role_configuration_guard(guild_id):
    key = _guild_key(guild_id)
    guard = _role_configuration_guards.get(key)
    if guard is None:
        guard = _RoleConfigurationGuard()
        _role_configuration_guards[key] = guard
    return guard


def cross_role_conflicts(town_hall_roles, server_entries):
    by_id = {row['role_id']: row for row in server_entries}
    return [dict(level=int(level), role_id=identifier,
                 server_role_label=by_id[identifier]['label'])
            for level, identifier in sorted(town_hall_roles.items(), key=lambda item: int(item[0]), reverse=True)
            if identifier in by_id]


async def require_separate_roles(mongo, guild_id, roles):
    from utils.server_roles import load as load_server_roles
    conflicts = cross_role_conflicts(roles, (await load_server_roles(mongo, guild_id))['roles'])
    if conflicts:
        raise TownHallRoleOverlap(conflicts)


def _collection(mongo):
    return collection_from(mongo.fwa_data, "town_halls")


def _roles_collection(mongo):
    return collection_from(mongo.fwa_data, "town_hall_roles")


def validate_roles(roles, registry=None):
    """Validate durable mappings; hidden removed levels survive future saves."""
    if not isinstance(roles, dict) or len(roles) > 25:
        raise ValueError("Select at most 25 Town Hall roles.")
    seen = set()
    for level, role in roles.items():
        if not isinstance(level, str) or _LEVEL.fullmatch(level) is None:
            raise ValueError("Use canonical Town Hall level keys.")
        if registry is not None and level not in registry["levels"]:
            raise ValueError("This Town Hall is not in the registry.")
        if not isinstance(role, str) or _guild_key(role) != role or role in seen:
            raise ValueError("Select each valid Discord role only once.")
        seen.add(role)
    return deepcopy(roles)


async def load_roles(mongo, guild_id):
    row = await _roles_collection(mongo).find_one({"_id": _guild_key(guild_id)})
    if row is None:
        return {"schema_version": 1, "revision": 0, "roles": {}, "exists": False}
    if not strict_int(row.get("schema_version")) or row["schema_version"] != 1:
        raise ValueError("Use Town Hall roles schema version 1.")
    _integer(row.get("revision"), 0, 2**63 - 1, "Use a valid roles revision.")
    return {**deepcopy(row), "schema_version": int(row["schema_version"]),
            "revision": int(row["revision"]), "roles": validate_roles(row.get("roles")), "exists": True}


async def role_choices(mongo, guild_id):
    """One joined public reader for panel and Warrior Desk; never exposes hidden levels."""
    doc = await load(mongo, guild_id)
    if doc is None:
        return []
    roles = await load_roles(mongo, guild_id)
    return [{"level": level, "role_id": roles["roles"][str(level)],
             "emoji": emoji_markup(doc, level)}
            for level in levels(doc) if str(level) in roles["roles"]]


async def role_map(mongo, guild_id):
    return {str(item["level"]): int(item["role_id"])
            for item in await role_choices(mongo, guild_id)}


async def proposed_role_changes(mongo, guild_id, registry, current, changes):
    roles = deepcopy(current["roles"])
    for level, role in changes.items():
        if level not in registry["levels"]:
            raise ValueError("This Town Hall is not in the registry.")
        if role in (None, ""):
            roles.pop(level, None)
        else:
            validate_roles({level: role}, registry)
            roles[level] = role
    validate_roles(roles)
    await require_separate_roles(mongo, guild_id, {level: roles[level] for level, value in changes.items() if value not in (None, "")})
    return roles


async def save_roles(mongo, guild_id, changes, user_id, expected_revision):
    """CAS only the roles document; registry and legacy settings remain byte-identical."""
    async with role_configuration_guard(guild_id):
        _integer(expected_revision, 0, 2**63 - 2, "Use a valid roles revision.")
        registry = await load(mongo, guild_id)
        if registry is None:
            raise TownHallsMissing(MISSING_MESSAGE)
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Review the Town Hall roles before saving.")
        current = await load_roles(mongo, guild_id)
        if current["revision"] != expected_revision:
            raise TownHallsConflict(CONFLICT_MESSAGE)
        roles = await proposed_role_changes(mongo, guild_id, registry, current, changes)
        fields = {"schema_version": 1, "revision": expected_revision + 1, "roles": roles,
                  "updated_by": int(user_id), "updated_at": datetime.now(timezone.utc)}
        collection = _roles_collection(mongo)
        if not current["exists"]:
            try:
                await collection.insert_one({"_id": _guild_key(guild_id), **fields})
            except DuplicateKeyError:
                raise TownHallsConflict(CONFLICT_MESSAGE) from None
        else:
            saved = await collection.find_one_and_update(
                {"_id": _guild_key(guild_id), "revision": expected_revision}, {"$set": fields},
                upsert=False, return_document=ReturnDocument.AFTER)
            if saved is None:
                raise TownHallsConflict(CONFLICT_MESSAGE)
        return {**fields, "exists": True}


def _integer(value, low, high, message):
    if not strict_int(value) or not low <= value <= high:
        raise ValueError(message)
    return int(value)


def _level_number(value):
    return _integer(value, 1, 99, "Use a Town Hall level from 1 to 99.")


def _guild_key(value):
    guild = str(value)
    if isinstance(value, bool) or re.fullmatch(r"[1-9][0-9]{0,19}", guild) is None or int(guild) > 2**64 - 1:
        raise ValueError("Use a valid server ID.")
    return guild


def validate(doc):
    """Validate all registry entries together without changing the input."""
    # Version1 remains readable while the separately authorized bases migration
    # upgrades the existing244 registry; new base content requires version2.
    if not isinstance(doc, dict) or not strict_int(doc.get("schema_version")) or doc["schema_version"] not in (1, 2):
        raise ValueError("Use Town Halls registry schema version 1 or 2.")
    if not set(doc) <= {"_id", "schema_version", "revision", "lowest_fwa_town_hall", "levels", "updated_by", "updated_at", "nonbase_revision"}:
        raise ValueError("Unknown Town Halls registry field.")
    _integer(doc.get("revision"), 0, 2**63 - 1, "Use a valid registry revision.")
    if "nonbase_revision" in doc:
        _integer(doc["nonbase_revision"], 0, doc["revision"], "Use a valid Town Hall edit revision.")
    entries = doc.get("levels")
    if not isinstance(entries, dict) or not 1 <= len(entries) <= 30:
        raise ValueError("Keep between 1 and 30 Town Hall levels.")
    lowest = _level_number(doc.get("lowest_fwa_town_hall"))
    previous_max = 0
    ordered = []
    for key, item in entries.items():
        if not isinstance(key, str) or _LEVEL.fullmatch(key) is None:
            raise ValueError("Use canonical Town Hall level keys from 1 to 99.")
        if not isinstance(item, dict) or not set(item) <= {"emoji", "weight", "bases"}:
            raise ValueError("Each Town Hall stores only an emoji, optional weight and bases.")
        if "bases" in item:
            if doc["schema_version"] != 2:
                raise ValueError("Base content requires Town Halls registry schema version 2.")
            _validate_bases(item["bases"])
        emoji = item.get("emoji", "")
        if not isinstance(emoji, str) or (emoji and _EMOJI.fullmatch(emoji) is None):
            raise ValueError("Select a Discord custom emoji or leave it blank.")
        weight = item.get("weight")
        if "weight" in item:
            if not isinstance(weight, dict) or set(weight) != {"min", "max"}:
                raise ValueError("A weight range needs only minimum and maximum weights.")
            low = _integer(weight["min"], 1, 500000, "Use whole weights from 1 to 500,000.")
            high = _integer(weight["max"], 1, 500000, "Use whole weights from 1 to 500,000.")
            if low >= high:
                raise ValueError("Minimum weight must be below maximum weight.")
            ordered.append((int(key), low, high))
    for _level, low, high in sorted(ordered):
        if low <= previous_max:
            raise ValueError("Weight ranges must increase with Town Hall level and must not overlap.")
        previous_max = high
    if str(lowest) not in entries or "weight" not in entries[str(lowest)]:
        raise ValueError("The lowest FWA Town Hall must be a listed level with a weight range.")


def _validate_bases(bases):
    # Reuse the established public URL rule without a module-import cycle.
    from utils.base_bank import https_url
    if not isinstance(bases, dict) or not set(bases) <= {"war_image", "active_image", "merged", "non_merged"}:
        raise ValueError("Use shared base images and Merged or Non-merged fields.")
    for slot in ("war_image", "active_image"):
        value = bases.get(slot, "")
        if not isinstance(value, str) or (value and https_url(value) is None):
            raise ValueError("Use a public HTTPS base image URL or leave it blank.")
    for variant in ("merged", "non_merged"):
        values = bases.get(variant, {})
        if not isinstance(values, dict) or not set(values) <= {"link", "instructions", "upgrade_notes"}:
            raise ValueError("A base variant stores only its link, instructions and upgrade notes.")
        for field, value in values.items():
            if not isinstance(value, str):
                raise ValueError("Base fields must be text.")
            if field == "link":
                if value and https_url(value, clash=True) is None:
                    raise ValueError("Use a Clash OpenLayout base link or leave it blank.")
            elif len(value) > 4000:
                raise ValueError("Keep base instructions and upgrade notes within 4,000 characters.")


def parse_variant_value(value):
    """Accept old Discord values without guessing or accepting arbitrary paths."""
    match = re.fullmatch(r"th([1-9][0-9]?)(_new)?", value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("Select an available base level.")
    return int(match[1]), "non_merged" if match[2] else "merged"


def base_variants(doc):
    """Linked variants only, newest FWA level first and Merged before Non-merged."""
    result = []
    for level in levels(doc):
        if level < doc["lowest_fwa_town_hall"]:
            continue
        bases = doc["levels"][str(level)].get("bases", {})
        for variant in ("merged", "non_merged"):
            values = bases.get(variant, {})
            if not values.get("link"):
                continue
            result.append({"level": level, "key": f"th{level}" + ("_new" if variant == "non_merged" else ""),
                           "variant": variant, "link": values["link"],
                           "instructions": values.get("instructions", ""),
                           "upgrade_notes": values.get("upgrade_notes", ""),
                           "war_image": bases.get("war_image", ""),
                           "active_image": bases.get("active_image", "")})
    return result


MERGED_DEFENSES_FROM = 16


def variant_label(level, variant):
    """Merged defenses start at TH16; lower levels show no variant word."""
    if variant == "non_merged":
        return "Non-merged"
    return "Merged" if level >= MERGED_DEFENSES_FROM else ""


def menu_options(doc):
    """Transport-neutral Discord choices, within the native25-option limit."""
    variants = base_variants(doc)
    if len(variants) > 25:
        _LOG.warning("Town Hall base menu has more than25 variants; keeping the highest25.")
    result = []
    for item in variants[:25]:
        label = variant_label(item["level"], item["variant"])
        option = {"label": f"TH{item['level']} {label}".rstrip(), "value": item["key"]}
        emoji = emoji_markup(doc, item["level"])
        if emoji:
            option["emoji"] = emoji
        result.append(option)
    return result


def validate_base_path(level, path):
    """Check writable base paths without rejecting readable stored documents."""
    _level_number(level)
    if path not in BASE_PATHS:
        raise ValueError("Select a valid base field.")
    if level < MERGED_DEFENSES_FROM and path.startswith("non_merged."):
        raise ValueError("Non-merged bases start at Town Hall 16.")


def set_base_field(doc, level, path, value):
    """Pure draft update; shared image slots cannot become per-variant images."""
    validate_base_path(level, path)
    result, key = _edit(doc, level)
    if level < result["lowest_fwa_town_hall"]:
        raise ValueError("Bases are for FWA Town Hall levels only.")
    result["schema_version"] = 2
    result.setdefault("nonbase_revision", result["revision"])
    target = result["levels"][key].setdefault("bases", {})
    parts = path.split(".")
    if len(parts) == 2:
        target = target.setdefault(parts[0], {})
    target[parts[-1]] = value
    validate(result)
    return result


async def load(mongo, guild_id):
    """Read a registry; missing means not migrated, never implicit defaults."""
    doc = await _collection(mongo).find_one({"_id": _guild_key(guild_id)})
    if doc is None:
        return None
    validate(doc)
    result = deepcopy(doc)
    for field in ('schema_version', 'revision', 'lowest_fwa_town_hall', 'nonbase_revision'):
        if field in result:
            result[field] = int(result[field])
    for entry in result['levels'].values():
        if 'weight' in entry:
            entry['weight'] = {key: int(value) for key, value in entry['weight'].items()}
    return result


async def migration_count(mongo):
    """Count registry documents for the separately authorized migration report."""
    return await _collection(mongo).count_documents({})


async def create_for_migration(mongo, guild_id, doc):
    """Insert once for the migration tool; never replace an existing registry.

    This is deliberately separate from normal Save. Only the migration tool
    calls it, after its explicit dry-run/apply decision and release authorization.
    """
    guild = _guild_key(guild_id)
    validate(doc)
    if doc.get("_id") != guild:
        raise ValueError("Town Halls belong to a different server.")
    collection = _collection(mongo)
    if await collection.find_one({"_id": guild}, {"_id": 1}) is not None:
        return False
    try:
        await collection.insert_one(deepcopy(doc))
    except DuplicateKeyError:
        # A competing migration may have inserted the same primary key. Verify
        # that row exists; a different uniqueness failure is not called success.
        if await collection.find_one({"_id": guild}, {"_id": 1}) is None:
            raise
        return False
    return True


async def save(mongo, guild_id, doc, user_id, expected_revision, *, base_level=None, base_values=None, base_originals=None, base_restore=None):
    """Save admin fields without overwriting bases or excusing another admin edit.

    The first CAS uses the client's global revision. A known no-match permits
    one reload/retry only if every intervening revision was base-only. An
    exception/uncertain write is propagated immediately, never retried.
    """
    validate(doc)
    _integer(expected_revision, 0, 2**63 - 2, "Use a valid expected registry revision.")
    _integer(user_id, 1, 2**64 - 1, "Use a valid actor ID.")
    guild = _guild_key(guild_id)
    if "_id" in doc and doc["_id"] != guild:
        raise ValueError("Town Halls belong to a different server.")
    if doc["revision"] != expected_revision:
        raise TownHallsConflict(CONFLICT_MESSAGE)
    base_query, base_changes, base_unset = ({}, {}, {})
    if base_values is not None:
        base_query, base_changes, base_unset = _base_write_parts(doc, base_level, base_values, base_originals, restore=base_restore)
    revision = expected_revision
    collection = _collection(mongo)
    for attempt in range(2):
        changes = {"lowest_fwa_town_hall": doc["lowest_fwa_town_hall"],
                   "nonbase_revision": revision + 1, "updated_by": user_id,
                   "updated_at": datetime.now(timezone.utc)}
        changes.update(base_changes)
        unset = dict(base_unset)
        for level, item in doc["levels"].items():
            changes[f"levels.{level}.emoji"] = item.get("emoji", "")
            if "weight" in item:
                changes[f"levels.{level}.weight"] = deepcopy(item["weight"])
            else:
                unset[f"levels.{level}.weight"] = ""
        update = {"$set": changes, "$inc": {"revision": 1},
                  "$max": {"schema_version": doc["schema_version"]}}
        if unset:
            update["$unset"] = unset
        saved = await collection.find_one_and_update(
            {"_id": guild, "revision": revision, **base_query}, update,
            upsert=False, return_document=ReturnDocument.AFTER)
        if saved is not None:
            return deepcopy(saved)
        if base_restore is not None:
            raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
        current = await load(mongo, guild)
        if current is None:
            raise TownHallsMissing(MISSING_MESSAGE)
        if base_values is not None and any(base_field_snapshot(current, base_level, path) != base_originals[path] for path in base_values):
            raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
        if (current["revision"] < expected_revision or
                current.get("nonbase_revision", current["revision"]) > expected_revision or attempt):
            raise TownHallsConflict(CONFLICT_MESSAGE)
        revision = current["revision"]
    raise TownHallsConflict(CONFLICT_MESSAGE)


def base_field_snapshot(doc, level, path):
    """Preserve missing versus explicitly empty fields for a client's base CAS."""
    if path not in BASE_PATHS:
        raise ValueError("Select a valid base field.")
    validate(doc)
    item = doc["levels"].get(str(_level_number(level)))
    if item is None:
        raise ValueError("This Town Hall is not in the list.")
    target = item.get("bases", {})
    parts = path.split(".")
    if len(parts) == 2:
        target = target.get(parts[0], {})
    return {"exists": True, "value": target[parts[-1]]} if parts[-1] in target else {"exists": False}


def _path_snapshot(value, parts):
    for part in parts:
        if not isinstance(value, dict) or part not in value:
            return {"exists": False}
        value = value[part]
    return {"exists": True, "value": deepcopy(value)}


def _typed_bytes(value):
    def canonical(item):
        return {key: canonical(item[key]) for key in sorted(item)} if isinstance(item, dict) else item
    return BSON.encode(canonical(value))


def _base_leaves(value, prefix=""):
    if not isinstance(value, dict) or not value:
        return {prefix.rstrip(".")}
    return set().union(*(_base_leaves(item, prefix + key + ".") for key, item in value.items()))


def _base_write_parts(current, level, values, originals, *, restore=None):
    _level_number(level)
    if not isinstance(values, dict) or not values or not set(values) <= set(BASE_PATHS) or not isinstance(originals, dict) or set(originals) != set(values):
        raise ValueError("Review the changed base fields before saving.")
    if current["schema_version"] != 2 or "nonbase_revision" not in current:
        raise TownHallsMissing("Town Hall bases not migrated")
    if str(level) not in current["levels"] or level < current["lowest_fwa_town_hall"]:
        raise ValueError("Bases are for FWA Town Hall levels only.")
    for path in values:
        validate_base_path(level, path)
    target = opposite = None
    if restore is not None:
        if not isinstance(restore, tuple) or len(restore) != 3:
            raise ValueError("Review the saved base version before restoring.")
        target, opposite, reviewed_revision = restore
        if type(reviewed_revision) is not int or current["revision"] != reviewed_revision:
            raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
        for raw in (target, opposite):
            validate(raw)
            if raw.get("_id") != current.get("_id") or str(level) not in raw["levels"]:
                raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
    query = {"schema_version": 2,
             "nonbase_revision": {"$exists": True},
             "lowest_fwa_town_hall": {"$lte": level}, f"levels.{level}": {"$exists": True}}
    if restore is not None:
        query["revision"] = reviewed_revision
    changes, unset = {}, {}
    proposed = deepcopy(current)
    prefix = f"levels.{level}.bases"
    entry = current["levels"][str(level)]
    for path, value in values.items():
        original = originals[path]
        if not isinstance(original, dict) or type(original.get("exists")) is not bool or set(original) != ({"exists", "value"} if original["exists"] else {"exists"}):
            raise ValueError("Review the original base values before saving.")
        if original["exists"] and not isinstance(original["value"], str):
            raise ValueError("Review the original base values before saving.")
        parts = path.split(".")
        field = prefix + "." + path
        query[field] = original["value"] if original["exists"] else {"$exists": False}
        desired = base_field_snapshot(target, level, path) if target is not None else {"exists": True, "value": value}
        if desired["exists"]:
            if type(value) is not str or value != desired["value"]:
                raise ValueError("Review the saved base value before restoring.")
            changes[field] = value
            destination = proposed["levels"][str(level)].setdefault("bases", {})
            for part in parts[:-1]:
                destination = destination.setdefault(part, {})
            destination[parts[-1]] = value
            continue
        # Restore exact absence, including an originally missing container. Never
        # remove a known or racing neighbor that this history entry did not edit.
        target_entry = target["levels"][str(level)]
        ancestor = ["bases"]
        if "bases" in target_entry:
            ancestor += [parts[0]]
            if len(parts) == 2 and parts[0] in target_entry["bases"]:
                ancestor += [parts[1]]
        expected = _path_snapshot(opposite["levels"][str(level)], ancestor)
        actual = _path_snapshot(entry, ancestor)
        if _typed_bytes(actual) != _typed_bytes(expected):
            raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
        if expected["exists"] and isinstance(expected["value"], dict):
            relative = ".".join(ancestor[1:])
            leaves = _base_leaves(expected["value"], relative + "." if relative else "")
            if not leaves <= set(values):
                raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
        ancestor_field = f"levels.{level}." + ".".join(ancestor)
        query[ancestor_field] = expected["value"] if expected["exists"] else {"$exists": False}
        unset[ancestor_field] = ""
        destination = proposed["levels"][str(level)]
        for part in ancestor[:-1]:
            destination = destination.get(part, {})
        destination.pop(ancestor[-1], None)
    if any(field == absent or field.startswith(absent + ".") for field in changes for absent in unset):
        raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
    validate(proposed)
    return query, changes, unset


async def save_base_fields(mongo, guild_id, level, values, originals, user_id, *, restore=None):
    """Atomically CAS exactly edited base fields, including explicit restoration."""
    _integer(user_id, 1, 2**64 - 1, "Use a valid actor ID.")
    current = await load(mongo, guild_id)
    if current is None:
        raise TownHallsMissing(MISSING_MESSAGE)
    query, changes, unset = _base_write_parts(current, level, values, originals, restore=restore)
    query["_id"] = _guild_key(guild_id)
    changes.update(updated_by=user_id, updated_at=datetime.now(timezone.utc))
    update = {"$set": changes, "$inc": {"revision": 1}}
    if unset:
        update["$unset"] = unset
    saved = await _collection(mongo).find_one_and_update(
        query, update, upsert=False, return_document=ReturnDocument.AFTER)
    if saved is None:
        raise TownHallsConflict(BASE_CONFLICT_MESSAGE)
    return deepcopy(saved)


async def apply_bases_migration(mongo, guild_id, current, proposed):
    """One reviewed migration CAS; legacy data and all non-base values stay put."""
    guild = _guild_key(guild_id)
    validate(current)
    validate(proposed)
    if current.get("_id") != guild or proposed.get("_id") != guild:
        raise ValueError("Town Halls belong to a different server.")
    if any("bases" in item for item in current["levels"].values()):
        return False
    query = {"_id": guild, "revision": current["revision"]}
    for level in current["levels"]:
        query[f"levels.{level}.bases"] = {"$exists": False}
    changes = {"schema_version": 2, "nonbase_revision": current.get("nonbase_revision", current["revision"]),
               "updated_at": datetime.now(timezone.utc)}
    for level, item in proposed["levels"].items():
        if "bases" not in item:
            continue
        if level in current["levels"]:
            changes[f"levels.{level}.bases"] = deepcopy(item["bases"])
        else:
            if set(item) != {"emoji", "bases"} or item["emoji"] != "":
                raise ValueError("A migrated missing level has only bases and a blank emoji.")
            changes[f"levels.{level}"] = deepcopy(item)
    if not any(path.startswith("levels.") for path in changes):
        return False
    saved = await _collection(mongo).find_one_and_update(
        query, {"$set": changes, "$inc": {"revision": 1}},
        upsert=False, return_document=ReturnDocument.AFTER)
    return saved is not None


def levels(doc):
    """Return configured level numbers newest first."""
    validate(doc)
    return sorted((int(key) for key in doc["levels"]), reverse=True)


def fwa_levels(doc):
    """Return only weighted levels at or above the configured FWA minimum."""
    return [
        level for level in levels(doc)
        if level >= doc["lowest_fwa_town_hall"] and "weight" in doc["levels"][str(level)]
    ]


def weight_ranges(doc):
    """Adapt registry weights to the existing calculator's read-only shape."""
    result = {}
    for level in fwa_levels(doc):
        weight = deepcopy(doc["levels"][str(level)]["weight"])
        weight["display"] = f"{weight['min'] / 1000:g}k - {weight['max'] / 1000:g}k"
        result[level] = weight
    return result


def emoji_markup(doc, level):
    """Return the saved markup or the empty fallback; never guess an emoji."""
    if doc is None or type(level) is not int or not 1 <= level <= 99:
        return ""
    return doc.get("levels", {}).get(str(level), {}).get("emoji", "")


def _edit(doc, level):
    validate(doc)
    key = str(_level_number(level))
    if key not in doc["levels"]:
        raise ValueError("This Town Hall is not in the list.")
    return deepcopy(doc), key


def add_level(doc, level, emoji=""):
    validate(doc)
    key = str(_level_number(level))
    if key in doc["levels"]:
        raise ValueError("This Town Hall is already in the list. Open it to edit.")
    result = deepcopy(doc)
    result["levels"][key] = {"emoji": emoji}
    validate(result)
    return result


def set_emoji(doc, level, emoji):
    result, key = _edit(doc, level)
    result["levels"][key]["emoji"] = emoji
    validate(result)
    return result


def set_weight(doc, level, minimum, maximum):
    """Set a weight pair, or remove an optional range when both are None."""
    result, key = _edit(doc, level)
    if minimum is None and maximum is None:
        result["levels"][key].pop("weight", None)
    else:
        result["levels"][key]["weight"] = {"min": minimum, "max": maximum}
    validate(result)
    return result


def set_lowest_fwa(doc, level):
    result = deepcopy(doc)
    result["lowest_fwa_town_hall"] = _level_number(level)
    validate(result)
    return result


def snapshot(guild_id=None):
    """Return an independent copy of the single bot-owned last-good snapshot."""
    if guild_id is not None and str(guild_id) != _snapshot_guild:
        return None
    return deepcopy(_snapshot)


def town_hall_emoji(level):
    """Synchronous bot lookup; callers render plain TH text on an empty result."""
    return emoji_markup(_snapshot, level)


async def refresh_snapshot(mongo, guild_id, *, log_failure=True, expected_revision=None):
    """Refresh without writing; errors preserve the last good snapshot.

    Startup and the five-minute worker schedule call this same owner. Startup
    can suppress the WARNING and report its required migration ERROR itself.
    """
    global _snapshot, _snapshot_guild
    try:
        doc = await load(mongo, guild_id)
        if doc is None:
            raise TownHallsMissing(MISSING_MESSAGE)
    except Exception:
        if log_failure:
            _LOG.warning("Town Halls could not refresh; keeping the last saved snapshot.")
        return False
    if expected_revision is not None and doc["revision"] != expected_revision:
        return False
    guild = str(guild_id)
    if _snapshot_guild == guild and _snapshot is not None and doc["revision"] < _snapshot["revision"]:
        return False
    _snapshot = deepcopy(doc)
    _snapshot_guild = guild
    return True
