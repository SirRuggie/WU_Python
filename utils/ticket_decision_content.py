"""Permanent guild-scoped decision copy; owns defaults, validation and CAS storage."""

from copy import deepcopy
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from utils.ints import strict_int

SCHEMA_VERSION = 1
FIELDS = {
    "approval": ("application_approved", "account_approved"),
    "denial": ("application_opening", "fwa_reason", "main_reason", "account_opening"),
}
LABELS = {
    "application_approved": "Application approved",
    "account_approved": "New account approved",
    "application_opening": "Application denied: opening line",
    "fwa_reason": "FWA reason",
    "main_reason": "Main reason",
    "account_opening": "New account denied: opening line",
}
LIMITS = {
    "application_approved": 1800,
    "account_approved": 1800,
    "application_opening": 1000,
    "fwa_reason": 1500,
    "main_reason": 1500,
    "account_opening": 1000,
}
_DEFAULTS = {
    "application_approved": (
        "**Congratulations!** Warriors United accepted you. "
        "A recruiter will send you your clan invite. This ticket "
        "stays open, so you can ask questions here. To find it "
        "again, use the **My ticket** button on the panel."
    ),
    "account_approved": "Staff approved your new account.",
    "application_opening": "we are sorry to tell you that we denied your application.",
    "fwa_reason": (
        "We are sorry, but you do not meet the criteria for Warriors United. "
        "This link lists other FWA clans that may have a spot for you.\n\n"
        "https://band.us/@reqfwa\n\n"
        "Good luck!"
    ),
    "main_reason": (
        "We are sorry, but you do not meet the criteria for Warriors United. "
        "This link lists other clans that may have a spot for you.\n\n"
        "https://discord.com/invite/clashofclans\n\n"
        "Good luck!"
    ),
    "account_opening": "staff denied your new account.",
}
CONFLICT = "Another editor saved changes. Reopen this template before editing again."
_MAX_REVISION = (1 << 63) - 1


def defaults(kind):
    if not isinstance(kind, str) or kind not in FIELDS:
        raise ValueError("Select approval or denial messages.")
    return {
        "schema_version": SCHEMA_VERSION,
        "revision": 0,
        "sections": {
            field: {"title": "", "body": _DEFAULTS[field]} for field in FIELDS[kind]
        },
    }


def validate(kind, template):
    required = set(defaults(kind)["sections"])
    if not isinstance(template, dict):
        raise ValueError("The decision template must be an object.")
    if set(template) - {
        "schema_version", "revision", "sections", "_id", "guild_id",
        "kind", "updated_by", "updated_at",
    }:
        raise ValueError("The decision template has unknown fields.")
    version = template.get("schema_version")
    if not strict_int(version) or version != SCHEMA_VERSION:
        raise ValueError("Unsupported decision template version.")
    revision = template.get("revision")
    if not strict_int(revision) or not 0 <= revision <= _MAX_REVISION:
        raise ValueError("The template revision must be a non-negative integer.")
    if "kind" in template and template["kind"] != kind:
        raise ValueError("The decision template kind does not match.")
    sections = template.get("sections")
    if not isinstance(sections, dict) or set(sections) != required:
        raise ValueError("The decision template has invalid sections.")
    for field in FIELDS[kind]:
        section = sections[field]
        if not isinstance(section, dict) or set(section) != {"title", "body"}:
            raise ValueError("Each section needs a title and body.")
        if section["title"] != "" or not isinstance(section["title"], str):
            raise ValueError("Decision message titles cannot be changed.")
        body = section["body"]
        if not isinstance(body, str) or not body.strip() or len(body) > LIMITS[field]:
            raise ValueError(f"{LABELS[field]} needs text of 1–{LIMITS[field]:,} characters.")


def _identity(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if not strict_int(value) or not 0 < value <= _MAX_REVISION:
        raise ValueError("A valid Discord ID is required.")
    return int(value)


async def load(mongo, guild_id, kind):
    fallback = defaults(kind)
    guild_id = _identity(guild_id)
    key = f"{guild_id}:{kind}"
    document = await mongo.ticket_decision_templates.find_one({"_id": key})
    if document is None:
        return fallback
    validate(kind, document)
    if (
        document.get("_id") != key
        or not strict_int(document.get("guild_id"))
        or document.get("guild_id") != guild_id
        or document.get("kind") != kind
    ):
        raise ValueError("The decision template belongs to another guild.")
    return deepcopy(document)


async def save(mongo, guild_id, kind, template, actor_id):
    validate(kind, template)
    guild_id, actor_id = _identity(guild_id), _identity(actor_id)
    revision = int(template["revision"])
    if revision == _MAX_REVISION:
        raise ValueError("The template revision cannot be incremented.")
    key = f"{guild_id}:{kind}"
    data = dict(
        schema_version=SCHEMA_VERSION,
        guild_id=guild_id,
        kind=kind,
        sections=deepcopy(template["sections"]),
        revision=revision + 1,
        updated_by=actor_id,
        updated_at=datetime.now(timezone.utc),
    )
    try:
        result = await mongo.ticket_decision_templates.update_one(
            {"_id": key, "revision": revision}, {"$set": data}, upsert=revision == 0
        )
    except DuplicateKeyError:
        raise ValueError(CONFLICT) from None
    if not result.matched_count and result.upserted_id is None:
        raise ValueError(CONFLICT)
    return dict(data, _id=key)
