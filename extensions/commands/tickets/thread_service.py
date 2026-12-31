"""Thread-only ticket creation and lifecycle services.

Discord and MongoDB cannot participate in one transaction.  This module uses a
durable, reusable applicant lease plus deterministic thread names to make every
Discord side effect discoverable after a timeout or process restart.  Legacy
channel tickets are deliberately not supported here; they are read-only inputs
to :mod:`legacy_migration`.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
import weakref
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable, Mapping, Sequence

import hikari
import coc
from hikari.impl import (
    ContainerComponentBuilder as Container,
    LinkButtonBuilder as LinkButton,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    MessageActionRowBuilder as ActionRow,
    SeparatorComponentBuilder as Separator,
    SectionComponentBuilder as Section,
    TextDisplayComponentBuilder as Text,
    ThumbnailComponentBuilder as Thumbnail,
)
import pymongo
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from extensions.commands import ticket_runtime
from extensions.commands.tickets import account_sync, schema, store, testing_service, perms
from utils.constants import WU_GOLD
from utils.ticket_errors import ThreadConfigurationError, ThreadTicketError
from utils.mongo import MongoClient
from utils import ticket_staff_content


_log = logging.getLogger(__name__)

CREATION_LEASE = timedelta(minutes=10)
COMPLETE_STATE_RETENTION = timedelta(days=1)
AUTO_ARCHIVE_MINUTES = 10080
THREAD_NAME_CAPABILITY_VERSION = 1
# A row whose opening delivery is still pending gets this many recovery
# passes -- each one retries the existing redelivery -- before it is
# retired as degraded. A Discord-level 404/403 means the thread itself is
# gone, so those retire on the first pass instead of waiting out the count.
DELIVERY_RETRY_ATTEMPTS = 3
_IMMEDIATE_RETIRE_DELIVERY_ERRORS = frozenset({"NotFoundError", "ForbiddenError"})

_creation_index_ready = False
# Keyed by applicant user_id rather than one global lock: a global lock
# serialised every applicant's Discord REST calls, link/CoC lookups and
# delivery behind whichever applicant happened to be creating a ticket at
# the time, even though nothing in the critical section touches another
# applicant's data. The ticket-number counter itself is a durable Mongo
# CAS (see ticket_runtime.reserve_ticket_number) and needs no lock of its
# own. A weak-value dict lets each applicant's lock disappear once nothing
# is waiting on it, instead of accumulating one entry per applicant for the
# life of the process.
_creation_locks: "weakref.WeakValueDictionary[int, asyncio.Lock]" = (
    weakref.WeakValueDictionary()
)


def _creation_lock_for(user_id: int) -> asyncio.Lock:
    """Return this applicant's creation lock, creating it if needed.

    ``WeakValueDictionary.setdefault`` is one synchronous dict operation
    with no ``await`` inside it, so two coroutines racing on the same
    not-yet-seen ``user_id`` still resolve to the same ``Lock`` instance.
    """
    return _creation_locks.setdefault(int(user_id), asyncio.Lock())

# `_creation_index_ready` is set only on success, so a conflicting row leaves
# it False forever and every ticket-creation interaction retries the full
# index install (`store.ensure_indexes` itself now caches its own failure,
# but the `ticket_creation_state` TTL index below does not). Cache the
# failure the same way so this hot path fails fast between retries instead
# of repeating the work on every interaction (rules 4, 12).
CREATION_INDEX_RETRY_SECONDS = 60 * 60
_creation_index_failed = False
_creation_index_retry_at = 0.0
_creation_index_last_error: Exception | None = None

_REQUIRED_BOT_PARENT_PERMISSIONS = (
    hikari.Permissions.VIEW_CHANNEL
    | hikari.Permissions.READ_MESSAGE_HISTORY
    | hikari.Permissions.SEND_MESSAGES
    | hikari.Permissions.SEND_MESSAGES_IN_THREADS
    | hikari.Permissions.MANAGE_THREADS
)
_REQUIRED_CANDIDATE_PARENT_PERMISSIONS = (
    _REQUIRED_BOT_PARENT_PERMISSIONS
    | hikari.Permissions.CREATE_PRIVATE_THREADS
    | hikari.Permissions.ATTACH_FILES
)
_REQUIRED_STAFF_PARENT_PERMISSIONS = (
    _REQUIRED_BOT_PARENT_PERMISSIONS | hikari.Permissions.CREATE_PUBLIC_THREADS
)


class ThreadCreationBusy(ThreadTicketError):
    """Another worker currently owns this applicant's creation lease."""


@dataclass(frozen=True, slots=True)
class ThreadParents:
    guild_id: int
    candidate_parent_id: int
    staff_parent_id: int
    recruiter_role_id: int
    shared_staff_role_ids: tuple[int, ...] = ()
    staff_viewer_role_ids: tuple[int, ...] = ()
    staff_role_config: tuple[tuple[str, int], ...] = ()
    desk_permission_policy: bool = False


@dataclass(frozen=True, slots=True)
class CreatedThreadTicket:
    ticket: dict
    resumed: bool
    delivery_pending: bool = False


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _safe_markdown(value: Any, *, limit: int = 80) -> str:
    """Render applicant-controlled text as inert Discord markdown."""

    text = str(value or "").replace("\x00", "").strip()[:limit]
    text = text.replace("@", "@\u200b")
    for character in ("\\", "`", "*", "_", "~", "|", ">", "[", "]", "(", ")"):
        text = text.replace(character, "\\" + character)
    return text or "unknown"


def _creation_id(_guild_id: int, user_id: int, ticket_type: str) -> str:
    # One-open-ticket semantics are global after all source guilds consolidate.
    # The durable lease must use the same key or two guilds could create two
    # Discord pairs before Mongo's open-ticket index rejects the second record.
    return f"thread:{int(user_id)}:{ticket_type}"


def _validated_open_slot_claim(
    claim: ticket_runtime.SlotClaim,
    *,
    guild_id: int,
    user_id: int,
    ticket_type: str,
) -> Mapping[str, Any]:
    """Fail before Discord work unless the router supplied the won sticky slot."""

    if not isinstance(claim, ticket_runtime.SlotClaim) or not claim.won:
        raise ThreadConfigurationError("a won shared ticket slot is required")
    slot = claim.slot
    workflow_id = _creation_id(guild_id, user_id, ticket_type)
    if (
        not claim.owner_token
        or slot.get("state") != ticket_runtime.SLOT_RESERVED
        or slot.get("route") != ticket_runtime.ROUTE_THREAD
        or _as_int(slot.get("guild_id")) != int(guild_id)
        or _as_int(slot.get("user_id")) != int(user_id)
        or str(slot.get("ticket_type") or "") != ticket_type
        or str(slot.get("workflow_id") or "") != workflow_id
        or _as_int(slot.get("rollout_revision")) <= 0
    ):
        raise ThreadConfigurationError("the shared ticket slot binding is invalid")
    return slot


def _slug(value: str, *, fallback: str = "candidate", limit: int = 42) -> str:
    value = re.sub(r"[^a-z0-9-]+", "-", value.casefold()).strip("-")
    value = re.sub(r"-{2,}", "-", value)
    return (value or fallback)[:limit].rstrip("-")


_STATUS_NAME_PREFIXES = {
    "open": "🆕 ",
    "approved": "✅ ",
    "denied": "❌ ",
    "closed": "📁 ",
}
_GHOSTED_NAME_PREFIX = "👻 "
_FLEW_THE_COOP_NAME_PREFIX = "🐔 "
_KNOWN_NAME_PREFIXES = (*_STATUS_NAME_PREFIXES.values(), _GHOSTED_NAME_PREFIX, _FLEW_THE_COOP_NAME_PREFIX)
THREAD_NAME_RECONCILE_LEASE = timedelta(minutes=10)
_CANONICAL_THREAD_NAME = re.compile(
    r"^(?:staff-)?(?:main|fwa|account|staff|add-account-(?:main|fwa)|contact-staff)-[1-9][0-9]*-[a-z0-9]+(?:-[a-z0-9]+)*$"
)


def thread_names(
    ticket_type: str,
    ticket_number: int,
    username: str,
    *,
    status: str = "open",
    ghosted: bool = False,
    flew_the_coop: bool = False,
    test: bool = False,
    account_clan: str | None = None,
) -> tuple[str, str]:
    """Return the pair's canonical Discord names for one durable status.

    Closed applications use a folder. An active departure flag prepends a
    chicken marker before the existing Ghosted or durable status emoji.
    """
    number = (testing_service.number_label(ticket_number) if test else str(int(ticket_number)))
    stem = (f"add-account-{account_clan}" if ticket_type == "account" and account_clan in schema.RECRUIT_TICKET_TYPES
            else "contact-staff" if ticket_type == "staff" else ticket_type)
    suffix = f"{stem}-{number}-{_slug(username)}"
    # A ghost report supersedes the durable decision emoji; a departure
    # report sits before either emoji and leaves that decision visible.
    prefix = (
        (_FLEW_THE_COOP_NAME_PREFIX if flew_the_coop else "")
        + (_GHOSTED_NAME_PREFIX if ghosted else _STATUS_NAME_PREFIXES.get(str(status), ""))
    )
    return (prefix + suffix)[:100], (prefix + f"staff-{suffix}")[:100]


async def thread_names_for_ticket(mongo: MongoClient, ticket: Mapping[str, Any]) -> tuple[str, str]:
    """Resolve names from durable status and identity-wide naming flags."""
    from extensions.commands.tickets import flag_store

    snapshot = account_sync.snapshot_from_ticket(ticket)
    tags = tuple(snapshot.observed_tags) or tuple(schema.player_tags([
        *(ticket.get("player_tags") or ticket.get("playerTags") or ()),
        ticket.get("player_tag") or ticket.get("tag"),
    ]))
    # Small unit-test and offline callers can supply only ticket storage; in
    # production the flag collection is always present after runtime setup.
    flags = [] if not hasattr(mongo, "ticket_flags") else await flag_store.list_for_identity(
        mongo, discord_ids=ticket.get("user_id"), player_tags=tags,
    )
    kinds = {str(flag.get("kind") or "") for flag in flags}
    ghosted = flag_store.FLAG_GHOSTED in kinds
    flew_the_coop = flag_store.FLAG_FLEW_THE_COOP in kinds
    return thread_names(
        str(ticket.get("ticket_type") or ""),
        _as_int(ticket.get("ticket_number")),
        str(ticket.get("username") or "candidate"),
        status=str(ticket.get("status") or ""),
        ghosted=ghosted,
        flew_the_coop=flew_the_coop,
        test=testing_service.is_test_ticket(ticket),
        account_clan=ticket.get("account_clan"),
    )


def _with_coop_marker(name: str, *, enabled: bool) -> str:
    """Add or remove only the departure emoji; preserve every other character."""
    body = str(name or "")
    if body.startswith(_FLEW_THE_COOP_NAME_PREFIX):
        body = body[len(_FLEW_THE_COOP_NAME_PREFIX):]
    return ((_FLEW_THE_COOP_NAME_PREFIX if enabled else "") + body)[:100]


def _name_variants(name: str) -> frozenset[str]:
    """Return only canonical legacy/current spellings of ``name``."""
    raw = str(name or "")
    base = raw
    if base.startswith(_FLEW_THE_COOP_NAME_PREFIX):
        base = base[len(_FLEW_THE_COOP_NAME_PREFIX):]
    for prefix in (*_STATUS_NAME_PREFIXES.values(), _GHOSTED_NAME_PREFIX):
        if base.startswith(prefix):
            base = base[len(prefix):]
            break
    if len(base) > 100 or not _CANONICAL_THREAD_NAME.fullmatch(base):
        return frozenset({raw})
    stems = {base}
    for current, old in (("staff-contact-staff-", "staff-staff-"), ("contact-staff-", "staff-")):
        if base.startswith(current):
            stems.add(old + base[len(current):])
        elif base.startswith(old) and re.match(r"[1-9][0-9]*-", base[len(old):]):
            stems.add(current + base[len(old):])
    inner = tuple(value for stem in stems for value in (stem, *(prefix + stem for prefix in (*_STATUS_NAME_PREFIXES.values(), _GHOSTED_NAME_PREFIX))))
    return frozenset({*inner, *(_FLEW_THE_COOP_NAME_PREFIX + variant for variant in inner)})


def _permission_names(value: hikari.Permissions) -> str:
    names = [permission.name for permission in hikari.Permissions if permission & value]
    return ", ".join(names) or "unknown permissions"


def _overwrite_values(overwrites: Any) -> Iterable[Any]:
    if isinstance(overwrites, Mapping):
        return overwrites.values()
    return overwrites or ()


def _effective_permissions(
    *,
    guild_id: int,
    owner_id: int,
    member: Any,
    roles: Sequence[Any],
    channel: Any,
) -> hikari.Permissions:
    """Calculate Discord channel permissions from REST models.

    Hikari 2.3 does not expose a public permission calculator.  This follows
    Discord's documented order: base roles, everyone overwrite, aggregate role
    overwrites, then the member overwrite.
    """
    member_id = _as_int(getattr(member, "id", 0))
    if member_id == owner_id:
        return hikari.Permissions.all_permissions()

    role_ids = {_as_int(item) for item in getattr(member, "role_ids", ())}
    role_ids.add(guild_id)
    permissions = hikari.Permissions.NONE
    for role in roles:
        if _as_int(getattr(role, "id", 0)) in role_ids:
            permissions |= hikari.Permissions(getattr(role, "permissions", 0))
    if permissions & hikari.Permissions.ADMINISTRATOR:
        return hikari.Permissions.all_permissions()

    overwrites = list(_overwrite_values(getattr(channel, "permission_overwrites", ())))

    def apply(deny: hikari.Permissions, allow: hikari.Permissions) -> None:
        nonlocal permissions
        permissions &= ~deny
        permissions |= allow

    everyone = next(
        (item for item in overwrites if _as_int(getattr(item, "id", 0)) == guild_id),
        None,
    )
    if everyone is not None:
        apply(
            hikari.Permissions(getattr(everyone, "deny", 0)),
            hikari.Permissions(getattr(everyone, "allow", 0)),
        )

    role_deny = hikari.Permissions.NONE
    role_allow = hikari.Permissions.NONE
    for item in overwrites:
        if _as_int(getattr(item, "id", 0)) in role_ids and _as_int(getattr(item, "id", 0)) != guild_id:
            role_deny |= hikari.Permissions(getattr(item, "deny", 0))
            role_allow |= hikari.Permissions(getattr(item, "allow", 0))
    apply(role_deny, role_allow)

    member_overwrite = next(
        (item for item in overwrites if _as_int(getattr(item, "id", 0)) == member_id),
        None,
    )
    if member_overwrite is not None:
        apply(
            hikari.Permissions(getattr(member_overwrite, "deny", 0)),
            hikari.Permissions(getattr(member_overwrite, "allow", 0)),
        )
    return permissions


async def grant_manual_applicant_access(rest, parents, *, user_id, actor_id):
    """Give one staff-selected recruit access to the candidate parent only."""
    channel, guild, member, roles = await asyncio.gather(
        rest.fetch_channel(parents.candidate_parent_id),
        rest.fetch_guild(parents.guild_id),
        rest.fetch_member(parents.guild_id, user_id),
        rest.fetch_roles(parents.guild_id),
    )
    if (getattr(channel, "type", None) != hikari.ChannelType.GUILD_TEXT
            or int(channel.guild_id) != parents.guild_id
            or parents.candidate_parent_id == parents.staff_parent_id):
        raise ThreadConfigurationError("manual applicant access requires a validated candidate parent")
    required = (hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.READ_MESSAGE_HISTORY
                | hikari.Permissions.SEND_MESSAGES_IN_THREADS | hikari.Permissions.EMBED_LINKS
                | hikari.Permissions.ATTACH_FILES)
    effective = _effective_permissions(guild_id=parents.guild_id, owner_id=int(guild.owner_id),
                                      member=member, roles=roles, channel=channel)
    if effective & required == required:
        return
    existing = next((item for item in _overwrite_values(channel.permission_overwrites)
                     if int(item.id) == user_id), None)
    allow = hikari.Permissions(getattr(existing, "allow", 0))
    deny = hikari.Permissions(getattr(existing, "deny", 0))
    # Thread replies use their own permission. Keep the Apply panel read-only.
    await rest.edit_permission_overwrite(
        parents.candidate_parent_id, user_id, target_type=hikari.PermissionOverwriteType.MEMBER,
        allow=(allow | required) & ~hikari.Permissions.SEND_MESSAGES,
        deny=(deny & ~required) | hikari.Permissions.SEND_MESSAGES,
        reason=f"Recruiter {actor_id} opened an application for this recruit",
    )


def _configuration_name(entity, fallback):
    """Names only in staff-facing setup errors; never fall back to a snowflake."""
    return str(getattr(entity, "name", None) or getattr(entity, "display_name", None)
               or getattr(entity, "username", None) or fallback)


def _configuration_parent(channel, label):
    name = getattr(channel, "name", None)
    return f"{label} channel #{name}" if name else f"{label} parent"


async def validate_thread_parents(
    rest: hikari.api.RESTClient,
    parents: ThreadParents,
    *,
    bot_user_id: int,
    require_webhooks: bool = False,
    applicant_user_id: int | None = None,
    test_window: Mapping[str, Any] | None = None,
) -> tuple[Any, Any]:
    """Fail closed unless both parents and bot/recruiter access are safe."""
    if type(parents.desk_permission_policy) is not bool:
        raise ThreadConfigurationError("invalid Desk permission policy")
    if parents.candidate_parent_id == parents.staff_parent_id:
        raise ThreadConfigurationError("candidate and staff parents must be different channels")

    candidate, staff = await asyncio.gather(
        rest.fetch_channel(parents.candidate_parent_id),
        rest.fetch_channel(parents.staff_parent_id),
    )
    for label, channel in (("candidate", candidate), ("staff", staff)):
        if getattr(channel, "type", None) != hikari.ChannelType.GUILD_TEXT:
            raise ThreadConfigurationError(f"{label} parent must be a guild text channel")
        if _as_int(getattr(channel, "guild_id", 0)) != parents.guild_id:
            raise ThreadConfigurationError(f"{label} parent is not in the configured guild")

    guild, bot_member, roles = await asyncio.gather(
        rest.fetch_guild(parents.guild_id),
        rest.fetch_member(parents.guild_id, bot_user_id),
        rest.fetch_roles(parents.guild_id),
    )
    owner_id = _as_int(getattr(guild, "owner_id", 0))
    required_candidate = _REQUIRED_CANDIDATE_PARENT_PERMISSIONS
    required_staff = _REQUIRED_STAFF_PARENT_PERMISSIONS
    if require_webhooks:
        required_candidate |= hikari.Permissions.MANAGE_WEBHOOKS | hikari.Permissions.ATTACH_FILES
        required_staff |= hikari.Permissions.MANAGE_WEBHOOKS | hikari.Permissions.ATTACH_FILES

    bot_parent_permissions: dict[str, hikari.Permissions] = {}
    for label, channel, required in (
        ("candidate", candidate, required_candidate),
        ("staff", staff, required_staff),
    ):
        actual = _effective_permissions(
            guild_id=parents.guild_id,
            owner_id=owner_id,
            member=bot_member,
            roles=roles,
            channel=channel,
        )
        bot_parent_permissions[label] = actual
        missing = required & ~actual
        if missing:
            raise ThreadConfigurationError(
                f"bot is missing {_permission_names(missing)} in the {_configuration_parent(channel, label)}"
            )

    if test_window is not None:
        # The test parents are private to this opt-in window. The production
        # recruiter role is only a copied display value, not an access grant.
        allowed_users = {_as_int(value) for value in test_window.get("allowed_user_ids") or ()}
        allowed_roles = {_as_int(value) for value in test_window.get("allowed_role_ids") or ()}
        bot_role_ids = {_as_int(value) for value in getattr(bot_member, "role_ids", ())}
        roles_by_id = {_as_int(role.id): role for role in roles}
        for label, channel in (("candidate", candidate), ("staff", staff)):
            everyone = type("EveryoneMember", (), {"id": 0, "role_ids": ()})()
            everyone_role = roles_by_id.get(parents.guild_id)
            if everyone_role is None:
                raise ThreadConfigurationError("target guild @everyone role could not be verified")
            public_permissions = _effective_permissions(
                guild_id=parents.guild_id, owner_id=owner_id,
                member=everyone, roles=(everyone_role,), channel=channel,
            )
            if public_permissions & hikari.Permissions.VIEW_CHANNEL:
                raise ThreadConfigurationError(f"test {label} parent is visible to @everyone")
            for overwrite in _overwrite_values(getattr(channel, "permission_overwrites", ())):
                if not hikari.Permissions(getattr(overwrite, "allow", 0)) & hikari.Permissions.VIEW_CHANNEL:
                    continue
                identity = _as_int(getattr(overwrite, "id", 0))
                if identity in {bot_user_id, owner_id} | allowed_users | allowed_roles | bot_role_ids:
                    continue
                role = roles_by_id.get(identity)
                if role is not None and hikari.Permissions(getattr(role, "permissions", 0)) & hikari.Permissions.ADMINISTRATOR:
                    continue
                if role is None:
                    try:
                        member = await rest.fetch_member(parents.guild_id, identity)
                    except hikari.NotFoundError:
                        continue
                    if getattr(member, "permissions", hikari.Permissions.NONE) & hikari.Permissions.ADMINISTRATOR:
                        continue
                raise ThreadConfigurationError(f"test {label} parent grants access outside the allowlist")
        if applicant_user_id is not None:
            applicant = await rest.fetch_member(parents.guild_id, int(applicant_user_id))
            role_ids = getattr(applicant, "role_ids", ()) or ()
            admin_by_role = int(applicant_user_id) == owner_id or any(
                hikari.Permissions(getattr(roles_by_id.get(_as_int(role_id)), "permissions", 0))
                & hikari.Permissions.ADMINISTRATOR
                for role_id in role_ids
            )
            if not testing_service.user_allowed(
                test_window, applicant_user_id, role_ids, admin_by_role,
            ):
                raise ThreadConfigurationError("applicant is not in the active test allowlist")
            applicant_permissions = _effective_permissions(
                guild_id=parents.guild_id, owner_id=owner_id,
                member=applicant, roles=roles, channel=candidate,
            )
            required = (
                hikari.Permissions.VIEW_CHANNEL
                | hikari.Permissions.READ_MESSAGE_HISTORY
                | hikari.Permissions.SEND_MESSAGES_IN_THREADS
            )
            if required & ~applicant_permissions:
                raise ThreadConfigurationError("test applicant cannot access candidate parent")
        return candidate, staff

    recruiter_role = next(
        (role for role in roles if _as_int(getattr(role, "id", 0)) == parents.recruiter_role_id),
        None,
    )
    if recruiter_role is None:
        raise ThreadConfigurationError("configured recruiter role is not in the target guild")
    if (
        not bool(getattr(recruiter_role, "is_mentionable", False))
        and any(
            not permissions & hikari.Permissions.MENTION_ROLES
            for permissions in bot_parent_permissions.values()
        )
    ):
        raise ThreadConfigurationError(
            "recruiter role must be mentionable or bot needs Mention Roles in both ticket parents"
        )
    required_recruiter = (
        hikari.Permissions.VIEW_CHANNEL
        | hikari.Permissions.READ_MESSAGE_HISTORY
        | hikari.Permissions.SEND_MESSAGES_IN_THREADS
        | hikari.Permissions.MANAGE_THREADS
    )
    recruiter_member = type("RoleMember", (), {
        "id": 0,
        "role_ids": (parents.recruiter_role_id,),
    })()
    for label, channel in (("candidate", candidate), ("staff", staff)):
        recruiter_permissions = _effective_permissions(
            guild_id=parents.guild_id,
            owner_id=owner_id,
            member=recruiter_member,
            roles=roles,
            channel=channel,
        )
        required = required_recruiter
        if parents.desk_permission_policy:
            required &= ~hikari.Permissions.MANAGE_THREADS
        missing = required & ~recruiter_permissions
        if missing:
            raise ThreadConfigurationError(
                f"recruiter role {_configuration_name(recruiter_role, '(unnamed role)')} is missing {_permission_names(missing)} in the {_configuration_parent(channel, label)}"
            )

    everyone_role = next(
        (role for role in roles if _as_int(getattr(role, "id", 0)) == parents.guild_id),
        None,
    )
    if everyone_role is None:
        raise ThreadConfigurationError("target guild @everyone role could not be verified")
    everyone_member = type("EveryoneMember", (), {"id": 0, "role_ids": ()})()
    everyone_permissions = _effective_permissions(
        guild_id=parents.guild_id,
        owner_id=owner_id,
        member=everyone_member,
        roles=(everyone_role,),
        channel=staff,
    )
    if everyone_permissions & hikari.Permissions.VIEW_CHANNEL:
        raise ThreadConfigurationError("staff parent is visible to @everyone")

    roles_by_id = {
        _as_int(getattr(role, "id", 0)): role
        for role in roles
        if _as_int(getattr(role, "id", 0))
    }
    bot_role_ids = {_as_int(value) for value in getattr(bot_member, "role_ids", ())}
    authorized_staff_roles = {parents.recruiter_role_id, *parents.shared_staff_role_ids, *parents.staff_viewer_role_ids}
    manage_thread_handler_roles = authorized_staff_roles | {
        role_id for _kind, role_id in parents.staff_role_config
    }
    # One bounded snapshot proves nonempty bot-only roles and is reused below.
    # No observation, unknown bot flags, or any human means no bot-role waiver.
    # Permission proof only: never enumerate members to invite staff. View-only
    # non-handler roles need the existing nonempty/all-bot proof. Manage Threads
    # is accepted in the shared staff parent, not in private member threads.
    needs_bot_proof = False
    for role_id, role in (roles_by_id.items() if parents.desk_permission_policy else ()):
        if role_id in manage_thread_handler_roles or hikari.Permissions(getattr(role, "permissions", 0)) & hikari.Permissions.ADMINISTRATOR:
            continue
        if role_id in bot_role_ids and bool(getattr(role, "is_managed", False)):
            continue
        probe = type("RoleMember", (), {"id":0,"role_ids":(role_id,)})()
        staff_permissions = _effective_permissions(guild_id=parents.guild_id, owner_id=owner_id, member=probe, roles=roles, channel=staff)
        candidate_permissions = _effective_permissions(guild_id=parents.guild_id, owner_id=owner_id, member=probe, roles=roles, channel=candidate)
        if ((staff_permissions & hikari.Permissions.VIEW_CHANNEL and not staff_permissions & hikari.Permissions.MANAGE_THREADS)
                or candidate_permissions & hikari.Permissions.MANAGE_THREADS):
            needs_bot_proof = True
    members = await permission_member_snapshot(rest, parents.guild_id) if needs_bot_proof else ()
    role_bot_proof = {}
    for member in members:
        for role_id in getattr(member, "role_ids", ()):
            role_id = _as_int(role_id)
            role_bot_proof[role_id] = role_bot_proof.get(role_id, True) and getattr(member, "is_bot", False) is True
    bot_only_roles = {role_id for role_id, proven in role_bot_proof.items() if role_id and proven}
    for role_id, role in roles_by_id.items():
        role_permissions = hikari.Permissions(getattr(role, "permissions", 0))
        # Manage Threads bypasses private-thread membership. This readiness gate
        # applies only to new Desk-enabled private pairs, not historical public
        # pairs or the legacy runtime.
        if (parents.desk_permission_policy and role_id not in manage_thread_handler_roles | bot_only_roles
                and not (role_id in bot_role_ids and bool(getattr(role, "is_managed", False)))):
            for private_parent in (candidate,):
                effective = _effective_permissions(
                    guild_id=parents.guild_id, owner_id=owner_id,
                    member=type("RoleMember", (), {"id": 0, "role_ids": (role_id,)})(),
                    roles=roles, channel=private_parent,
                )
                if (not role_permissions & hikari.Permissions.ADMINISTRATOR
                        and effective & hikari.Permissions.VIEW_CHANNEL
                        and effective & hikari.Permissions.MANAGE_THREADS):
                    raise ThreadConfigurationError(
                        f"non-admin role {_configuration_name(role, '(unnamed role)')} can view all private ticket threads via Manage Threads in {_configuration_parent(private_parent, 'ticket')}"
                    )
        if role_id in {parents.guild_id, *manage_thread_handler_roles, *bot_only_roles}:
            continue
        if role_permissions & hikari.Permissions.ADMINISTRATOR:
            continue
        if role_id in bot_role_ids and bool(getattr(role, "is_managed", False)):
            continue
        effective = _effective_permissions(
            guild_id=parents.guild_id,
            owner_id=owner_id,
            member=type("RoleMember", (), {"id": 0, "role_ids": (role_id,)})(),
            roles=roles,
            channel=staff,
        )
        if (effective & hikari.Permissions.VIEW_CHANNEL
                and (not parents.desk_permission_policy or not effective & hikari.Permissions.MANAGE_THREADS)):
            raise ThreadConfigurationError(
                f"non-recruiter role {_configuration_name(role, '(unnamed role)')} can view the {_configuration_parent(staff, 'staff')}"
            )

    member_overwrite_ids: set[int] = set()
    overwrite_channels = (candidate, staff) if parents.desk_permission_policy else (staff,)
    overwrite_permissions = (hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.MANAGE_THREADS
                             if parents.desk_permission_policy else hikari.Permissions.VIEW_CHANNEL)
    overwrites = [overwrite for channel in overwrite_channels
                  for overwrite in _overwrite_values(getattr(channel, "permission_overwrites", ()))]
    for overwrite in overwrites:
        overwrite_id = _as_int(getattr(overwrite, "id", 0))
        overwrite_type = getattr(overwrite, "type", None)
        is_member = overwrite_type == hikari.PermissionOverwriteType.MEMBER
        if overwrite_type is None:
            is_member = overwrite_id not in roles_by_id
        if (
            is_member
            and overwrite_id
            and overwrite_id != _as_int(getattr(bot_member, "id", 0))
            and hikari.Permissions(getattr(overwrite, "allow", 0))
            & overwrite_permissions
        ):
            member_overwrite_ids.add(overwrite_id)

    for member_id in sorted(member_overwrite_ids):
        if member_id == owner_id:
            continue
        try:
            member = await rest.fetch_member(parents.guild_id, member_id)
        except hikari.NotFoundError:
            continue
        except Exception as error:
            raise ThreadConfigurationError(
                "staff parent member overwrites could not be inspected"
            ) from error
        role_ids = {_as_int(value) for value in getattr(member, "role_ids", ())}
        authorized_handler = bool(role_ids & manage_thread_handler_roles)
        authorized_bot = getattr(member, "is_bot", False) is True and bool(role_ids & bot_only_roles)
        authorized = authorized_handler or authorized_bot or any(
            hikari.Permissions(getattr(roles_by_id[role_id], "permissions", 0))
            & hikari.Permissions.ADMINISTRATOR
            for role_id in role_ids
            if role_id in roles_by_id
        )
        effective = _effective_permissions(
            guild_id=parents.guild_id,
            owner_id=owner_id,
            member=member,
            roles=roles,
            channel=staff,
        )
        candidate_effective = _effective_permissions(guild_id=parents.guild_id, owner_id=owner_id,
            member=member, roles=roles, channel=candidate)
        if (parents.desk_permission_policy and candidate_effective & hikari.Permissions.VIEW_CHANNEL
                and candidate_effective & hikari.Permissions.MANAGE_THREADS
                and not candidate_effective & hikari.Permissions.ADMINISTRATOR
                and not (authorized_handler or authorized_bot)):
            raise ThreadConfigurationError(
                f"non-admin member {_configuration_name(member, '(unnamed member)')} bypasses private membership in the {_configuration_parent(candidate, 'candidate')}")
        if (effective & hikari.Permissions.VIEW_CHANNEL
                and (not parents.desk_permission_policy or not effective & hikari.Permissions.MANAGE_THREADS)
                and not authorized):
            raise ThreadConfigurationError(
                f"non-recruiter member {_configuration_name(member, '(unnamed member)')} can view the {_configuration_parent(staff, 'staff')}"
            )

    if members:
        for member in members:
            if int(member.id) == bot_user_id:
                continue
            member_role_ids = {_as_int(value) for value in getattr(member, "role_ids", ())}
            authorized_handler = bool(member_role_ids & manage_thread_handler_roles)
            authorized_bot = getattr(member, "is_bot", False) is True and bool(member_role_ids & bot_only_roles)
            for label, channel in (("candidate", candidate),):
                effective = _effective_permissions(guild_id=parents.guild_id, owner_id=owner_id,
                    member=member, roles=roles, channel=channel)
                if (not effective & hikari.Permissions.ADMINISTRATOR
                        and effective & hikari.Permissions.VIEW_CHANNEL
                        and effective & hikari.Permissions.MANAGE_THREADS
                        and not (authorized_handler or authorized_bot)):
                    raise ThreadConfigurationError(
                        f"non-admin member {_configuration_name(member, '(unnamed member)')} bypasses private membership in the {_configuration_parent(channel, label)}")
    if applicant_user_id is not None:
        try:
            applicant = await rest.fetch_member(parents.guild_id, int(applicant_user_id))
        except (hikari.NotFoundError, hikari.ForbiddenError) as error:
            raise ThreadConfigurationError(
                "applicant is not an accessible member of the ticket guild"
            ) from error
        applicant_permissions = _effective_permissions(
            guild_id=parents.guild_id,
            owner_id=owner_id,
            member=applicant,
            roles=roles,
            channel=candidate,
        )
        required_applicant = (
            hikari.Permissions.VIEW_CHANNEL
            | hikari.Permissions.READ_MESSAGE_HISTORY
            | hikari.Permissions.SEND_MESSAGES_IN_THREADS
        )
        missing = required_applicant & ~applicant_permissions
        if missing:
            raise ThreadConfigurationError(
                "applicant is missing "
                f"{_permission_names(missing)} in the candidate parent"
            )
    return candidate, staff


def _recorded_permission_policy(state: Mapping[str, Any]) -> bool:
    """Use explicit receipt evidence; absent historical context keeps old mode.

    The old private flag is a fallback only. New receipts keep a separate mode
    because replacement-thread intent may legitimately turn that flag false.
    """
    if "desk_permission_policy" in state:
        value = state["desk_permission_policy"]
    else:
        value = state.get("staff_thread_private", False)
    if type(value) is not bool:
        raise ThreadConfigurationError("invalid stored Desk permission policy")
    return value


def _config_parents(config: Mapping[str, Any], kind: str, *, account_clan=None) -> tuple[int, int, int]:
    """Configured destination/notification role; no settings are rewritten."""
    from utils.ticket_access import account_role_value
    role = (_as_int(account_role_value(config, account_clan))
            if kind == "account" and account_clan in schema.RECRUIT_TICKET_TYPES
            else _as_int(config.get(f"{kind}_thread_recruiter_role")))
    if kind in schema.DESK_TICKET_TYPES:
        # 1334: only new Desk routing uses Main. Recovery reconstructs a local
        # config with Main set to the receipt's immutable recorded staff parent.
        return _as_int(config.get("desk_channel_id")), _as_int(config.get("main_staff_parent")), role
    return (_as_int(config.get(f"{kind}_candidate_parent")),
            _as_int(config.get(f"{kind}_staff_parent")), role)


def parents_from_config(config: Mapping[str, Any], guild_id: int, ticket_type: str, *, account_clan=None) -> ThreadParents:
    from utils.ticket_access import account_role_value
    if ticket_type not in schema.TICKET_TYPES:
        raise ThreadConfigurationError(f"unknown ticket type: {ticket_type!r}")
    target_guild = _as_int(config.get("ticket_target_guild_id"))
    if not target_guild:
        raise ThreadConfigurationError("missing ticket configuration: ticket_target_guild_id")
    if target_guild != int(guild_id):
        raise ThreadConfigurationError("thread ticketing is configured for a different guild")
    candidate_parent, staff_parent, recruiter_role = _config_parents(config, ticket_type, account_clan=account_clan)
    desk = ticket_type in schema.DESK_TICKET_TYPES
    role_key = (f"account_{account_clan}_thread_recruiter_role"
                if ticket_type == "account" and account_clan in schema.RECRUIT_TICKET_TYPES
                else f"{ticket_type}_thread_recruiter_role")
    missing = [label for label, value in (
        ("desk_channel_id" if desk else f"{ticket_type}_candidate_parent", candidate_parent),
        ("main_staff_parent" if desk else f"{ticket_type}_staff_parent", staff_parent),
        (role_key, recruiter_role)) if not value]
    if missing:
        raise ThreadConfigurationError("missing ticket configuration: " + ", ".join(missing))
    role_config = {kind: _as_int(config.get(f"{kind}_thread_recruiter_role"))
                   for kind in schema.TICKET_TYPES}
    role_config.update({f"account_{clan}": _as_int(account_role_value(config, clan))
                        for clan in schema.RECRUIT_TICKET_TYPES})
    role_config = {kind: role for kind, role in role_config.items() if role}
    shared_roles = set()
    for kind in schema.TICKET_TYPES:
        _, other_parent, other_role = _config_parents(config, kind)
        if other_parent == staff_parent and other_role:
            shared_roles.add(other_role)
    if _as_int(config.get("desk_channel_id")) and _as_int(config.get("main_staff_parent")) == staff_parent:
        shared_roles.update(role_config.get(f"account_{clan}", 0) for clan in schema.RECRUIT_TICKET_TYPES)
    shared_roles.update(_as_int(role) for role in config.get("_staff_parent_role_ids", ()) if _as_int(role))
    viewer_roles = tuple(sorted({_as_int(value) for value in config.get("ticket_staff_viewer_role_ids", ()) if _as_int(value)}))
    policy = config.get("_desk_permission_policy", bool(config.get("desk_channel_id")))
    if type(policy) is not bool:
        raise ThreadConfigurationError("invalid Desk permission policy")
    return ThreadParents(int(guild_id), candidate_parent, staff_parent, recruiter_role,
                         tuple(sorted(shared_roles - {0, recruiter_role})), viewer_roles,
                         tuple(sorted(role_config.items())), policy)


async def ensure_creation_indexes(mongo: MongoClient) -> None:
    global _creation_index_ready, _creation_index_failed
    global _creation_index_retry_at, _creation_index_last_error
    if _creation_index_ready and not testing_service.is_test_scope(mongo):
        return
    if (not testing_service.is_test_scope(mongo)
        and _creation_index_failed and time.monotonic() < _creation_index_retry_at):
        assert _creation_index_last_error is not None
        raise _creation_index_last_error
    try:
        # Install canonical uniqueness before the first Discord side effect.
        # This is the final guard against duplicate pairs if multiple bot
        # processes run.
        await ensure_canonical_ticket_store(mongo)
        with pymongo.timeout(30):
            await mongo.ticket_creation_state.create_index(
                "expires_at", expireAfterSeconds=0, name="ttl_expires_at"
            )
    except Exception as exc:
        # Only an outcome that needs operator repair is worth caching; a
        # transient Atlas outage must not block ticket intake for the retry
        # window after Mongo has already recovered. See
        # store.is_cacheable_index_error.
        if not testing_service.is_test_scope(mongo) and store.is_cacheable_index_error(exc):
            _creation_index_failed = True
            _creation_index_retry_at = time.monotonic() + CREATION_INDEX_RETRY_SECONDS
            _creation_index_last_error = exc
        raise
    if not testing_service.is_test_scope(mongo):
        _creation_index_ready = True
    if not testing_service.is_test_scope(mongo):
        _creation_index_failed = False
        _creation_index_last_error = None


async def ensure_canonical_ticket_store(mongo: MongoClient) -> None:
    """Install indexes on the thread runtime's fixed authoritative store."""
    if testing_service.is_test_scope(mongo):
        await store._install_indexes(mongo)
    else:
        await store.ensure_indexes(mongo)


async def reserve_ticket_number(mongo: MongoClient, ticket_type: str) -> int:
    """Use the cross-runtime allocator shared with the legacy runtime."""
    if ticket_type not in schema.TICKET_TYPES:
        raise ThreadConfigurationError("unsupported ticket type")
    if testing_service.is_test_scope(mongo):
        return await testing_service.reserve_test_ticket_number(mongo)
    return await ticket_runtime.reserve_ticket_number(mongo, ticket_type)


async def _claim_creation(
    mongo: MongoClient,
    *,
    guild_id: int,
    user_id: int,
    username: str,
    display_name: str | None,
    ticket_type: str,
    parents: ThreadParents,
    open_slot_claim: ticket_runtime.SlotClaim,
    now: datetime,
    opened_by: int | None = None,
    account_clan: str | None = None,
) -> tuple[str, dict, bool]:
    """Acquire or resume a reusable applicant lease."""
    await ensure_creation_indexes(mongo)
    collection = mongo.ticket_creation_state
    creation_id = _creation_id(guild_id, user_id, ticket_type)
    slot = _validated_open_slot_claim(
        open_slot_claim,
        guild_id=guild_id,
        user_id=user_id,
        ticket_type=ticket_type,
    )
    owner = uuid.uuid4().hex
    test_window = await testing_service.active_window(mongo) if testing_service.is_test_scope(mongo) else None
    if testing_service.is_test_scope(mongo) and test_window is None:
        raise ThreadConfigurationError("ticket test window is closed")
    base = {
        "schema_version": 2,
        "kind": "thread_ticket_creation",
        "mode": testing_service.MODE if testing_service.is_test_scope(mongo) else "live",
        "cleanup_at": test_window.get("cleanup_at") if test_window else None,
        "window_generation": test_window.get("generation") if test_window else None,
        "guild_id": int(guild_id),
        "user_id": int(user_id),
        "username": username,
        "display_name": display_name or username,
        "ticket_type": ticket_type,
        "candidate_parent_id": parents.candidate_parent_id,
        "staff_parent_id": parents.staff_parent_id,
        "recruiter_role_id": parents.recruiter_role_id,
        "shared_staff_role_ids": list(parents.shared_staff_role_ids),
        "staff_viewer_role_ids": list(parents.staff_viewer_role_ids),
        "staff_role_config": dict(parents.staff_role_config),
        "desk_permission_policy": parents.desk_permission_policy,
        "route": ticket_runtime.ROUTE_THREAD,
        "runtime": ticket_runtime.THREAD_RUNTIME,
        "open_slot_id": str(slot["_id"]),
        "creation_workflow_id": str(slot["workflow_id"]),
        "rollout_revision": int(slot["rollout_revision"]),
        "state": "creating",
        "lease_owner": owner,
        "lease_until": now + CREATION_LEASE,
        "updated_at": now,
    }

    if account_clan is not None:
        base["account_clan"] = schema.account_clan(account_clan, required=True)
    if opened_by is not None:
        base["opened_by"] = int(opened_by)

    while True:
        current = await collection.find_one({"_id": creation_id})
        if current is None:
            try:
                await collection.insert_one({"_id": creation_id, "created_at": now, **base})
                return owner, {"_id": creation_id, "created_at": now, **base}, False
            except DuplicateKeyError:
                continue

        if current.get("mode", "live") != base["mode"]:
            raise ThreadConfigurationError("ticket creation mode cannot change during recovery")
        if testing_service.is_test_scope(mongo) and current.get("window_generation") != base["window_generation"]:
            raise ThreadConfigurationError("ticket creation belongs to another test window")
        if testing_service.is_test_scope(mongo) and current.get("cleanup_at") is not None:
            base["cleanup_at"] = current["cleanup_at"]
        if current.get("state") == "complete":
            result = await collection.update_one(
                {"_id": creation_id, "state": "complete", "ticket_id": current.get("ticket_id")},
                {
                    "$set": base,
                    "$unset": {
                        **({"opened_by": ""} if opened_by is None else {}),
                        "ticket_id": "",
                        "ticket_number": "",
                        "candidate_thread_id": "",
                        "staff_thread_id": "",
                        "candidate_name": "",
                        "staff_name": "",
                        "completed_at": "",
                        "expires_at": "",
                        "delivery": "",
                        "last_error": "",
                    },
                },
            )
            if getattr(result, "matched_count", 0):
                return owner, {"_id": creation_id, **base}, False
            continue

        # A retry keeps the original permission contract, even if configuration
        # changed or a missing private half now has public replacement intent.
        retry_policy = _recorded_permission_policy(current)
        bound = bool(
            current.get("ticket_number")
            or current.get("candidate_thread_id")
            or current.get("staff_thread_id")
        )
        if bound:
            stored_binding = (
                _as_int(current.get("guild_id")),
                _as_int(current.get("candidate_parent_id")),
                _as_int(current.get("staff_parent_id")),
                _as_int(current.get("recruiter_role_id")),
            )
            requested_binding = (
                int(guild_id),
                parents.candidate_parent_id,
                parents.staff_parent_id,
                parents.recruiter_role_id,
            )
            if stored_binding != requested_binding:
                raise ThreadConfigurationError(
                    "an unfinished ticket is bound to its original validated thread parents"
                )
        stored_slot = current.get("open_slot_id")
        stored_workflow = current.get("creation_workflow_id")
        if (
            (stored_slot and str(stored_slot) != str(slot["_id"]))
            or (stored_workflow and str(stored_workflow) != str(slot["workflow_id"]))
            or current.get("route") not in {None, ticket_runtime.ROUTE_THREAD}
        ):
            raise ThreadConfigurationError(
                "an unfinished ticket is bound to a different shared slot"
            )

        lease_until = _aware(current.get("lease_until"))
        if lease_until is not None and lease_until > now:
            raise ThreadCreationBusy("this ticket is already being created")
        if current.get("opened_by") is not None:
            base["opened_by"] = current["opened_by"]
        else:
            base.pop("opened_by", None)
        resumed = bool(current.get("ticket_number") or current.get("candidate_thread_id"))
        claimed = await collection.find_one_and_update(
            {
                "_id": creation_id,
                "state": {"$ne": "complete"},
                "$or": [
                    {"lease_until": {"$lte": now}},
                    {"lease_until": {"$exists": False}},
                ],
            },
            {"$set": {**base, "desk_permission_policy": retry_policy, "last_resumed_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if claimed is not None:
            return owner, claimed, resumed


async def _state_update(mongo: MongoClient, creation_id: str, owner: str, **fields: Any) -> dict:
    now = utcnow()
    result = await mongo.ticket_creation_state.find_one_and_update(
        {"_id": creation_id, "lease_owner": owner, "state": {"$ne": "complete"}},
        {"$set": {**fields, "updated_at": now, "lease_until": now + CREATION_LEASE}},
        return_document=ReturnDocument.AFTER,
    )
    if result is None:
        raise ThreadCreationBusy("ticket creation lease was lost")
    return result


async def _collect_rest_iterator(iterator) -> list:
    """Collect a Hikari LazyIterator while retaining lightweight test doubles."""
    collect = getattr(iterator, "collect", None)
    if callable(collect):
        return list(await collect(list))
    to_list = getattr(iterator, "to_list", None)
    if callable(to_list):
        return list(await to_list())
    return list(await iterator)


async def _find_named_thread(
    rest: hikari.api.RESTClient,
    *,
    guild_id: int,
    parent_id: int,
    name: str,
    private: bool,
    expected_owner_id: int,
) -> Any | None:
    active = await rest.fetch_active_threads(guild_id)
    matches = [
        item
        for item in active
        if _as_int(getattr(item, "parent_id", 0)) == parent_id
        # Name discovery is intentionally exact.  A status-prefixed sibling
        # must never be selected merely because it shares a canonical suffix.
        and str(getattr(item, "name", "")) == name
    ]
    for item in matches:
        _validate_recovered_thread(
            item,
            guild_id=guild_id,
            parent_id=parent_id,
            name=name,
            private=private,
            expected_owner_id=expected_owner_id,
        )
    archived_iter = (
        rest.fetch_private_archived_threads(parent_id)
        if private
        else rest.fetch_public_archived_threads(parent_id)
    )
    archived = await _collect_rest_iterator(archived_iter)
    for item in archived:
        if str(getattr(item, "name", "")) != name:
            continue
        _validate_recovered_thread(
            item,
            guild_id=guild_id,
            parent_id=parent_id,
            name=name,
            private=private,
            expected_owner_id=expected_owner_id,
        )
        if all(
            _as_int(getattr(item, "id", 0)) != _as_int(getattr(found, "id", 0))
            for found in matches
        ):
            matches.append(item)
    if len(matches) > 1:
        raise ThreadTicketError(f"multiple destination threads match {name!r}; creation is blocked")
    return matches[0] if matches else None


def _validate_recovered_thread(
    thread: Any,
    *,
    guild_id: int,
    parent_id: int,
    name: str,
    private: bool,
    expected_owner_id: int,
) -> None:
    """Bind a recovered Discord thread to its complete durable identity."""
    if _as_int(getattr(thread, "guild_id", 0)) != int(guild_id):
        raise ThreadTicketError("recovered destination thread is in the wrong guild")
    if _as_int(getattr(thread, "parent_id", 0)) != int(parent_id):
        raise ThreadTicketError("recovered destination thread has the wrong parent")
    expected_type = (
        hikari.ChannelType.GUILD_PRIVATE_THREAD
        if private
        else hikari.ChannelType.GUILD_PUBLIC_THREAD
    )
    if getattr(thread, "type", None) != expected_type:
        raise ThreadTicketError("recovered destination thread has the wrong thread type")
    if str(getattr(thread, "name", "")) not in _name_variants(name):
        raise ThreadTicketError("recovered destination thread has the wrong name")
    if _as_int(getattr(thread, "owner_id", 0)) != int(expected_owner_id):
        raise ThreadTicketError("recovered destination thread has the wrong owner")


async def _fetch_or_recover_thread(
    rest: hikari.api.RESTClient,
    *,
    thread_id: int,
    guild_id: int,
    parent_id: int,
    name: str,
    private: bool,
    expected_owner_id: int,
) -> Any | None:
    if thread_id:
        try:
            channel = await rest.fetch_channel(thread_id)
        except hikari.NotFoundError:
            channel = None
        if channel is not None:
            _validate_recovered_thread(
                channel,
                guild_id=guild_id,
                parent_id=parent_id,
                name=name,
                private=private,
                expected_owner_id=expected_owner_id,
            )
            return channel
    return await _find_named_thread(
        rest,
        guild_id=guild_id,
        parent_id=parent_id,
        name=name,
        private=private,
        expected_owner_id=expected_owner_id,
    )


async def _unarchive_if_needed(rest: hikari.api.RESTClient, thread: Any) -> Any:
    needs_unlock = bool(getattr(thread, "is_locked", False))
    if bool(getattr(thread, "is_archived", False)):
        edited = await rest.edit_channel(
            thread.id, archived=False, reason="Resuming ticket creation"
        )
        thread = edited or thread
    if needs_unlock or bool(getattr(thread, "is_locked", False)):
        edited = await rest.edit_channel(
            thread.id, locked=False, reason="Resuming ticket creation"
        )
        thread = edited or thread
    return thread


async def _quarantine_incomplete_creation_threads(
    rest: hikari.api.RESTClient,
    threads: Iterable[Any | None],
) -> None:
    """Best-effort quarantine for destination threads that are safe to resume."""
    for thread in threads:
        if thread is None:
            continue
        try:
            await rest.edit_channel(
                thread.id,
                locked=True,
                archived=True,
                reason="Quarantining incomplete ticket creation for safe resume",
            )
        except Exception:
            _log.exception("failed to quarantine incomplete ticket thread %s", thread.id)


async def _mark_interrupted_creation_retry(
    mongo: MongoClient,
    state: Mapping[str, Any],
    owner: str,
    error: BaseException,
) -> None:
    """Release one owned creation lease without masking the workflow failure."""
    try:
        await mongo.ticket_creation_state.update_one(
            {"_id": state["_id"], "lease_owner": owner},
            {
                "$set": {
                    "state": "retry",
                    "last_error": type(error).__name__,
                    "updated_at": utcnow(),
                },
                "$unset": {
                    "lease_owner": "",
                    "lease_until": "",
                    "expires_at": "",
                },
            },
        )
    except Exception:
        _log.exception("failed to release interrupted ticket creation %s", state.get("_id"))


async def _cleanup_interrupted_creation(
    *,
    rest: hikari.api.RESTClient,
    mongo: MongoClient,
    state: Mapping[str, Any],
    owner: str,
    threads: Iterable[Any | None],
    error: BaseException,
) -> None:
    await _quarantine_incomplete_creation_threads(rest, threads)
    await _mark_interrupted_creation_retry(mongo, state, owner, error)


PERMISSION_MEMBER_SCAN_LIMIT = 10000


async def permission_member_snapshot(rest, guild_id):
    """Bounded permission-only evidence for bot-role waivers; never invites members."""
    members = []
    async with asyncio.timeout(30):
        async for member in rest.fetch_members(guild_id).limit(PERMISSION_MEMBER_SCAN_LIMIT + 1):
            members.append(member)
    if len(members) > PERMISSION_MEMBER_SCAN_LIMIT:
        raise ThreadConfigurationError("permission membership scan exceeded its safe bound")
    return members


async def _ensure_live_thread_pair(
    *,
    rest: hikari.api.RESTClient,
    mongo: MongoClient,
    state: dict,
    owner: str,
    bot_user_id: int,
) -> tuple[Any, Any, dict]:
    creation_id = state["_id"]
    ticket_number = state.get("ticket_number")
    if not ticket_number:
        ticket_number = await reserve_ticket_number(mongo, state["ticket_type"])
        candidate_name, staff_name = await thread_names_for_ticket(mongo, {
            "ticket_type": state["ticket_type"], "ticket_number": ticket_number,
            "username": state["username"], "status": "open",
            "user_id": state.get("user_id"), "player_tags": state.get("player_tags") or (),
            "mode": state.get("mode"), "account_clan": state.get("account_clan"),
        })
        state = await _state_update(
            mongo,
            creation_id,
            owner,
            ticket_number=ticket_number,
            candidate_name=candidate_name,
            staff_name=staff_name,
        )
    candidate_name = state.get("candidate_name") or thread_names(
        state["ticket_type"], ticket_number, state["username"],
        test=state.get("mode") == testing_service.MODE,
        account_clan=state.get("account_clan"),
    )[0]
    staff_name = state.get("staff_name") or thread_names(
        state["ticket_type"], ticket_number, state["username"],
        test=state.get("mode") == testing_service.MODE,
        account_clan=state.get("account_clan"),
    )[1]

    candidate = staff = None
    try:
        candidate = await _fetch_or_recover_thread(
            rest,
            thread_id=_as_int(state.get("candidate_thread_id")),
            guild_id=state["guild_id"],
            parent_id=state["candidate_parent_id"],
            name=candidate_name,
            private=True,
            expected_owner_id=bot_user_id,
        )
        if candidate is None:
            candidate = await rest.create_thread(
                state["candidate_parent_id"],
                hikari.ChannelType.GUILD_PRIVATE_THREAD,
                candidate_name,
                auto_archive_duration=AUTO_ARCHIVE_MINUTES,
                invitable=False,
                reason=f"{state['ticket_type'].upper()} ticket {ticket_number}",
            )
        candidate = await _unarchive_if_needed(rest, candidate)
        state = await _state_update(
            mongo, creation_id, owner, candidate_thread_id=int(candidate.id)
        )
        await rest.add_thread_member(candidate.id, state["user_id"])

        staff = await _fetch_or_recover_thread(
            rest,
            thread_id=_as_int(state.get("staff_thread_id")),
            guild_id=state["guild_id"],
            parent_id=state["staff_parent_id"],
            name=staff_name,
            private=bool(state.get("staff_thread_private")),
            expected_owner_id=bot_user_id,
        )
        if staff is None:
            if state.get("staff_thread_private"):
                # The recorded private half was definitively absent. Persist the
                # replacement type before Discord: a lost response must recover
                # the accepted public thread, including after it is archived.
                state = await _state_update(
                    mongo, creation_id, owner, staff_thread_private=False,
                    desk_permission_policy=_recorded_permission_policy(state),
                )
            staff = await rest.create_thread(
                state["staff_parent_id"],
                hikari.ChannelType.GUILD_PUBLIC_THREAD,
                staff_name,
                auto_archive_duration=AUTO_ARCHIVE_MINUTES,
                reason=f"Recruiter workspace for {state['ticket_type'].upper()} ticket {ticket_number}",
            )
        staff = await _unarchive_if_needed(rest, staff)
        state = await _state_update(mongo, creation_id, owner, staff_thread_id=int(staff.id))
        return candidate, staff, state
    except asyncio.CancelledError:
        await _quarantine_incomplete_creation_threads(rest, (candidate, staff))
        raise
    except Exception:
        await _quarantine_incomplete_creation_threads(rest, (candidate, staff))
        raise


async def _message_marker_exists(
    rest: hikari.api.RESTClient,
    channel_id: int,
    marker: str,
    *,
    is_match: Callable[[Any], bool] | None = None,
) -> bool:
    """True if a prior delivery for ``marker`` is already in the channel.

    Matched by the legacy ``-# {marker}`` bookkeeping line, kept so an
    already-open ticket's earlier message is still recognised. ``is_match``
    adds a structural fallback (e.g. the bot's own fixed card title) for
    callers that no longer post that line at all.
    """

    return await _find_marker_message(rest, channel_id, marker, is_match=is_match) is not None


async def _find_marker_message(
    rest: hikari.api.RESTClient,
    channel_id: int,
    marker: str,
    *,
    is_match: Callable[[Any], bool] | None = None,
) -> Any | None:
    """Return the prior delivery for ``marker``, or None (see `_message_marker_exists`)."""

    messages = await _collect_rest_iterator(rest.fetch_messages(channel_id))

    def contains(component: Any) -> bool:
        if marker in str(getattr(component, "content", "") or ""):
            return True
        return any(contains(child) for child in getattr(component, "components", ()) or ())

    for message in messages:
        if marker in (getattr(message, "content", "") or ""):
            return message
        if any(contains(component) for component in getattr(message, "components", ()) or ()):
            return message
        if is_match is not None and is_match(message):
            return message
    return None


async def _send_once(
    rest: hikari.api.RESTClient,
    channel_id: int,
    marker: str,
    content: str,
    *,
    user_mentions: bool | Sequence[int] = False,
    role_mentions: bool | Sequence[int] = False,
    post_marker: bool = True,
    is_match: Callable[[Any], bool] | None = None,
) -> None:
    if await _message_marker_exists(rest, channel_id, marker, is_match=is_match):
        return
    await rest.create_message(
        channel_id,
        content=f"{content}\n-# {marker}" if post_marker else content,
        mentions_everyone=False,
        user_mentions=user_mentions,
        role_mentions=role_mentions,
    )


async def _send_components_once(
    rest: hikari.api.RESTClient,
    channel_id: int,
    marker: str,
    components: Sequence,
    *,
    user_mentions: bool | Sequence[int] = False,
    role_mentions: bool | Sequence[int] = False,
    post_marker: bool = True,
    is_match: Callable[[Any], bool] | None = None,
) -> None:
    """Deliver one recoverable Components V2 opening card.

    ``post_marker`` controls whether a hidden ``-# {marker}`` bookkeeping
    line is appended; callers with a structural title to fall back on
    (``is_match``) pass ``post_marker=False`` so nothing is posted to
    Discord for bookkeeping. A card posted before this existed still
    carries the old marker line and is still recognised (see
    `_message_marker_exists`).
    """

    if await _message_marker_exists(rest, channel_id, marker, is_match=is_match):
        return
    await rest.create_message(
        channel_id,
        components=(
            list(components) if not post_marker
            else [*components, Text(content=f"-# {marker}")]
        ),
        flags=hikari.MessageFlag.IS_COMPONENTS_V2,
        mentions_everyone=False,
        user_mentions=user_mentions,
        role_mentions=role_mentions,
    )


def _ticket_account_snapshot(ticket: Mapping[str, Any] | None):
    """Thin presentation adapter over the account-sync ticket snapshot."""

    if not ticket:
        return None
    from extensions.commands.tickets.account_sync import snapshot_from_ticket

    return snapshot_from_ticket(ticket)


def _candidate_account_copy(ticket: Mapping[str, Any] | None) -> str:
    snapshot = _ticket_account_snapshot(ticket)
    if snapshot is None or snapshot.state == "pending":
        return (
            "### 🔄 Linked Clash accounts\n"
            "Your linked accounts are being checked automatically. You do not need "
            "to reopen this ticket."
        )
    if snapshot.state == "failed":
        return (
            "### ⚠️ Linked Clash accounts\n"
            "The account service could not be reached. Nothing was treated as "
            "unlinked; staff will retry the check automatically."
        )
    if snapshot.state == "empty":
        return (
            "### 🔗 No linked accounts found\n"
            "Please link your Clash accounts through ClashKing or ClashPerk `/link`. Staff can "
            "also help privately. Your complete account list will be checked again "
            "before a decision."
        )
    count = len(snapshot.current_accounts)
    noun = "account" if count == 1 else "accounts"
    return (
        "### ✅ Linked Clash accounts found\n"
        f"We found **{count} linked {noun}**. The list will be checked again before "
        "a decision so newly linked accounts are included automatically."
    )


# Fixed card text used to identify the opening cards structurally, instead
# of a hidden marker line. Kept independent of the ticket type interpolated
# into the middle of each title.
_CANDIDATE_WELCOME_TITLE_PREFIX = "## 👋 Welcome to your "
_CANDIDATE_WELCOME_TITLE_SUFFIX = " interest ticket"
_STAFF_OPENING_TITLE_PREFIX = "## 🔒 "
_STAFF_OPENING_TITLE_INFIX = " recruiter workspace · #"
_DESK_OPENING_TITLE_INFIX = " staff workspace · #"
# Warrior Desk requests: (welcome title, welcome body). No "ticket" or "support".
_DESK_WELCOME = {
    "account": ("## ➕ Add another account", "Answer here. Staff check your accounts."),
    "staff": ("## 💬 Contact staff", "Tell us what you need. Staff reply here."),
}
# One line per question; add a line here to ask more.
ACCOUNT_QUESTIONS = (
    "How many accounts do you want to add?",
    "Send the player tag of each account.",
)
_ACCOUNT_QUESTIONNAIRE_TITLE = "## **Add another account questions**"

# Recruiter talking-point messages, carried over byte-for-byte from the
# legacy channel ticket system (`extensions/commands/tickets_legacy/handlers.py`,
# read-only). Posted as plain `content=` messages into the STAFF thread,
# right after the staff opening card. The role line drops legacy's
# second, legacy-server-only role mention; the staff opening card already
# pings the recruiter role in its notification line, so this one does not
# ping a second time.
_STAFF_TALKING_POINTS_HOW_HEARD_MAIN = ticket_staff_content.defaults("main")["sections"]["how_heard"]["body"]
_STAFF_TALKING_POINTS_HOW_HEARD_FWA = ticket_staff_content.defaults("fwa")["sections"]["how_heard"]["body"]
_STAFF_TALKING_POINTS_HOOK = ticket_staff_content.HOOK
_STAFF_TALKING_POINTS_FWA_DONATIONS = ticket_staff_content.DONATIONS


def _bot_authored_content_match(bot_id: int, content: str) -> Callable[[Any], bool]:
    """`is_match` factory for a plain-content talking-point message.

    Recognises a prior delivery structurally (this exact text, from the
    bot) instead of a hidden marker line, matching how the opening cards
    are recognised on a retried delivery.
    """

    def match(message: Any) -> bool:
        return (
            int(getattr(getattr(message, "author", None), "id", 0)) == bot_id
            and (getattr(message, "content", "") or "") == content
        )

    return match


def _component_title_matches(
    component: Any, *, prefix: str, suffix: str = "", infix: str = "",
) -> bool:
    content = str(getattr(component, "content", "") or "")
    if (
        content.startswith(prefix)
        and (not suffix or content.endswith(suffix))
        and (not infix or infix in content)
    ):
        return True
    return any(
        _component_title_matches(child, prefix=prefix, suffix=suffix, infix=infix)
        for child in getattr(component, "components", ()) or ()
    )


def _is_candidate_welcome_card(message: Any) -> bool:
    """True if this message is the candidate thread's own welcome card."""

    return any(
        _component_title_matches(
            component,
            prefix=_CANDIDATE_WELCOME_TITLE_PREFIX,
            suffix=_CANDIDATE_WELCOME_TITLE_SUFFIX,
        )
        or any(
            _component_title_matches(component, prefix=title)
            for title, _body in _DESK_WELCOME.values()
        )
        for component in getattr(message, "components", ()) or ()
    )


def _is_staff_opening_card(message: Any) -> bool:
    """True if this message is the staff thread's own opening card."""

    return any(
        _component_title_matches(
            component,
            prefix=_STAFF_OPENING_TITLE_PREFIX,
            infix=infix,
        )
        for infix in (_STAFF_OPENING_TITLE_INFIX, _DESK_OPENING_TITLE_INFIX)
        for component in getattr(message, "components", ()) or ()
    )


def _candidate_welcome_components(ticket: Mapping[str, Any]) -> list:
    ticket_type = str(ticket.get("ticket_type") or "main").upper()
    user_id = _as_int(ticket.get("user_id"))
    if ticket.get("ticket_type") in schema.DESK_TICKET_TYPES:
        title, body = _DESK_WELCOME[ticket["ticket_type"]]
        return [Container(
            accent_color=WU_GOLD,
            components=[
                Text(content=title),
                *([Text(content="🧪 TEST MODE — this is a simulated request.")]
                  if testing_service.is_test_ticket(ticket) else []),
                Text(content=body),
            ],
        )]
    return [Container(
        accent_color=WU_GOLD,
        components=[
            Text(content=f"## 👋 Welcome to your {ticket_type} interest ticket"),
            *([Text(content="🧪 TEST MODE — this is a simulated ticket; no live application is created.")]
              if testing_service.is_test_ticket(ticket) else []),
            Text(content=(
                "Thank you for your interest in Warriors United. "
                "A recruiter will reply soon. Please answer the questions below "
                "while you wait."
            )),
        ],
    )]


def _staff_opening_components(ticket: Mapping[str, Any]) -> list:
    ticket_type = str(ticket.get("ticket_type") or "main").upper()
    ticket_number = int(ticket.get("ticket_number") or 0)
    public_id = _as_int(
        (ticket.get("location") or {}).get("id") or ticket.get("channel_id")
    )
    recruiter_role = _as_int(ticket.get("recruiter_role_id"))
    if testing_service.is_test_ticket(ticket):
        recruiter_role = 0
    raw_username = ticket.get("username") or "unknown"
    username = _safe_markdown(raw_username, limit=80)
    display_name = _safe_markdown(
        ticket.get("display_name") or raw_username, limit=80
    )
    user_id = _as_int(ticket.get("user_id"))
    desk = ticket.get("ticket_type") in schema.DESK_TICKET_TYPES
    notification = (
        f"<@&{recruiter_role}> a member opened a request."
        if recruiter_role and desk else
        "A member opened a request."
        if desk and not testing_service.is_test_ticket(ticket) else
        f"<@&{recruiter_role}> a new applicant is ready for review."
        if recruiter_role else
        "A test applicant is ready for a simulated review."
        if testing_service.is_test_ticket(ticket) else
        "A new applicant is ready for recruiter review."
    )
    return [Container(
        accent_color=WU_GOLD,
        components=[
            Text(content=f"## 🔒 {ticket_type} {'staff' if desk else 'recruiter'} workspace · #{testing_service.number_label(ticket_number) if testing_service.is_test_ticket(ticket) else ticket_number}"),
            Text(content=notification),
            Separator(divider=True),
            Text(content=(
                f"**{'Member' if desk else 'Candidate'}:** {display_name} (`{username}`)\n"
                f"**Discord ID:** `{user_id}`\n"
                f"**{'Request' if desk else 'Candidate'} thread:** <#{public_id}>"
            )),
            Text(content=(
                "🧪 **TEST MODE:** Selected testers may see both test spaces. "
                "Decisions here do not affect live applications."
                if testing_service.is_test_ticket(ticket) else
                "⚠️ **Staff-only:** The member cannot see this thread. "
                "Do not mention or add them here."
                if desk else
                "⚠️ **Recruiter-only:** The candidate cannot see this thread. "
                "Do not mention or add them here."
            )),
            ActionRow(components=[LinkButton(
                label="Open request" if desk else "Open Recruit Ticket",
                url=f"https://discord.com/channels/{_as_int(ticket.get('guild_id'))}/{public_id}",
                emoji=hikari.CustomEmoji.parse("<:open_new:1553091643639468213>"),
            )]),
            *([ActionRow(components=[hikari.impl.InteractiveButtonBuilder(
                style=hikari.ButtonStyle.PRIMARY,
                custom_id=f"ticket_v2_test_detail:{ticket['_id']}",
                label="Review test ticket",
            )])] if testing_service.is_test_ticket(ticket) else []),
        ],
    )]


def _questionnaire_components(
    ticket_type: str,
    guild_icon_url: str | None,
    *,
    ticket: Mapping[str, Any] | None = None,
) -> list:
    if ticket_type == "account":
        return [Container(
            accent_color=WU_GOLD,
            components=[
                *([Text(content="🧪 TEST MODE — practice form; answers stay in the isolated test database.")]
                  if ticket is not None and testing_service.is_test_ticket(ticket) else []),
                Text(content=_ACCOUNT_QUESTIONNAIRE_TITLE),
                Text(content="\n".join(
                    f"{number}. {question}"
                    for number, question in enumerate(ACCOUNT_QUESTIONS, start=1)
                )),
            ],
        )]
    logo = guild_icon_url or "assets/branding/logo/WU_Logo.png"
    is_fwa = ticket_type == "fwa"
    title = (
        "## **Warriors United FWA Clan Entry Ticket**"
        if is_fwa
        else "## **Warriors United Main Clan Entry Ticket**"
    )
    questions = (
        "1) Your in-game name and player tag\n"
        "2) Your age, time zone, and country\n"
        "3) Do you have multiple accounts?\n"
        "4) If yes, list every player tag.\n"
        "5) What are you looking for in a clan?"
        + (
            "\n6) Are you familiar with LazyCWL and the daily FWA process?"
            if is_fwa
            else ""
        )
    )
    hero = "assets/tickets/static/WU_FWA_Ticket.jpg" if is_fwa else logo
    return [
        Container(
            accent_color=WU_GOLD,
            components=[
                Section(
                    components=[
                        *([Text(content="🧪 TEST MODE — practice form; answers stay in the isolated test database.")]
                          if ticket is not None and testing_service.is_test_ticket(ticket) else []),
                        Text(content=title), Text(content=questions),
                    ],
                    accessory=Thumbnail(media=logo),
                ),
                Separator(divider=True),
                Media(items=[MediaItem(media=hero)]),
                Text(content="-# A recruiter will reply as soon as possible."),
            ],
        )
    ]


async def _questionnaire_exists(
    rest: hikari.api.RESTClient,
    channel_id: int,
    ticket_type: str,
) -> bool:
    needle = (
        "Add another account questions"
        if ticket_type == "account"
        else "Warriors United FWA Clan Entry Ticket"
        if ticket_type == "fwa"
        else "Warriors United Main Clan Entry Ticket"
    )
    def contains(component: Any) -> bool:
        if needle in str(getattr(component, "content", "")):
            return True
        return any(contains(child) for child in getattr(component, "components", ()) or ())

    messages = await _collect_rest_iterator(rest.fetch_messages(channel_id))
    return any(
        any(contains(component) for component in getattr(message, "components", ()) or ())
        for message in messages
    )


async def _notify_candidate_recruiters(
    rest: hikari.api.RESTClient, ticket: Mapping[str, Any], *, bot_id: int,
) -> None:
    """Mention the recruiter role once and pin that message.

    Discord handles thread subscriptions. A retried delivery finds the
    existing ping and pins it if an earlier attempt stopped before the pin.
    """
    if testing_service.is_test_ticket(ticket) or not ticket.get("candidate_recruiter_notification"):
        return
    role_id = _as_int(ticket.get("recruiter_role_id"))
    if not role_id:
        return
    channel_id = _as_int(ticket.get("location", {}).get("id") or ticket.get("channel_id"))
    marker = f"ticket-setup:{channel_id}:candidate-recruiters"
    old_content = f"<@&{role_id}> — a new applicant ticket is ready for your review."
    content = f"<@&{role_id}> a member opened a request." if ticket.get("ticket_type") in schema.DESK_TICKET_TYPES else old_content
    current_match = _bot_authored_content_match(bot_id, content)
    legacy_match = _bot_authored_content_match(bot_id, old_content)
    def match(message):
        return current_match(message) or legacy_match(message)
    message = await _find_marker_message(rest, channel_id, marker, is_match=match)
    if message is None:
        message = await rest.create_message(
            channel_id,
            content=content,
            mentions_everyone=False,
            user_mentions=False,
            role_mentions=[role_id],
        )
    await _pin_recruiter_ping(rest, channel_id, message)


async def _pin_recruiter_ping(
    rest: hikari.api.RESTClient, channel_id: int, message: Any,
) -> None:
    """Pin the recruiter ping; a failed pin never blocks the ticket."""
    if bool(getattr(message, "is_pinned", False)):
        return
    try:
        await rest.pin_message(channel_id, message)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # The ping is delivered; the pin is optional.
        _log.warning(
            "Could not pin the recruiter ping %s in ticket thread %s "
            "(the bot needs Pin Messages in the candidate parent): %s",
            getattr(message, "id", None), channel_id, exc,
        )


async def _notify_opening_member_once(rest, mongo, ticket, *, bot_id):
    """One plain owner mention, with a permanent at-most-once storage claim."""
    user_id = _as_int(ticket.get("user_id"))
    channel_id = _as_int((ticket.get("location") or {}).get("id") or ticket.get("channel_id"))
    current = await store.find_one(mongo,{"_id":ticket["_id"],"guild_id":ticket["guild_id"],
        "user_id":user_id,"location.id":channel_id})
    if current is None:
        raise ThreadTicketError("The member notification is not bound to its canonical ticket.")
    receipt = current.get("opening_member_notification")
    if receipt and receipt.get("state") != "pending":
        return  # Sent, legacy-confirmed, or uncertain: never replay.
    mention = f"<@{user_id}>"
    noun = "request" if ticket.get("ticket_type") in schema.DESK_TICKET_TYPES else "ticket"
    text = f"{mention} Your {noun} is here."
    # Failure to read history is not proof that no notification was delivered.
    messages = await _collect_rest_iterator(rest.fetch_messages(channel_id))
    for message in messages:
        if _as_int(getattr(getattr(message,"author",None),"id",0)) != bot_id:
            continue
        prior_plain = getattr(message,"content","") == text
        prior_v2 = _is_candidate_welcome_card(message) and any(
            mention in str(getattr(component,"content","") or "")
            for component in _walk_message_components(getattr(message,"components",()) or ()))
        if prior_plain or prior_v2:
            await store.claim_member_opening_notification(mongo,ticket,legacy_message_id=_as_int(getattr(message,"id",0)))
            return
    if not receipt:
        return  # Historical rows never gain a new notification from missing history.
    if not await store.claim_member_opening_notification(mongo,ticket):
        return
    try:
        message = await rest.create_message(channel_id,content=text,user_mentions=[user_id],
            role_mentions=False,mentions_everyone=False)
        if not _as_int(getattr(message,"id",0)):
            raise ThreadTicketError("Member notification acceptance was not confirmed.")
        await store.finish_member_opening_notification(mongo,ticket,message.id)
    except asyncio.CancelledError:
        raise  # The attempted claim remains; restart cannot replay it.
    except Exception as exc:
        _log.warning("Member notification not confirmed ticket=%s error=%s; no automatic retry",
                     ticket["_id"],type(exc).__name__)


def _walk_message_components(components):
    for component in components:
        yield component
        yield from _walk_message_components(getattr(component,"components",()) or ())


async def _deliver_opening_messages(
    rest: hikari.api.RESTClient, ticket: dict, *, mongo: MongoClient, bot_id: int | None = None
) -> None:
    public_id = _as_int(ticket.get("location", {}).get("id") or ticket.get("channel_id"))
    staff_id = _as_int(ticket.get("location", {}).get("staff_space_id") or ticket.get("thread_id"))
    ticket_number = int(ticket["ticket_number"])
    ticket_type = ticket["ticket_type"]
    user_id = _as_int(ticket["user_id"])
    recruiter_role = (
        0 if testing_service.is_test_ticket(ticket)
        else _as_int(ticket.get("recruiter_role_id"))
    )
    candidate_marker = f"ticket-setup:{public_id}:candidate"
    staff_marker = f"ticket-setup:{public_id}:staff"
    # Internal bookkeeping keys only -- never posted to Discord. Both opening
    # cards are identified by their visible title text instead (see
    # `_is_candidate_welcome_card` / `_is_staff_opening_card`); a card posted
    # before this change still carries the old marker line and is still
    # recognised by `_message_marker_exists`.
    if bot_id is None:
        # Callers pass the cached identity; this REST call is the fallback.
        bot_id = int((await rest.fetch_my_user()).id)

    def candidate_card_match(message: Any) -> bool:
        return (
            int(getattr(getattr(message, "author", None), "id", 0)) == bot_id
            and _is_candidate_welcome_card(message)
        )

    def staff_card_match(message: Any) -> bool:
        return (
            int(getattr(getattr(message, "author", None), "id", 0)) == bot_id
            and _is_staff_opening_card(message)
        )

    # The role mention invites eligible recruiters without explicit member-add
    # calls and is the first regular candidate-thread message.
    await _notify_candidate_recruiters(rest, ticket, bot_id=bot_id)
    await _notify_opening_member_once(rest,mongo,ticket,bot_id=bot_id)

    await _send_components_once(
        rest,
        public_id,
        candidate_marker,
        _candidate_welcome_components(ticket),
        user_mentions=False,
        role_mentions=False,
        post_marker=False,
        is_match=candidate_card_match,
    )
    if ticket_type != "staff" and not await _questionnaire_exists(rest, public_id, ticket_type):
        guild = await rest.fetch_guild(_as_int(ticket.get("guild_id")))
        icon = getattr(guild, "make_icon_url", lambda: None)()
        await rest.create_message(
            public_id,
            components=_questionnaire_components(
                ticket_type,
                str(icon) if icon else None,
                ticket=ticket,
            ),
            flags=hikari.MessageFlag.IS_COMPONENTS_V2,
            mentions_everyone=False,
            user_mentions=False,
            role_mentions=False,
        )
    await _send_components_once(
        rest,
        staff_id,
        staff_marker,
        _staff_opening_components(ticket),
        user_mentions=False,
        role_mentions=[recruiter_role] if recruiter_role else False,
        post_marker=False,
        is_match=staff_card_match,
    )
    if ticket_type not in schema.DESK_TICKET_TYPES:
        await _deliver_staff_talking_points(
            rest, staff_id, ticket_type, recruiter_role=recruiter_role, bot_id=bot_id,
            template=ticket.get("staff_thread_content"),
        )


async def _deliver_staff_talking_points(
    rest: hikari.api.RESTClient,
    staff_id: int,
    ticket_type: str,
    *,
    recruiter_role: int,
    bot_id: int,
    template: Mapping[str, Any] | None = None,
) -> None:
    """Separate staff messages, using the immutable ticket-time template snapshot.

    Recovery uses the same copy, so later template edits cannot duplicate earlier
    deliveries. Pre-template tickets retain the original defaults.
    """
    markers = {"notice": "role-line", "how_heard": "how-heard", "hook": "hook", "donations": "fwa-donations"}
    for key, text in ticket_staff_content.messages(ticket_type, template, recruiter_role):
        await _send_once(
            rest, staff_id, f"ticket-setup:staff:{markers.get(key, key)}", text,
            user_mentions=False, role_mentions=False, post_marker=False,
            is_match=_bot_authored_content_match(bot_id, text),
        )


async def _send_ticket_creation_dm(
    rest: hikari.api.RESTClient,
    mongo: MongoClient,
    ticket: Mapping[str, Any],
    *,
    bot: hikari.GatewayBot | None = None,
) -> None:
    """Best-effort DM pointing the candidate back to their new thread.

    Nothing here may fail ticket creation: DMs are commonly closed, and the
    in-thread welcome message plus the "My ticket" panel button are the
    durable ways back in. Never retried -- a missed DM is covered by those.

    Claims a one-time `creation_dm_sent_at` marker (CAS, set before sending)
    so a retried REST call after a crash between send and record cannot
    DM the applicant twice. A claim failure is swallowed like every other
    failure here -- it must not fail ticket creation either.

    ``bot`` is optional so callers without a cached identity still work: the
    guild is looked up from ``bot.cache`` when available, falling back to a
    REST fetch, and to the plain "Warriors United" name plus the branding
    logo when neither resolves the guild.
    """
    user_id = _as_int(ticket.get("user_id"))
    guild_id = _as_int(ticket.get("guild_id"))
    location = ticket.get("location") or {}
    candidate_id = _as_int(location.get("id") or ticket.get("channel_id"))
    if not user_id or not guild_id or not candidate_id:
        return
    try:
        if not await store.claim_creation_dm(mongo, ticket["_id"]):
            return
    except Exception:
        _log.exception(
            "ticket creation DM claim failed user=%s ticket=%s",
            user_id, ticket.get("_id"),
        )
        return
    jump_url = f"https://discord.com/channels/{guild_id}/{candidate_id}"
    guild = bot.cache.get_guild(guild_id) if bot is not None else None
    if guild is None:
        try:
            guild = await rest.fetch_guild(guild_id)
        except (hikari.ForbiddenError, hikari.NotFoundError):
            guild = None
        except Exception:
            _log.exception(
                "ticket creation DM guild lookup failed guild=%s ticket=%s",
                guild_id, ticket.get("_id"),
            )
            guild = None
    guild_name = (
        _safe_markdown(guild.name, limit=80) if guild is not None else "Warriors United"
    )
    icon_url = getattr(guild, "make_icon_url", lambda: None)() if guild is not None else None
    logo = str(icon_url) if icon_url else "assets/branding/logo/WU_Logo.png"
    components = [Container(
        accent_color=WU_GOLD,
        components=[
            Section(
                components=[
                    Text(content=f"**{guild_name}**"),
                    Text(content=(
                        "Staff will reply in your request. Select the button to "
                        "open it."
                        if ticket.get("ticket_type") in schema.DESK_TICKET_TYPES else
                        "A recruiter will reply in your ticket. Select the button to "
                        "open it."
                    )),
                ],
                accessory=Thumbnail(media=logo),
            ),
            ActionRow(components=[
                LinkButton(
                    label=(
                        "Open my request"
                        if ticket.get("ticket_type") in schema.DESK_TICKET_TYPES
                        else "Open my ticket"
                    ),
                    url=jump_url,
                ),
            ]),
        ],
    )]
    try:
        dm_channel = await rest.create_dm_channel(user_id)
        await rest.create_message(
            channel=dm_channel,
            components=components,
            flags=hikari.MessageFlag.IS_COMPONENTS_V2,
            user_mentions=False,
            role_mentions=False,
            mentions_everyone=False,
        )
    except (hikari.ForbiddenError, hikari.NotFoundError):
        _log.debug(
            "ticket creation DM undeliverable user=%s ticket=%s",
            user_id, ticket.get("_id"),
        )
    except Exception:
        _log.exception(
            "ticket creation DM failed unexpectedly user=%s ticket=%s",
            user_id, ticket.get("_id"),
        )


async def _set_committed_creation_state(
    mongo: MongoClient,
    ticket: Mapping[str, Any],
    *,
    state: str,
    error: Exception | None = None,
) -> None:
    """Make committed-ticket delivery progress durable across every crash boundary."""
    location = ticket.get("location") or {}
    creation_id = _creation_id(
        _as_int(ticket.get("guild_id")),
        _as_int(ticket.get("user_id")),
        str(ticket.get("ticket_type")),
    )
    now = utcnow()
    complete = state == "complete"
    fields = {
        "state": state,
        "kind": "thread_ticket_creation",
        "schema_version": 2,
        "mode": ticket.get("mode", "live"),
        "cleanup_at": ticket.get("cleanup_at"),
        "window_generation": ticket.get("window_generation"),
        "ticket_id": ticket["_id"],
        "ticket_number": int(ticket["ticket_number"]),
        "guild_id": _as_int(ticket.get("guild_id")),
        "user_id": _as_int(ticket.get("user_id")),
        "username": str(ticket.get("username") or "candidate"),
        "display_name": str(
            ticket.get("display_name") or ticket.get("username") or "candidate"
        ),
        "ticket_type": str(ticket.get("ticket_type")),
        "candidate_parent_id": _as_int(location.get("public_parent_id")),
        "staff_parent_id": _as_int(location.get("staff_parent_id")),
        "recruiter_role_id": _as_int(ticket.get("recruiter_role_id")),
        "shared_staff_role_ids": list(ticket.get("shared_staff_role_ids") or ()),
        "staff_viewer_role_ids": list(ticket.get("staff_viewer_role_ids") or ()),
        "staff_role_config": dict(ticket.get("staff_role_config") or {}),
        "desk_permission_policy": _recorded_permission_policy(ticket),
        "candidate_thread_id": _as_int(location.get("id") or ticket.get("channel_id")),
        "staff_thread_id": _as_int(
            location.get("staff_space_id") or ticket.get("thread_id")
        ),
        "updated_at": now,
        "delivery.state": "complete" if complete else "retry" if error else "pending",
    }
    if ticket.get("account_clan") in schema.RECRUIT_TICKET_TYPES:
        fields["account_clan"] = ticket["account_clan"]
    if ticket.get("staff_thread_private"):
        fields["staff_thread_private"] = True  # Read-only recovery compatibility.
    if complete:
        fields.update({
            "completed_at": now,
            "expires_at": now + COMPLETE_STATE_RETENTION,
            "delivery.completed_at": now,
        })
    elif error is not None:
        fields.update({
            "last_error": type(error).__name__,
            "delivery.last_error": type(error).__name__,
        })
    await mongo.ticket_creation_state.update_one(
        {"_id": creation_id},
        {
            "$set": fields,
            "$unset": {
                "lease_owner": "",
                "lease_until": "",
                **({"last_error": "", "delivery.last_error": ""} if error is None else {}),
                **({"expires_at": ""} if not complete else {}),
            },
        },
        upsert=True,
    )


async def _mark_committed_creation_complete(
    mongo: MongoClient, ticket: Mapping[str, Any]
) -> None:
    await _queue_staff_context_outbox(mongo, ticket)
    await _set_committed_creation_state(mongo, ticket, state="complete")


async def mark_creation_complete_for_terminal_ticket(
    mongo: MongoClient, ticket: Mapping[str, Any] | None
) -> None:
    """Retire a terminal ticket's applicant lease so recovery stops reselecting it.

    Called once a ticket reaches ``approved``/``denied`` (see
    :func:`extensions.commands.tickets.store.transition`) so its open slot's
    eventual deletion never resurfaces as a ``SlotConflict`` in
    :func:`recover_pending_thread_ticket_creations`.
    """
    if ticket is None or str(ticket.get("status") or "") not in {"approved", "denied"}:
        return
    try:
        await _set_committed_creation_state(mongo, ticket, state="complete")
    except Exception:
        _log.exception(
            "failed to retire creation-state lease for terminal ticket %s",
            ticket.get("_id"),
        )


async def _queue_staff_context_outbox(
    mongo: MongoClient,
    ticket: Mapping[str, Any],
) -> str:
    """Bind recoverable staff-context work before a workflow can complete."""
    from extensions.commands.tickets import console  # local import avoids cycle

    state_id = await console.queue_staff_identity_context(mongo, ticket)
    expected = f"ticket_staff_context:{ticket.get('_id')}"
    if state_id != expected:
        raise ThreadTicketError(
            "ticket staff-context work could not be bound before completion"
        )
    return state_id


async def _finish_committed_creation(
    bot: hikari.GatewayBot,
    mongo: MongoClient,
    ticket: dict,
    *,
    reconcile_pair: bool,
) -> bool:
    """Deliver idempotent setup messages; never turn a committed row into failure."""
    state_durable = True
    try:
        await _set_committed_creation_state(mongo, ticket, state="delivery_pending")
    except Exception:
        state_durable = False
        _log.exception("ticket delivery-pending checkpoint failed for %s", ticket.get("_id"))
    try:
        if reconcile_pair:
            await reconcile_ticket_pair(bot.rest, ticket)
        get_me = getattr(bot, "get_me", None)
        me = get_me() if callable(get_me) else None
        await _deliver_opening_messages(
            bot.rest, ticket, mongo=mongo, bot_id=int(me.id) if me is not None else None
        )
    except Exception as error:
        try:
            await _set_committed_creation_state(
                mongo, ticket, state="delivery_retry", error=error
            )
        except Exception:
            _log.exception("ticket delivery-retry checkpoint failed for %s", ticket.get("_id"))
        _log.exception("ticket opening-message delivery failed for %s", ticket.get("_id"))
        return False
    try:
        if not await store.finish_opening_delivery(mongo, ticket):
            raise ThreadTicketError("opening completion receipt changed")
        await _mark_committed_creation_complete(mongo, ticket)
    except Exception:
        _log.exception("ticket delivery completion checkpoint failed for %s", ticket.get("_id"))
        return False
    return state_durable


async def _acknowledge_ready_ticket(ticket: dict, callback: Callable[[dict], Awaitable[None]] | None) -> None:
    if callback is None:
        return
    try:
        await asyncio.wait_for(callback(ticket), timeout=5)
    except Exception:
        _log.exception("failed to acknowledge committed ticket %s", ticket.get("_id"))


_OPEN_STAGES = ("pair", "row", "delivery", "account_sync", "dm", "console")


async def _timed_open_step(timings: dict, stage: str, operation):
    started = time.monotonic()
    try:
        return await operation
    finally:
        timings[stage] += time.monotonic() - started


def _log_open_timings(ticket: Mapping[str, Any], timings: dict) -> None:
    # One bounded line per committed opening attempt, including cancellation.
    # Only the canonical ticket id identifies the request; no member data.
    _log.info(
        "ticket_open ticket=%s pair_ms=%d row_ms=%d delivery_ms=%d "
        "account_sync_ms=%d dm_ms=%d console_ms=%d",
        ticket.get("_id"),
        *(max(0, round(timings[stage] * 1000)) for stage in _OPEN_STAGES),
    )


async def opening_delivery_complete(mongo: MongoClient, ticket: Mapping[str, Any]) -> bool:
    """Read permanent proof, never infer modern completion from an expired lease.

    Pre-275 rows lack the additive marker and retain their historical recovery
    route, without a claim that old Discord delivery is proven. New pending or
    malformed markers fail closed until normal opening recovery commits proof.
    """
    return "opening_delivery" not in ticket or store.opening_delivery_proven(ticket)


async def _sync_after_opening(mongo, coc_client, ticket: dict, *, source: str) -> dict:
    """Account work cannot undo already delivered opening notifications."""
    if coc_client is None or ticket.get("ticket_type") == "staff":
        return ticket
    try:
        synced = await account_sync.sync_ticket_accounts(
            mongo, coc_client, ticket["_id"], source=source,
        )
        if synced.ticket is None:
            raise account_sync.AccountSyncError("ticket disappeared after opening delivery")
        return synced.ticket
    except asyncio.CancelledError:
        # A missing snapshot is already durable recovery work. Keep the
        # completed delivery receipt and let cancellation close this attempt.
        raise
    except Exception as error:
        _log.warning("ticket opening account sync pending for %s: %s", ticket.get("_id"), type(error).__name__)
        try:
            failed = await account_sync.record_ticket_account_failure(
                mongo, ticket["_id"], source=source, error=type(error).__name__,
            )
            return failed.ticket or ticket
        except Exception:
            # If persistence also fails, a missing/pending snapshot remains
            # eligible through the existing independent account recovery.
            _log.exception("ticket account retry checkpoint failed for %s", ticket.get("_id"))
            return ticket


async def _reconcile_existing_ticket(
    bot: hikari.GatewayBot,
    mongo: MongoClient,
    ticket: dict,
    *,
    coc_client: coc.Client | None = None,
    on_ready: Callable[[dict], Awaitable[None]] | None = None,
) -> CreatedThreadTicket:
    """Heal every post-commit Discord/state step before returning an open ticket."""
    await _acknowledge_ready_ticket(ticket, on_ready)
    timings = dict.fromkeys(_OPEN_STAGES, 0.0)
    try:
        delivery_complete = await _timed_open_step(timings, "delivery", _finish_committed_creation(
            bot, mongo, ticket, reconcile_pair=True
        ))
        await _timed_open_step(timings, "console", notify_console_after_change(
            bot, mongo, ticket, reason="ticket creation reconciled"
        ))
        snapshot = account_sync.snapshot_from_ticket(ticket)
        if delivery_complete and snapshot.retry_required and ticket.get("ticket_type") != "staff" and coc_client is not None:
            ticket = await _timed_open_step(timings, "account_sync", _sync_after_opening(
                mongo, coc_client, ticket, source=account_sync.SOURCE_OPEN_RETRY,
            ))
            await _timed_open_step(timings, "console", notify_console_after_change(
                bot, mongo, ticket, reason="ticket opening accounts refreshed", force=False,
            ))
        return CreatedThreadTicket(
            ticket, resumed=True, delivery_pending=not delivery_complete
        )
    finally:
        _log_open_timings(ticket, timings)


async def notify_console_after_change(
    bot: hikari.GatewayBot,
    mongo: MongoClient,
    ticket: dict,
    *,
    reason: str,
    force: bool = True,
) -> None:
    """Late import keeps the core ticket service independent from console UI.

    ``force=False`` is for a change that never moves the console's own chart
    counts or the open-ticket set (candidate activity) -- see
    ``console._chart_signature``. Every other caller keeps the default.
    """
    try:
        from extensions.commands.tickets import console  # local import avoids cycle
    except (AttributeError, ImportError):
        _log.info("ticket console integration is not loaded yet")
        return
    try:
        await console.deliver_staff_identity_context(bot, mongo, ticket)
    except Exception:
        _log.exception("ticket staff-context update failed for %s", ticket.get("_id"))
    if testing_service.is_test_scope(mongo):
        return
    try:
        await console.request_hub_refresh_best_effort(
            bot, mongo, reason=reason, force=force,
        )
    except Exception:
        _log.exception("ticket hub refresh request failed for %s", ticket.get("_id"))


async def _committed_ticket_for_creation_state(
    mongo: MongoClient,
    *,
    guild_id: int,
    user_id: int,
    ticket_type: str,
) -> dict | None:
    """Resolve a committed row before any bound Discord pair is reused."""
    state = await mongo.ticket_creation_state.find_one({
        "_id": _creation_id(guild_id, user_id, ticket_type)
    })
    if state is None:
        return None
    ticket_id = state.get("ticket_id")
    if ticket_id:
        committed = await store.find_one(
            mongo, {"_id": ticket_id, **store.RUNTIME_FILTER}
        )
        if committed is not None:
            return committed
    candidate_id = _as_int(state.get("candidate_thread_id"))
    return (
        await store.find_by_location(mongo, candidate_id)
        if candidate_id
        else None
    )


async def create_live_thread_ticket(
    *,
    bot: hikari.GatewayBot,
    mongo: MongoClient,
    guild_id: int,
    user_id: int,
    username: str,
    display_name: str | None,
    ticket_type: str,
    config: Mapping[str, Any],
    open_slot_claim: ticket_runtime.SlotClaim,
    coc_client: coc.Client | None = None,
    on_ready: Callable[[dict], Awaitable[None]] | None = None,
    opened_by: int | None = None,
    account_clan: str | None = None,
) -> CreatedThreadTicket:
    """Create or resume one live thread ticket without duplicating resources."""
    if ticket_type not in schema.TICKET_TYPES:
        raise ThreadConfigurationError("unsupported ticket type")
    if _as_int(config.get("ticket_target_guild_id")) != int(guild_id):
        raise ThreadConfigurationError("thread ticketing is configured for a different guild")
    slot = _validated_open_slot_claim(
        open_slot_claim,
        guild_id=guild_id,
        user_id=user_id,
        ticket_type=ticket_type,
    )
    if testing_service.is_test_scope(mongo):
        window = await testing_service.active_window(mongo)
        if window is None or slot.get("window_generation") != window.get("generation"):
            raise ThreadConfigurationError("test slot belongs to an inactive window")
    # Staff-created tickets may grant candidate-parent access after validating
    # parent safety. Slot reservations are still released on setup failure.
    try:
        if testing_service.is_test_scope(mongo):
            coc_client = None
        elif coc_client is None:
            coc_client = account_sync.configured_coc_client()
        await ensure_creation_indexes(mongo)
        # A previously authorized receipt owns its original parent, role and
        # subtype. New public routing never reparents an unfinished old pair.
        pending = await mongo.ticket_creation_state.find_one({"_id": _creation_id(guild_id, user_id, ticket_type)})
        recorded = (pending and pending.get("state") != "complete"
                    and pending.get("kind") == "thread_ticket_creation"
                    and _as_int(pending.get("guild_id")) == int(guild_id)
                    and _as_int(pending.get("user_id")) == int(user_id)
                    and pending.get("ticket_type") == ticket_type)
        if recorded:
            config = _recovery_config(pending, ticket_type, guild_id)
            account_clan = pending.get("account_clan") if ticket_type == "account" else None
        elif ticket_type == "account":
            try:
                account_clan = schema.account_clan(account_clan, required=True)
            except schema.TicketSchemaError as exc:
                raise ThreadConfigurationError(str(exc)) from exc
        parents = parents_from_config(config, guild_id, ticket_type, account_clan=account_clan)
        existing = await store.find_open_for_applicant(
            mongo, user_id=int(user_id), ticket_type=ticket_type
        )
        if existing is not None and ticket_runtime.thread_missing_has_role(
            existing, "candidate"
        ):
            # A dead-candidate-thread ticket must not block a genuinely new
            # one -- that is the whole point of the applicant's slot being
            # released. A staff-thread_missing ticket is still usable.
            existing = None
        if existing is not None:
            await ticket_runtime.cancel_open_slot(
                mongo,
                slot_id=str(slot["_id"]),
                owner_token=str(open_slot_claim.owner_token),
                workflow_id=str(slot["workflow_id"]),
            )
            return await _reconcile_existing_ticket(
                bot, mongo, existing, coc_client=coc_client, on_ready=on_ready
            )

        me = bot.get_me()
        if me is None:
            raise ThreadTicketError("bot identity is not available")
        test_window = (
            await testing_service.active_window(mongo)
            if testing_service.is_test_scope(mongo) else None
        )
        if testing_service.is_test_scope(mongo) and test_window is None:
            raise ThreadConfigurationError("ticket test window is closed")
        if opened_by is not None and not testing_service.is_test_scope(mongo):
            # Validate staff privacy and bot capabilities before changing access.
            await validate_thread_parents(bot.rest, parents, bot_user_id=int(me.id))
            await grant_manual_applicant_access(
                bot.rest, parents, user_id=int(user_id), actor_id=int(opened_by),
            )
        await validate_thread_parents(
            bot.rest,
            parents,
            bot_user_id=int(me.id),
            applicant_user_id=int(user_id),
            test_window=test_window,
        )
    except Exception:
        await ticket_runtime.cancel_open_slot(
            mongo,
            slot_id=str(slot["_id"]),
            owner_token=str(open_slot_claim.owner_token),
            workflow_id=str(slot["workflow_id"]),
        )
        raise

    async with _creation_lock_for(user_id):
        if opened_by is not None:
            # Staff intake must reuse an existing application across clan types.
            existing_authorities = await ticket_runtime._open_authoritative_tickets(
                mongo, user_id=int(user_id), limit=10
            )
            for existing_route, existing_ticket in existing_authorities:
                if ticket_runtime.thread_missing_has_role(existing_ticket, "candidate"):
                    continue
                if existing_route == ticket_runtime.ROUTE_LEGACY:
                    await ticket_runtime.cancel_open_slot(
                        mongo, slot_id=str(slot["_id"]),
                        owner_token=str(open_slot_claim.owner_token),
                        workflow_id=str(slot["workflow_id"]),
                    )
                    return CreatedThreadTicket(dict(existing_ticket), resumed=True)
                if existing_route == ticket_runtime.ROUTE_THREAD:
                    await ticket_runtime.cancel_open_slot(
                        mongo, slot_id=str(slot["_id"]),
                        owner_token=str(open_slot_claim.owner_token),
                        workflow_id=str(slot["workflow_id"]),
                    )
                    return await _reconcile_existing_ticket(
                        bot, mongo, dict(existing_ticket),
                        coc_client=coc_client, on_ready=on_ready,
                    )
        # At most one iteration retires a terminal committed pair; the next
        # iteration allocates a new number and pair for the repeat application.
        for _pair_attempt in range(2):
            existing = await store.find_open_for_applicant(
                mongo, user_id=int(user_id), ticket_type=ticket_type
            )
            if existing is not None and ticket_runtime.thread_missing_has_role(
                existing, "candidate"
            ):
                existing = None
            if existing is not None:
                await ticket_runtime.cancel_open_slot(
                    mongo,
                    slot_id=str(slot["_id"]),
                    owner_token=str(open_slot_claim.owner_token),
                    workflow_id=str(slot["workflow_id"]),
                )
                return await _reconcile_existing_ticket(
                    bot, mongo, existing, coc_client=coc_client, on_ready=on_ready
                )

            bound_ticket = await _committed_ticket_for_creation_state(
                mongo,
                guild_id=guild_id,
                user_id=user_id,
                ticket_type=ticket_type,
            )
            if bound_ticket is not None:
                if bound_ticket.get("status") == "open":
                    return await _reconcile_existing_ticket(
                        bot, mongo, bound_ticket, coc_client=coc_client, on_ready=on_ready
                    )
                await _mark_committed_creation_complete(mongo, bound_ticket)

            try:
                owner, state, resumed = await _claim_creation(
                    mongo,
                    guild_id=guild_id,
                    user_id=user_id,
                    username=username,
                    display_name=display_name,
                    ticket_type=ticket_type,
                    parents=parents,
                    open_slot_claim=open_slot_claim,
                    now=utcnow(),
                    opened_by=opened_by,
                    account_clan=account_clan,
                )
            except Exception:
                # A durable workflow row may already represent Discord work in
                # flight, so only cancel when creation never became durable.
                durable = await mongo.ticket_creation_state.find_one(
                    {"_id": str(slot["workflow_id"])}
                )
                if durable is None:
                    await ticket_runtime.cancel_open_slot(
                        mongo,
                        slot_id=str(slot["_id"]),
                        owner_token=str(open_slot_claim.owner_token),
                        workflow_id=str(slot["workflow_id"]),
                    )
                raise
            candidate = staff = None
            committed_ticket: dict | None = None
            delivery_complete = False
            timings = dict.fromkeys(_OPEN_STAGES, 0.0)
            row_started = None
            try:
                staff_template = (
                    None if ticket_type in schema.DESK_TICKET_TYPES
                    else await ticket_staff_content.load(mongo, guild_id, ticket_type)
                )
                candidate, staff, state = await _timed_open_step(timings, "pair", _ensure_live_thread_pair(
                    rest=bot.rest,
                    mongo=mongo,
                    state=state,
                    owner=owner,
                    bot_user_id=int(me.id),
                ))
                row_started = time.monotonic()
                ticket = store.new_ticket_document(
                    ticket_type=ticket_type,
                    ticket_number=int(state["ticket_number"]),
                    guild_id=int(guild_id),
                    public_thread_id=int(candidate.id),
                    public_parent_id=parents.candidate_parent_id,
                    staff_thread_id=int(staff.id),
                    staff_parent_id=parents.staff_parent_id,
                    user_id=int(user_id),
                    username=username,
                    display_name=display_name,
                )
                if state.get("opened_by") is not None:
                    ticket["opened_by"] = int(state["opened_by"])
                ticket["mode"] = testing_service.MODE if testing_service.is_test_scope(mongo) else "live"
                if testing_service.is_test_scope(mongo):
                    ticket["cleanup_at"] = state.get("cleanup_at")
                    ticket["window_generation"] = state.get("window_generation")
                ticket["staff_thread_content"] = staff_template
                ticket["candidate_recruiter_notification"] = True
                ticket["opening_member_notification"] = {
                    "state":"pending", "user_id":int(user_id), "channel_id":int(candidate.id),
                }
                if state.get("account_clan") in schema.RECRUIT_TICKET_TYPES:
                    ticket["account_clan"] = state["account_clan"]
                ticket["recruiter_role_id"] = parents.recruiter_role_id
                ticket["shared_staff_role_ids"] = list(parents.shared_staff_role_ids)
                ticket["staff_viewer_role_ids"] = list(parents.staff_viewer_role_ids)
                if state.get("staff_thread_private"):
                    ticket["staff_thread_private"] = True  # Existing recorded private pair only.
                ticket["staff_role_config"] = dict(state.get("staff_role_config") or {})
                ticket["desk_permission_policy"] = _recorded_permission_policy(state)
                ticket.update(ticket_runtime.thread_ticket_fields(slot))
                ticket["opening_delivery"] = store.pending_opening_delivery(ticket)
                try:
                    ticket = await store.insert_one(mongo, ticket)
                except Exception:
                    committed = await store.find_by_location(mongo, int(candidate.id))
                    if committed is None:
                        raise
                    ticket = committed
                committed_ticket = ticket
                if not testing_service.is_test_scope(mongo):
                    from utils.gauntlet_tracking import ticket_opened
                    await ticket_opened(mongo, ticket)
                try:
                    await ticket_runtime.bind_open_slot(
                        mongo,
                        slot_id=str(slot["_id"]),
                        owner_token=str(open_slot_claim.owner_token),
                        ticket_id=ticket["_id"],
                        location_id=int(candidate.id),
                    )
                except ticket_runtime.SlotConflict:
                    bound_slot = await mongo.ticket_open_slots.find_one(
                        {"_id": str(slot["_id"])}
                    ) or {}
                    if not (
                        bound_slot.get("state") == ticket_runtime.SLOT_OPEN
                        and str(bound_slot.get("ticket_id")) == str(ticket["_id"])
                    ):
                        raise
                timings["row"] += time.monotonic() - row_started
                row_started = None

                if ticket.get("status") != "open":
                    await _mark_committed_creation_complete(mongo, ticket)
                    continue

                await _acknowledge_ready_ticket(ticket, on_ready)

                delivery_complete = await _timed_open_step(timings, "delivery", _finish_committed_creation(
                    bot, mongo, ticket, reconcile_pair=False
                ))
                if delivery_complete and not testing_service.is_test_scope(mongo):
                    await _timed_open_step(timings, "dm", _send_ticket_creation_dm(bot.rest, mongo, ticket, bot=bot))
                await _timed_open_step(timings, "console", notify_console_after_change(
                    bot, mongo, ticket, reason="ticket created"
                ))
                # Deliver all opening messages and the initial loading context
                # before external account providers. Their independent durable
                # retry path never rewinds opening delivery or quarantines a pair.
                if delivery_complete and coc_client is not None and ticket_type != "staff":
                    ticket = await _timed_open_step(timings, "account_sync", _sync_after_opening(
                        mongo, coc_client, ticket, source=account_sync.SOURCE_OPEN,
                    ))
                    await _timed_open_step(timings, "console", notify_console_after_change(
                        bot, mongo, ticket, reason="ticket opening accounts refreshed", force=False,
                    ))
                return CreatedThreadTicket(
                    ticket,
                    resumed=resumed,
                    delivery_pending=not delivery_complete,
                )
            except asyncio.CancelledError as error:
                if committed_ticket is not None:
                    if not delivery_complete:
                        await _set_committed_creation_state(
                            mongo, committed_ticket, state="delivery_retry", error=error
                        )
                    raise
                await _cleanup_interrupted_creation(
                    rest=bot.rest,
                    mongo=mongo,
                    state=state,
                    owner=owner,
                    threads=(candidate, staff),
                    error=error,
                )
                raise
            except Exception as error:
                if committed_ticket is not None:
                    # The row binds this pair permanently.  A post-commit
                    # lookup/delivery failure is recoverable work, not an
                    # incomplete creation, so never quarantine the live pair.
                    if not delivery_complete:
                        try:
                            await _set_committed_creation_state(
                                mongo, committed_ticket, state="delivery_retry", error=error
                            )
                        except Exception:
                            _log.exception(
                                "failed to checkpoint committed ticket retry for %s",
                                committed_ticket.get("_id"),
                            )
                    raise
                await _cleanup_interrupted_creation(
                    rest=bot.rest,
                    mongo=mongo,
                    state=state,
                    owner=owner,
                    threads=(candidate, staff),
                    error=error,
                )
                raise
            finally:
                if row_started is not None:
                    timings["row"] += time.monotonic() - row_started
                if committed_ticket is not None:
                    _log_open_timings(committed_ticket, timings)
        raise ThreadTicketError("terminal ticket replay could not allocate a fresh pair")


def _ticket_thread_ids(ticket: Mapping[str, Any]) -> tuple[int, int]:
    location = ticket.get("location") or {}
    public_id = _as_int(location.get("id") or ticket.get("channel_id"))
    staff_id = _as_int(location.get("staff_space_id") or ticket.get("thread_id"))
    if not public_id or not staff_id:
        raise ThreadTicketError("ticket does not contain a complete thread pair")
    return public_id, staff_id


async def archive_ticket_pair(rest: hikari.api.RESTClient, ticket: Mapping[str, Any]) -> None:
    """Lock and archive both terminal-ticket threads, idempotently.

    Still raises on a 404: `_finish_committed_creation`'s pending-delivery
    recovery (see `_retry_or_retire_pending_delivery`) depends on that to
    recognize "the thread itself is gone" and retire the row immediately
    instead of retrying it. Resolution-effect callers that must not retry a
    known-missing thread forever check `ticket["thread_missing"]` (set by
    the `GuildThreadDeleteEvent` listener in handlers.py) before calling in.
    """
    public_id, staff_id = _ticket_thread_ids(ticket)
    errors: list[Exception] = []
    for thread_id in (public_id, staff_id):
        try:
            channel = await rest.fetch_channel(thread_id)
            if bool(getattr(channel, "is_archived", False)) and bool(getattr(channel, "is_locked", False)):
                continue
            await rest.edit_channel(
                thread_id,
                locked=True,
                archived=True,
                reason="Archiving resolved ticket",
            )
        except Exception as error:
            errors.append(error)
    if errors:
        raise ThreadTicketError(
            f"failed to archive {len(errors)} thread(s): {type(errors[0]).__name__}"
        ) from errors[0]


async def reconcile_ticket_pair(rest: hikari.api.RESTClient, ticket: Mapping[str, Any]) -> None:
    """Make Discord state agree with the ticket's permanent Mongo status.

    See `archive_ticket_pair` for why a deleted thread (404) still raises.
    """
    status = ticket.get("status")
    public_id, staff_id = _ticket_thread_ids(ticket)
    if status in {"approved", "denied"}:
        # Decided tickets are never archived or locked by the bot; Discord's
        # own inactivity archive is the only archiving. Nothing to reconcile.
        return
    if status != "open":
        raise ThreadTicketError(f"unsupported ticket status {status!r}")
    for thread_id in (public_id, staff_id):
        channel = await rest.fetch_channel(thread_id)
        if bool(getattr(channel, "is_archived", False)) or bool(getattr(channel, "is_locked", False)):
            await rest.edit_channel(
                thread_id,
                locked=False,
                archived=False,
                reason="Restoring active open ticket",
            )


async def rename_ticket_pair_for_status(
    rest: hikari.api.RESTClient,
    ticket: Mapping[str, Any],
    *,
    roles: frozenset[str] = frozenset({"candidate", "staff"}),
) -> None:
    """Rename both bound threads without changing their archive/lock policy.

    Discord requires an archived thread to be reopened before a rename.  The
    original flags are restored after the edit.  The terminal resolution
    effect retries a failed pair, including a later Discord edit failure.
    """
    status = str(ticket.get("status") or "")
    if status not in {"open", "approved", "denied", "closed"}:
        raise ThreadTicketError(f"unsupported ticket status {status!r}")
    public_id, staff_id = _ticket_thread_ids(ticket)
    public_name, staff_name = thread_names(
        str(ticket.get("ticket_type") or ""),
        _as_int(ticket.get("ticket_number")),
        str(ticket.get("username") or "candidate"),
        status=status,
        test=testing_service.is_test_ticket(ticket),
        account_clan=ticket.get("account_clan"),
    )
    targets = (
        ("candidate", public_id, public_name),
        ("staff", staff_id, staff_name),
    )
    errors: list[Exception] = []
    for role, thread_id, name in targets:
        if role not in roles:
            continue
        try:
            await _rename_ticket_thread_for_status(rest, thread_id, name)
        except Exception as error:
            errors.append(error)
    if errors:
        raise ThreadTicketError(
            f"failed to rename {len(errors)} ticket thread(s): {type(errors[0]).__name__}"
        ) from errors[0]


async def _rename_ticket_thread_for_status(
    rest: hikari.api.RESTClient, thread_id: int, name: str,
) -> None:
    """Rename one thread, restoring the flags observed before the edit."""
    thread = await rest.fetch_channel(thread_id)
    if str(getattr(thread, "name", "")) == name:
        return
    archived = bool(getattr(thread, "is_archived", False))
    locked = bool(getattr(thread, "is_locked", False))
    if archived:
        await rest.edit_channel(
            thread_id, archived=False,
            reason="Updating permanent ticket decision status",
        )
    await rest.edit_channel(
        thread_id, name=name,
        reason="Updating permanent ticket decision status",
    )
    if archived or locked:
        await rest.edit_channel(
            thread_id, archived=archived, locked=locked,
            reason="Restoring ticket thread state after status update",
        )


async def rename_ticket_thread_for_status(
    rest: hikari.api.RESTClient,
    thread_id: int,
    name: str,
    *,
    restore_state: Mapping[str, Any] | None = None,
    checkpoint_flags: Callable[[dict[str, bool]], Any] | None = None,
    before_mutation: Callable[[], Any] | None = None,
) -> None:
    """Rename one thread with a durable caller-owned flag checkpoint.

    ``checkpoint_flags`` runs before the first write.  On a later retry,
    ``restore_state`` restores the pre-unarchive flags even if the crash left
    Discord showing an active thread with its new name.
    """
    thread = await rest.fetch_channel(thread_id)
    observed = {
        "archived": bool(getattr(thread, "is_archived", False)),
        "locked": bool(getattr(thread, "is_locked", False)),
    }
    flags = {
        key: bool(restore_state[key]) if restore_state and key in restore_state else value
        for key, value in observed.items()
    }
    if checkpoint_flags is not None and not restore_state:
        result = checkpoint_flags(flags)
        if hasattr(result, "__await__"):
            await result

    async def mutate(**kwargs) -> None:
        if before_mutation is not None:
            result = before_mutation()
            if hasattr(result, "__await__"):
                await result
        await rest.edit_channel(thread_id, **kwargs)

    renamed = str(getattr(thread, "name", "")) != name
    if renamed:
        if observed["archived"]:
            await mutate(archived=False, reason="Updating permanent ticket decision status")
        await mutate(name=name, reason="Updating permanent ticket decision status")
    if (renamed and observed["archived"]) or flags != observed:
        await mutate(
            archived=flags["archived"], locked=flags["locked"],
            reason="Restoring ticket thread state after status update",
        )


async def reconcile_thread_names_for_flag(
    bot: hikari.GatewayBot, mongo: MongoClient, flag_doc: Mapping[str, Any],
) -> None:
    """Durably rename every ticket reached by a changed naming flag identity.

    The flag mutation has already won before this runs.  Each ticket records
    its own checkpoint so an archived/locked pair is restored on the next
    pass if Discord fails between reopening and relocking it.
    """
    from extensions.commands.tickets import flag_store

    if str(flag_doc.get("kind") or "") not in {flag_store.FLAG_GHOSTED, flag_store.FLAG_FLEW_THE_COOP}:
        return
    ids = [*flag_store._discord_ids(flag_doc.get("discord_ids")),
           *flag_store._discord_ids(flag_doc.get("discordIds"))]
    tags = flag_store.schema.player_tags([
        *(flag_doc.get("player_tags") or ()), *(flag_doc.get("playerTags") or ()),
    ])
    clauses: list[dict] = []
    if ids:
        mixed = [item for value in ids for item in (value, str(value))]
        clauses.append({"user_id": {"$in": mixed}})
    if tags:
        clauses.extend(({"player_tags": {"$in": tags}}, {"playerTags": {"$in": tags}},
                        {"player_tag": {"$in": tags}}, {"tag": {"$in": tags}}))
    if not clauses:
        return
    with pymongo.timeout(30):
        tickets = await mongo.tickets.find({**store.RUNTIME_FILTER, "$or": clauses}, projection=store.RUNTIME_PROJECTION).to_list(length=None)
    for ticket in tickets:
        prior = ticket.get("thread_name_reconcile") or {}
        # Do not replace a checkpoint that may be holding the original
        # archived/locked state from an interrupted edit. Its worker resolves
        # the latest flag before every write, so it naturally converges on the
        # new target.
        marker = str(prior.get("marker") or "") if not prior.get("complete") else ""
        if not marker:
            marker = uuid.uuid4().hex
            observed_marker = str(prior.get("marker") or "")
            replace_filter = {"_id": ticket["_id"], **store.RUNTIME_FILTER}
            if observed_marker:
                replace_filter["thread_name_reconcile.marker"] = observed_marker
                replace_filter["thread_name_reconcile.complete"] = True
            else:
                replace_filter["thread_name_reconcile"] = {"$exists": False}
            replaced = await mongo.tickets.update_one(
                replace_filter,
                {"$set": {"thread_name_reconcile": {
                    "marker": marker, "complete": False, "request_rev": 1,
                    "kind": str(flag_doc.get("kind") or ""),
                }}},
            )
            if not getattr(replaced, "matched_count", 0):
                # A concurrent caller installed an active generation after
                # our read.  Preserve its lease and flag baseline; only ask
                # that generation to converge once more.
                current = await mongo.tickets.find_one({"_id": ticket["_id"], **store.RUNTIME_FILTER}, projection=store.RUNTIME_PROJECTION)
                marker = str(((current or {}).get("thread_name_reconcile") or {}).get("marker") or "")
                if not marker:
                    return
                await mongo.tickets.update_one(
                    {"_id": ticket["_id"], **store.RUNTIME_FILTER,
                     "thread_name_reconcile.marker": marker},
                    {"$inc": {"thread_name_reconcile.request_rev": 1},
                     "$set": {"thread_name_reconcile.complete": False,
                              "thread_name_reconcile.kind": str(flag_doc.get("kind") or "")}},
                )
        else:
            await mongo.tickets.update_one(
                {"_id": ticket["_id"], **store.RUNTIME_FILTER,
                 "thread_name_reconcile.marker": marker},
                {"$inc": {"thread_name_reconcile.request_rev": 1},
                 "$set": {"thread_name_reconcile.complete": False,
                          "thread_name_reconcile.kind": str(flag_doc.get("kind") or "")}},
            )
        latest = await mongo.tickets.find_one({"_id": ticket["_id"], **store.RUNTIME_FILTER}, projection=store.RUNTIME_PROJECTION)
        if latest is not None:
            await _reconcile_ticket_thread_names(bot, mongo, latest, marker)


async def _reconcile_ticket_thread_names(
    bot: hikari.GatewayBot, mongo: MongoClient, ticket: Mapping[str, Any], marker: str,
) -> None:
    """Run one checkpointed pair rename, aborting when status or flags race."""
    resolution = ticket.get("resolution_effects") or {}
    until = resolution.get("lease_until")
    if resolution.get("lease_owner") and isinstance(until, datetime) and _aware(until) > datetime.now(timezone.utc):
        # Resolution uses the same desired-name resolver and will retry its
        # own checkpoint; leave this flag generation pending for its next pass.
        return
    owner = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    leased = await mongo.tickets.find_one_and_update(
        {"_id": ticket["_id"], **store.RUNTIME_FILTER,
         "thread_name_reconcile.marker": marker,
         "thread_name_reconcile.complete": {"$ne": True},
         "$and": [
             {"$or": [{"thread_name_reconcile.lease_until": {"$exists": False}},
                       {"thread_name_reconcile.lease_until": {"$lte": now}}]},
             {"$or": [{"resolution_effects.lease_until": {"$exists": False}},
                       {"resolution_effects.lease_until": {"$lte": now}}]},
         ]},
        {"$set": {"thread_name_reconcile.lease_owner": owner,
                  "thread_name_reconcile.lease_until": now + THREAD_NAME_RECONCILE_LEASE}},
        return_document=ReturnDocument.AFTER,
        projection=store.RUNTIME_PROJECTION,
    )
    if leased is None:
        return
    try:
        await _reconcile_ticket_thread_names_owned(bot, mongo, leased, marker, owner)
    finally:
        await mongo.tickets.update_one(
            {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
             "thread_name_reconcile.lease_owner": owner},
            {"$unset": {"thread_name_reconcile.lease_owner": "",
                        "thread_name_reconcile.lease_until": ""}},
        )


async def _reconcile_ticket_thread_names_owned(
    bot: hikari.GatewayBot, mongo: MongoClient, ticket: Mapping[str, Any], marker: str, owner: str,
) -> None:
    state = ticket.get("thread_name_reconcile") or {}
    request_rev = int(state.get("request_rev") or 0)
    for role, thread_id, index in (
        ("candidate", _ticket_thread_ids(ticket)[0], 0),
        ("staff", _ticket_thread_ids(ticket)[1], 1),
    ):
        saved = (state.get(role) or {})
        if ticket_runtime.thread_missing_has_role(ticket, role) or not thread_id:
            await mongo.tickets.update_one(
                {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
                 "thread_name_reconcile.lease_owner": owner},
                {"$set": {f"thread_name_reconcile.{role}": {"skipped": True}}},
            )
            continue
        latest = await mongo.tickets.find_one({
            "_id": ticket["_id"], **store.RUNTIME_FILTER,
            "thread_name_reconcile.marker": marker,
            "thread_name_reconcile.lease_owner": owner,
        }, projection=store.RUNTIME_PROJECTION)
        if latest is None:
            return
        canonical = (await thread_names_for_ticket(mongo, latest))[index]
        reconcile_kind = str((latest.get("thread_name_reconcile") or {}).get("kind") or "")
        coop_change = reconcile_kind == "flew_the_coop"
        coop_enabled = canonical.startswith(_FLEW_THE_COOP_NAME_PREFIX)
        # A departure flag is an additive marker. Leave the status emoji and
        # recruiter-customized title exactly as Discord currently shows them.
        try:
            existing = await bot.rest.fetch_channel(thread_id)
        except hikari.NotFoundError:
            await mongo.tickets.update_one(
                {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
                 "thread_name_reconcile.lease_owner": owner},
                {"$set": {f"thread_name_reconcile.{role}": {"skipped": True}}},
            )
            continue
        original_name = str(getattr(existing, "name", ""))
        target = (_with_coop_marker(original_name, enabled=coop_enabled)
                  if coop_change else canonical)

        async def checkpoint(flags, *, _role=role, _target=target):
            await mongo.tickets.update_one(
                {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
                 "thread_name_reconcile.lease_owner": owner},
                {"$set": {f"thread_name_reconcile.{_role}": {
                    "target": _target, **flags,
                }}},
            )

        async def current_target(*, _target=target):
            current = await mongo.tickets.find_one({
                "_id": ticket["_id"], **store.RUNTIME_FILTER,
                "thread_name_reconcile.marker": marker,
                "thread_name_reconcile.lease_owner": owner,
            }, projection=store.RUNTIME_PROJECTION)
            current_canonical = (await thread_names_for_ticket(mongo, current))[index] if current else ""
            current_kind = str(((current or {}).get("thread_name_reconcile") or {}).get("kind") or "")
            if current is None or current_canonical != canonical or current_kind != reconcile_kind:
                raise RuntimeError("ticket status or naming flag changed before thread rename")
            if coop_change:
                observed = await bot.rest.fetch_channel(thread_id)
                if str(getattr(observed, "name", "")) not in {original_name, _target}:
                    raise RuntimeError("ticket thread name changed before flag rename")

        try:
            await rename_ticket_thread_for_status(
                bot.rest, thread_id, target,
                restore_state=saved if "archived" in saved else None,
                checkpoint_flags=checkpoint,
                before_mutation=current_target,
            )
        except hikari.NotFoundError:
            await mongo.tickets.update_one(
                {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
                 "thread_name_reconcile.lease_owner": owner},
                {"$set": {f"thread_name_reconcile.{role}": {"skipped": True}}},
            )
            continue
        await mongo.tickets.update_one(
            {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
             "thread_name_reconcile.lease_owner": owner},
            {"$set": {f"thread_name_reconcile.{role}.delivered": True}},
        )
    await mongo.tickets.update_one(
        {"_id": ticket["_id"], "thread_name_reconcile.marker": marker,
         "thread_name_reconcile.lease_owner": owner,
         "thread_name_reconcile.request_rev": request_rev},
        {"$set": {"thread_name_reconcile.complete": True}},
    )


async def recover_pending_thread_name_reconciles(
    bot: hikari.GatewayBot, mongo: MongoClient, *, limit: int = 50,
) -> dict[str, int]:
    """Resume flag-driven thread-name edits that were interrupted by Discord."""
    rows = await mongo.tickets.find({
        **store.RUNTIME_FILTER,
        "thread_name_reconcile.marker": {"$exists": True},
        "thread_name_reconcile.complete": {"$ne": True},
    }, projection=store.RUNTIME_PROJECTION).limit(limit).to_list(length=limit)
    failed = 0
    for ticket in rows:
        marker = str((ticket.get("thread_name_reconcile") or {}).get("marker") or "")
        if not marker:
            continue
        try:
            await _reconcile_ticket_thread_names(bot, mongo, ticket, marker)
        except Exception:
            failed += 1
            _log.exception("ticket thread-name reconciliation pending ticket=%s", ticket.get("_id"))
    return {"processed": len(rows), "completed": len(rows) - failed, "failed": failed}


async def ensure_candidate_thread_access(
    rest: hikari.api.RESTClient,
    ticket: Mapping[str, Any],
    *,
    user_id: int,
) -> bool:
    """Idempotently restore an applicant's own access to their candidate thread.

    Called on every panel re-click and from the "My ticket" button so a
    candidate who left the thread, or whose thread got archived, can always
    get back in -- the same un-archive `reconcile_ticket_pair` does for an
    open ticket, plus re-adding them as a thread member. Returns False when
    the candidate thread itself is gone; callers fall through to the
    deleted-thread handling instead of treating this as fatal.
    """
    location = ticket.get("location") or {}
    candidate_id = _as_int(location.get("id") or ticket.get("channel_id"))
    if not candidate_id:
        return False
    try:
        channel = await rest.fetch_channel(candidate_id)
    except hikari.NotFoundError:
        return False
    if bool(getattr(channel, "is_archived", False)) or bool(getattr(channel, "is_locked", False)):
        try:
            await rest.edit_channel(
                candidate_id,
                locked=False,
                archived=False,
                reason="Restoring candidate access to an open ticket",
            )
        except hikari.NotFoundError:
            return False
    try:
        await rest.add_thread_member(candidate_id, int(user_id))
    except hikari.NotFoundError:
        return False
    except hikari.BadRequestError:
        # Discord's add-member is already idempotent; treat a rejection the
        # same as "already a member" rather than surfacing it to the caller.
        pass
    return True


async def _retire_degraded_creation_state(
    mongo: MongoClient,
    state: Mapping[str, Any],
    ticket: Mapping[str, Any] | None,
    reason: str,
    *,
    extra_fields: Mapping[str, Any] | None = None,
) -> None:
    """Log, annotate, and drop a per-ticket recovery problem out of the pending query.

    A committed ticket's own problem (delivery still pending, its threads are
    gone, or its slot was already released for a terminal decision) must never
    keep re-selecting the row and blocking all new-ticket intake. This is
    called at most once per row: the row is marked ``complete`` here, so the
    next recovery pass no longer selects it. ``extra_fields`` lets a caller
    persist extra bookkeeping (e.g. the final ``recovery_attempts`` count)
    alongside the retirement in the same write.
    """
    now = utcnow()
    _log.warning(
        "ticket creation recovery degraded ticket=%s reason=%s",
        (ticket or {}).get("_id") or state.get("ticket_id") or state.get("_id"),
        reason,
    )
    if ticket is not None and ticket.get("_id") is not None:
        try:
            await store.update_one(
                mongo,
                {"_id": ticket["_id"]},
                {"$set": {
                    "creation_state.recovery_note": reason,
                    "creation_state.recovery_noted_at": now,
                }},
            )
        except Exception:
            _log.exception(
                "failed to record creation recovery note on ticket %s", ticket.get("_id")
            )
    try:
        await mongo.ticket_creation_state.update_one(
            {"_id": state["_id"]},
            {
                "$set": {
                    "state": "complete",
                    "recovery_note": reason,
                    "recovery_noted_at": now,
                    "updated_at": now,
                    "expires_at": now + COMPLETE_STATE_RETENTION,
                    **(dict(extra_fields) if extra_fields else {}),
                },
                "$unset": {"lease_owner": "", "lease_until": ""},
            },
        )
    except Exception:
        _log.exception(
            "failed to retire degraded creation-state row %s", state.get("_id")
        )


async def _retry_or_retire_pending_delivery(
    mongo: MongoClient,
    state: Mapping[str, Any],
    ticket: Mapping[str, Any] | None,
) -> None:
    """Give a still-pending opening delivery bounded retries before retiring it.

    The redelivery attempt for this pass already ran (the caller just
    resolved ``result`` via ``_reconcile_existing_ticket`` or
    ``create_live_thread_ticket``); this only decides whether the row stays
    selectable for another pass or gets retired. A Discord-level 404/403
    recorded on the row by :func:`_set_committed_creation_state` means the
    thread itself is gone -- retrying will not help, so that retires
    immediately, matching the existing thread-gone/slot-gone-on-terminal
    behaviour. Anything else is a transient delivery problem and gets up to
    :data:`DELIVERY_RETRY_ATTEMPTS` passes before it is retired.
    """
    fresh = await mongo.ticket_creation_state.find_one({"_id": state["_id"]}) or state
    last_error = str(fresh.get("last_error") or "")
    if last_error in _IMMEDIATE_RETIRE_DELIVERY_ERRORS:
        await _retire_degraded_creation_state(
            mongo, state, ticket, "committed ticket delivery has not completed"
        )
        return
    attempts = int(fresh.get("recovery_attempts") or 0) + 1
    if attempts >= DELIVERY_RETRY_ATTEMPTS:
        await _retire_degraded_creation_state(
            mongo,
            state,
            ticket,
            "committed ticket delivery has not completed after "
            f"{DELIVERY_RETRY_ATTEMPTS} recovery attempts",
            extra_fields={"recovery_attempts": attempts},
        )
        return
    try:
        await mongo.ticket_creation_state.update_one(
            {"_id": state["_id"]},
            {"$set": {"recovery_attempts": attempts, "updated_at": utcnow()}},
        )
    except Exception:
        _log.exception(
            "failed to record delivery recovery attempt for %s", state.get("_id")
        )


def _recovery_config(state: Mapping[str, Any], ticket_type: str, guild_id: int) -> dict[str, Any]:
    """Rebuild the parents_from_config input from a stored creation state.

    Uses the stored ids only. Every shared staff role is kept: each is mapped
    onto one other ticket type that shares the staff parent.
    """
    candidate_parent = state.get("candidate_parent_id")
    staff_parent = state.get("staff_parent_id")
    config: dict[str, Any] = {
        "ticket_target_guild_id": guild_id,
        "_desk_permission_policy": _recorded_permission_policy(state),
        "_staff_parent_role_ids": list(state.get("shared_staff_role_ids") or ()),
        "ticket_staff_viewer_role_ids": state.get("staff_viewer_role_ids") or (),
        f"{ticket_type}_thread_recruiter_role": state.get("recruiter_role_id"),
    }
    if ticket_type in schema.DESK_TICKET_TYPES:
        config["desk_channel_id"] = candidate_parent
        config["desk_staff_parent"] = staff_parent
        config["main_staff_parent"] = staff_parent  # Recovery-only local routing; never reparent.
    else:
        config[f"{ticket_type}_candidate_parent"] = candidate_parent
        config[f"{ticket_type}_staff_parent"] = staff_parent
    if ticket_type == "account" and state.get("account_clan") in schema.RECRUIT_TICKET_TYPES:
        config[f"account_{state['account_clan']}_thread_recruiter_role"] = state.get("recruiter_role_id")
    role_config = state.get("staff_role_config") or {}
    if role_config:
        for kind, role in role_config.items():
            if kind not in schema.TICKET_TYPES | {"account_main", "account_fwa"} or not _as_int(role):
                raise ThreadConfigurationError("invalid stored staff role mapping")
            config[f"{kind}_thread_recruiter_role"] = _as_int(role)
    others = sorted(schema.RECRUIT_TICKET_TYPES - {ticket_type})
    if ticket_type in schema.DESK_TICKET_TYPES and not role_config:
        raise ThreadConfigurationError("Desk creation recovery needs a typed staff role mapping")
    if role_config:
        others = []
    if not role_config and len(state.get("shared_staff_role_ids") or ()) > len(others):
        raise ThreadConfigurationError("ambiguous legacy staff role mapping")
    for kind, role in zip(others, state.get("shared_staff_role_ids") or ()):
        config[f"{kind}_thread_recruiter_role"] = role
        if kind in schema.DESK_TICKET_TYPES:
            config["desk_staff_parent"] = staff_parent
        else:
            config[f"{kind}_staff_parent"] = staff_parent
    return config


async def recover_pending_thread_ticket_creations(
    *,
    bot: hikari.GatewayBot,
    mongo: MongoClient,
    coc_client: coc.Client | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Resume expired, operator-authorized live creation attempts at startup.

    A committed ticket's own stuck delivery, a missing candidate/staff thread,
    or a slot already released for a terminal decision are per-ticket
    problems: they are reported as ``degraded`` (logged, annotated, and
    retired so they are not reselected) and never counted toward ``failed``.
    Only runtime-level errors -- missing/invalid binding data -- count as
    ``failed`` and keep gating :func:`thread_intake_ready`.
    """
    await ensure_creation_indexes(mongo)
    amount = max(1, min(int(limit), 100))
    now = utcnow()
    cursor = mongo.ticket_creation_state.find({
        "kind": "thread_ticket_creation",
        "state": {"$ne": "complete"},
        "$or": [
            {"lease_until": {"$lte": now}},
            {"lease_until": {"$exists": False}},
        ],
    })
    pending = await cursor.sort("updated_at", 1).limit(amount).to_list(length=amount)
    counts = {"processed": 0, "completed": 0, "degraded": 0, "failed": 0}
    for state in pending:
        counts["processed"] += 1
        ticket_type = str(state.get("ticket_type") or "")
        state_guild_id = _as_int(state.get("guild_id"))
        result: CreatedThreadTicket | None = None
        degraded_reason: str | None = None
        try:
            config = _recovery_config(state, ticket_type, state_guild_id)
            if not state_guild_id:
                raise ThreadConfigurationError(
                    "pending creation is missing its exact target guild binding"
                )
            slot_id = str(state.get("open_slot_id") or "")
            workflow_id = str(state.get("creation_workflow_id") or "")
            if not slot_id or workflow_id != str(state.get("_id") or ""):
                raise ThreadConfigurationError(
                    "pending creation is missing its exact shared slot binding"
                )
            slot = await mongo.ticket_open_slots.find_one({"_id": slot_id}) or {}
            if (
                slot.get("state") == ticket_runtime.SLOT_OPEN
                and str(slot.get("workflow_id") or "") == workflow_id
                and slot.get("route") == ticket_runtime.ROUTE_THREAD
                and _as_int(slot.get("guild_id")) == state_guild_id
            ):
                committed = await _committed_ticket_for_creation_state(
                    mongo,
                    guild_id=state_guild_id,
                    user_id=_as_int(state.get("user_id")),
                    ticket_type=ticket_type,
                )
                if committed is None:
                    # The row's bound ticket document is gone (or was never
                    # written). Nothing can be reconciled or redelivered, but
                    # this is the row's own per-ticket problem, not a runtime
                    # binding failure -- retire it rather than gate intake.
                    degraded_reason = "ticket document missing"
                    await _retire_degraded_creation_state(
                        mongo, state, None, degraded_reason
                    )
                elif str(slot.get("ticket_id")) != str(committed.get("_id")):
                    raise ThreadConfigurationError(
                        "open slot is not bound to the pending creation ticket"
                    )
                else:
                    result = await _reconcile_existing_ticket(
                        bot, mongo, committed, coc_client=coc_client
                    )
            else:
                try:
                    slot_claim = await ticket_runtime.resume_open_slot(
                        mongo,
                        slot_id=slot_id,
                        workflow_id=workflow_id,
                        route=ticket_runtime.ROUTE_THREAD,
                        guild_id=state_guild_id,
                        now=now,
                    )
                except ticket_runtime.SlotConflict:
                    # The most common cause is a terminal ticket whose slot was
                    # already released after approve/deny; that is a resolved
                    # ticket, not a broken one.
                    committed = await _committed_ticket_for_creation_state(
                        mongo,
                        guild_id=state_guild_id,
                        user_id=_as_int(state.get("user_id")),
                        ticket_type=ticket_type,
                    )
                    if committed is not None and str(
                        committed.get("status") or ""
                    ) in {"approved", "denied"}:
                        degraded_reason = (
                            "open slot already released for a terminal ticket"
                        )
                        await _retire_degraded_creation_state(
                            mongo, state, committed, degraded_reason
                        )
                    else:
                        raise
                else:
                    if not slot_claim.won:
                        raise ThreadCreationBusy(
                            "pending creation's sticky shared slot is not resumable"
                        )
                    result = await create_live_thread_ticket(
                        bot=bot,
                        mongo=mongo,
                        guild_id=state_guild_id,
                        user_id=_as_int(state.get("user_id")),
                        username=str(state.get("username") or "candidate"),
                        display_name=str(state.get("display_name") or "") or None,
                        ticket_type=ticket_type,
                        config=config,
                        open_slot_claim=slot_claim,
                        coc_client=coc_client,
                    )
        except Exception:
            counts["failed"] += 1
            _log.exception("startup ticket creation recovery failed for %s", state.get("_id"))
            continue
        if degraded_reason is not None:
            counts["degraded"] += 1
            continue
        if result is not None and result.delivery_pending:
            await _retry_or_retire_pending_delivery(mongo, state, result.ticket)
            counts["degraded"] += 1
            continue
        counts["completed"] += 1
    return counts
