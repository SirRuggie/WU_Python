"""Resolving a ticket: the side effects, and the override path when you lose the race.

Two rules govern everything here.

1. SIDE EFFECTS RUN ONLY ON A WON TRANSITION. Before this module existed, the
   deny handlers posted the applicant-facing denial BEFORE writing the status, so
   two recruiters denying the same ticket in the same second sent the applicant
   two denial messages and both writes landed. The message now happens after
   Mongo has arbitrated, and only for the winner.

2. LOSING IS NOT A DEAD END. A mistaken deny, an appeal, or a leader overruling
   are all normal in recruiting, and none of them should require hand-editing
   Mongo. A recruiter who loses the race is offered an override; the audit array
   records that it overturned a prior resolution, and who did it.

The side effects live in one place so that the first attempt and the override
run identical code rather than two drifting copies.
"""

import hikari
import lightbulb
import coc
import asyncio
import logging
import time
import uuid
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Mapping
from urllib.parse import unquote, urlsplit
from utils.component_state import delete_state, get_state, insert_state

from hikari.impl import (
    ContainerComponentBuilder as Container,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    SectionComponentBuilder as Section,
    TextDisplayComponentBuilder as Text,
    ThumbnailComponentBuilder as Thumbnail,
)

from extensions.commands import ticket_runtime
from extensions.commands.tickets import (
    account_sync,
    flag_store,
    loader,
    perms,
    schema,
    store,
    thread_service,
    testing_service,
)
from extensions.components import register_action
from utils.constants import WU_GREEN, WU_RED
from utils.mongo import MongoClient
from utils import ticket_decision_content, ticket_decision_cards

DENIED_THUMB = "assets/tickets/static/Denied.png"
APPROVAL_THUMB = "assets/tickets/static/Approved.png"
_log = logging.getLogger(__name__)

RESOLUTION_EFFECT_LEASE = timedelta(minutes=10)
RESOLUTION_EFFECT_RETRY_MESSAGE = (
    "We saved the decision, so it will not be lost. The Discord and console updates "
    "will try again automatically. Ask an admin to check only if the problem stays."
)
OVERRIDE_EFFECT_PENDING_MESSAGE = (
    "The earlier decision is still updating the applicant and the console. "
    "Nothing was changed. Try this change again in a moment."
)
KIND_APPROVE = "approve"
KIND_DENY_FWA = "deny_fwa"
KIND_DENY_MAIN = "deny_main"
KIND_DENY_CUSTOM = "deny_custom"

# Compatibility aliases for historical-card recognition and existing callers.
# The storage owner is the only source of standard decision wording.
_DENIAL_BODY = {
    KIND_DENY_FWA: ticket_decision_content.defaults("denial")["sections"]["fwa_reason"]["body"],
    KIND_DENY_MAIN: ticket_decision_content.defaults("denial")["sections"]["main_reason"]["body"],
}
DECISION_TEMPLATE_TIMEOUT = 1.0


async def _decision_template(mongo, ticket, kind):
    item = "approval" if kind == KIND_APPROVE else "denial"
    fallback = ticket_decision_content.defaults(item)
    if testing_service.is_test_ticket(ticket) or kind in {"close", "reopen"}:
        return fallback
    try:
        template = await asyncio.wait_for(
            ticket_decision_content.load(mongo, ticket.get("guild_id"), item),
            timeout=DECISION_TEMPLATE_TIMEOUT,
        )
        ticket_decision_content.validate(item, template)
        return template
    except Exception:
        # Do not expose applicant text, database exceptions or saved copy.
        _log.warning("decision template unavailable ticket=%s kind=%s; using defaults", ticket.get("_id"), item)
        return fallback

DENIAL_TYPE = {
    KIND_DENY_FWA: "fwa_default",
    KIND_DENY_MAIN: "main_default",
    KIND_DENY_CUSTOM: "custom",
}


def ts(value, style: str = "R") -> str:
    """<t:unix:R> - ages itself, and renders in the reader's own timezone."""
    try:
        # PyMongo returns naive UTC datetimes by default, never host-local time.
        if isinstance(value, datetime) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return f"<t:{int(value.timestamp())}:{style}>"
    except (AttributeError, TypeError, ValueError):
        return "earlier"


# --- side effects ------------------------------------------------------------


def _thread_identity(ticket: dict) -> tuple[int, int]:
    if ticket.get("venue") != "thread":
        raise RuntimeError("ticket resolution effects require a thread ticket")
    channel_id = int((ticket.get("location") or {}).get("id") or 0)
    user_id = int(ticket.get("user_id") or 0)
    if not channel_id or not user_id:
        raise RuntimeError("ticket is missing its thread or applicant identity")
    return channel_id, user_id

# Historical fixed copy remains the last recognition fallback for old cards.
# New edited cards are recognized by applicant identity and fixed thumbnail.
APPROVAL_CARD_TITLE = "Warriors United accepted you."
_PREVIOUS_APPROVAL_CARD_TITLE = "You have been accepted to Warriors United."
# The approval card's copy changed from a plain-text message to a matching
# Components V2 card. A card posted before that change still carries this
# older sentence -- kept so it is still recognised structurally.
_LEGACY_APPROVAL_CARD_TITLE = "Congratulations on being accepted to Warriors United!"
DENIAL_CARD_TITLE = (
    "we are sorry to tell you that we denied your application."
)
_LEGACY_DENIAL_CARD_TITLE = (
    "we regret to inform you that currently your application has been denied."
)
ACCOUNT_APPROVAL_CARD_TITLE = "Staff approved your new account."
ACCOUNT_DENIAL_CARD_TITLE = "staff denied your new account."
TEST_APPROVAL_CARD_TITLE = "TEST MODE: Simulated approval."
TEST_DENIAL_CARD_TITLE = "TEST MODE: Simulated denial."


async def apply_denial(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        kind: str,
        ticket: dict,
        reason: str | None = None,
        marker: str | None = None,
        template=None,
):
    """Message the applicant in the candidate thread. WON transitions only.

    Returns the created message -- callers checkpoint its id for durable,
    marker-free recovery.
    """
    channel_id, user_id = _thread_identity(ticket)
    components = ticket_decision_cards.components(
        kind, user_id=user_id, ticket_type=ticket.get("ticket_type"),
        template=template, reason=reason, testing=testing_service.is_test_ticket(ticket),
    )
    return await bot.rest.create_message(
        channel=channel_id,
        components=components,
        mentions_everyone=False,
        user_mentions=[int(user_id)],
        role_mentions=False,
        **({"nonce": hashlib.sha256(f"candidate:{marker}".encode()).hexdigest()[:24]} if marker else {}),
    )


async def apply_approval(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        ticket: dict,
        marker: str | None = None,
        template=None,
):
    """Congratulate the applicant. Thread tickets are never renamed.

    Uses the same shared card renderer as denial and dashboard preview,
    retaining the fixed green frame and approval stamp.

    Returns the created message -- callers checkpoint its id for durable,
    marker-free recovery.
    """
    channel_id, user_id = _thread_identity(ticket)
    components = ticket_decision_cards.components(
        KIND_APPROVE, user_id=user_id, ticket_type=ticket.get("ticket_type"),
        template=template, testing=testing_service.is_test_ticket(ticket),
    )
    return await bot.rest.create_message(
        channel=channel_id,
        components=components,
        mentions_everyone=False,
        user_mentions=[int(user_id)],
        role_mentions=False,
        **({"nonce": hashlib.sha256(f"candidate:{marker}".encode()).hexdigest()[:24]} if marker else {}),
    )


async def run_side_effects(
        bot, mongo, *, kind: str, ticket: dict,
        reason=None, marker: str | None = None, template=None,
):
    """Send the applicant's decision card. Returns the created message.

    ``marker`` stays out of visible text. It supplies the stable candidate
    nonce as well as the resolution-effects Mongo checkpoint identity.
    """
    if kind in {"close", "reopen"}:
        from . import lifecycle
        return await lifecycle.deliver_candidate(bot, ticket, kind, marker)
    if kind == KIND_APPROVE:
        return await apply_approval(
            bot, mongo, ticket=ticket, marker=marker, template=template,
        )
    return await apply_denial(
        bot, mongo, kind=kind, ticket=ticket, reason=reason, marker=marker, template=template,
    )


def _component_contains_marker(component, marker: str) -> bool:
    content = str(getattr(component, "content", "") or "")
    if any(
        line.strip() in {marker, f"-# {marker}"}
        for line in content.splitlines()
    ):
        return True
    return any(
        _component_contains_marker(child, marker)
        for child in (getattr(component, "components", ()) or ())
    )


def _component_contains_text(component, text: str) -> bool:
    content = str(getattr(component, "content", "") or "")
    if text in content:
        return True
    return any(
        _component_contains_text(child, text)
        for child in (getattr(component, "components", ()) or ())
    )


def _notification_parts(message):
    texts = []
    pictures = set()

    def visit(component):
        content = str(getattr(component, "content", "") or "")
        if content:
            texts.append(content)
        accessory = getattr(component, "accessory", None)
        media = getattr(accessory, "media", None)
        url = str(getattr(media, "url", media) or "")
        if url:
            pictures.add(unquote(urlsplit(url).path.rsplit("/", 1)[-1]))
        for child in getattr(component, "components", ()) or ():
            visit(child)

    content = str(getattr(message, "content", "") or "")
    if content:
        texts.append(content)
    for component in getattr(message, "components", ()) or ():
        visit(component)
    return texts, pictures


def _has_notification_shape(message, filename, mention):
    def visit(component):
        accessory = getattr(component, "accessory", None)
        media = getattr(accessory, "media", None)
        url = str(getattr(media, "url", media) or "")
        picture = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
        children = getattr(component, "components", ()) or ()
        if picture == filename and any(
            str(getattr(child, "content", "") or "").startswith((
                mention + " ", mention + ", ",
                TEST_APPROVAL_CARD_TITLE + "\n" + mention + " ",
                TEST_DENIAL_CARD_TITLE + "\n" + mention + " ",
            ))
            for child in children
        ):
            return True
        return any(visit(child) for child in children)

    return any(visit(component) for component in getattr(message, "components", ()) or ())


def _is_notification_card(message, kind: str, *, user_id=None) -> bool:
    """Applicant + fixed thumbnail first, historical fixed wording last.

    Author ownership is checked by both callers before this content matcher.
    REST history may omit nonce, so recognition never depends on it.
    """
    texts, pictures = _notification_parts(message)
    approved = kind == KIND_APPROVE
    expected, opposite = ("Approved.png", "Denied.png") if approved else ("Denied.png", "Approved.png")
    if opposite in pictures:
        return False
    if user_id is not None:
        mention = f"<@{int(user_id)}>"
        applicant_texts = [text for text in texts if text.startswith((mention + " ", mention + ", "))
                           or text.startswith((TEST_APPROVAL_CARD_TITLE + "\n" + mention + " ",
                                               TEST_DENIAL_CARD_TITLE + "\n" + mention + " "))]
        if applicant_texts:
            texts = applicant_texts
            if _has_notification_shape(message, expected, mention):
                return True
        elif any("<@" in text for text in texts) or pictures:
            return False
        # Historical fixed-word cards may predate applicant mentions. Retain
        # that final fallback only when no other applicant or stamp is present.
    titles = (
        (APPROVAL_CARD_TITLE, _PREVIOUS_APPROVAL_CARD_TITLE,
         _LEGACY_APPROVAL_CARD_TITLE, ACCOUNT_APPROVAL_CARD_TITLE,
         TEST_APPROVAL_CARD_TITLE)
        if kind == KIND_APPROVE
        else (DENIAL_CARD_TITLE, _LEGACY_DENIAL_CARD_TITLE, ACCOUNT_DENIAL_CARD_TITLE,
              TEST_DENIAL_CARD_TITLE)
    )
    return any(title in text.split("\n", 1)[0] for text in texts for title in titles)


async def _all_messages(rest, channel_id: int) -> list:
    iterator = rest.fetch_messages(channel_id)
    collect = getattr(iterator, "collect", None)
    if callable(collect):
        return list(await collect(list))
    to_list = getattr(iterator, "to_list", None)
    if callable(to_list):
        return list(await to_list())
    return list(await iterator)


async def _notification_exists(
    rest,
    channel_id: int,
    marker: str,
    *,
    bot_user_id: int,
    kind: str = "",
    message_id: int = 0,
    user_id: int | None = None,
) -> bool:
    """True if the applicant's decision notification was already delivered.

    Checked first by the message id recorded in the resolution-effects
    checkpoint, when there is one. Otherwise this walks the full candidate
    thread -- so a crash followed by heavy activity cannot push the
    notification beyond a fixed recent-message window and cause a duplicate
    -- matching the candidate nonce when exposed, then the exact applicant
    and fixed thumbnail shape, finally historical fixed words. An opposite
    decision stamp cannot match. Old ``-# {marker}`` cards remain recognised.
    """

    if kind in {"close", "reopen"}:
        nonce = hashlib.sha256(f"candidate:{marker}".encode()).hexdigest()[:24]
        return any(int(getattr(getattr(m, "author", None), "id", 0)) == bot_user_id
                   and str(getattr(m, "nonce", None)) == nonce
                   for m in await _all_messages(rest, channel_id))
    if message_id:
        try:
            message = await rest.fetch_message(channel_id, message_id)
        except hikari.NotFoundError:
            message = None
        if message is not None and int(
            getattr(getattr(message, "author", None), "id", 0)
        ) == int(bot_user_id):
            return True
    nonce = hashlib.sha256(f"candidate:{marker}".encode()).hexdigest()[:24]
    messages = await _all_messages(rest, channel_id)
    for message in messages:
        if int(getattr(getattr(message, "author", None), "id", 0)) != int(bot_user_id):
            continue
        if getattr(message, "webhook_id", None):
            continue
        _, pictures = _notification_parts(message)
        opposite = "Denied.png" if kind == KIND_APPROVE else "Approved.png"
        if kind and opposite in pictures:
            continue
        if str(getattr(message, "nonce", None)) == nonce:
            # A nonce is usable only for this applicant, never a neighbouring
            # staff, lifecycle or welcome message with coincidental metadata.
            texts, _ = _notification_parts(message)
            mention = f"<@{int(user_id)}>" if user_id is not None else None
            if mention is None or any(text.startswith((mention + " ", mention + ", "))
                                      or text.startswith((TEST_APPROVAL_CARD_TITLE + "\n" + mention + " ",
                                                          TEST_DENIAL_CARD_TITLE + "\n" + mention + " "))
                                      for text in texts):
                return True
        content = str(getattr(message, "content", "") or "")
        if any(
            line.strip() in {marker, f"-# {marker}"}
            for line in content.splitlines()
        ):
            return True
        if any(
            _component_contains_marker(component, marker)
            for component in (getattr(message, "components", ()) or ())
        ):
            return True
        if kind and _is_notification_card(message, kind, user_id=user_id):
            return True
    return False


async def _checkpoint_effect(
        mongo: MongoClient,
        ticket_id,
        marker: str,
        *,
        step: str,
        state: str,
        error: Exception | None = None,
        message_id: int | None = None,
        details: Mapping | None = None,
) -> bool:
    """Best-effort durable checkpoint; physical effects remain authoritative.

    ``message_id``, when given, is the Discord message this step delivered --
    recorded so a later retry can confirm delivery by id first, instead of
    scanning the thread (see `_notification_exists`).
    """
    now = store.utcnow()
    step_doc = {
        "state": state,
        "at": now,
        "error_type": type(error).__name__ if error else None,
    }
    if message_id:
        step_doc["message_id"] = int(message_id)
    if details:
        step_doc.update(dict(details))
    try:
        result = await store.update_one(
            mongo,
            {
                "_id": ticket_id,
                **store.RUNTIME_FILTER,
                "resolution_effects.marker": marker,
            },
            {
                "$set": {
                    f"resolution_effects.{step}": step_doc,
                    "resolution_effects.updated_at": now,
                    "updated_at": now,
                },
                "$inc": {"rev": 1},
                "$push": {"audit": {
                    "$each": [{
                        "event": f"resolution_{step}_{state}",
                        "at": now,
                        "effect_marker": marker,
                        "error_type": type(error).__name__ if error else None,
                    }],
                    "$slice": -store.MAX_AUDIT_ENTRIES,
                }},
            },
        )
        return bool(getattr(result, "matched_count", 0))
    except Exception:
        _log.exception("resolution checkpoint failed ticket=%s step=%s", ticket_id, step)
        return False


async def _finalize_effects(
    mongo: MongoClient,
    ticket_id,
    marker: str,
) -> bool:
    """Mark resolution effects complete once every step is already done.

    Only reached from `_process_resolution_effects_owned` when its `pending`
    list is empty, i.e. the notification, staff_context and hub steps each
    already checkpointed their own `state`/`at` (via `_checkpoint_effect`,
    this pass or an earlier one). Re-stamping those three sub-documents here
    used to overwrite honest per-step delivery times with the completion
    time -- so a notification delivered promptly on an earlier pass looked,
    in Mongo, exactly like it was delivered together with a staff_context
    step that only cleared on a later retry. This only ever touches the
    completion fields; the per-step docs are left as their own checkpoints
    recorded them.
    """
    now = store.utcnow()
    try:
        result = await store.update_one(
            mongo,
            {"_id": ticket_id, **store.RUNTIME_FILTER, "resolution_effects.marker": marker},
            {
                "$set": {
                    "resolution_effects.complete": True,
                    "resolution_effects.completed_at": now,
                    "resolution_effects.updated_at": now,
                    "updated_at": now,
                },
                "$inc": {"rev": 1},
                "$push": {"audit": {
                    "$each": [{
                        "event": "resolution_effects_complete",
                        "at": now,
                        "effect_marker": marker,
                    }],
                    "$slice": -store.MAX_AUDIT_ENTRIES,
                }},
            },
        )
        return bool(getattr(result, "matched_count", 0))
    except Exception:
        _log.exception("resolution final checkpoint failed ticket=%s", ticket_id)
        return False


def _resolution_kind(ticket: dict) -> str:
    effects = ticket.get("resolution_effects") or {}
    kind = effects.get("kind")
    if kind in {KIND_APPROVE, *DENIAL_TYPE, "close", "reopen"}:
        return kind
    if ticket.get("status") == "approved":
        return KIND_APPROVE
    return {
        "fwa_default": KIND_DENY_FWA,
        "main_default": KIND_DENY_MAIN,
        "custom": KIND_DENY_CUSTOM,
    }.get(ticket.get("denial_type"), KIND_DENY_CUSTOM)


async def _ensure_notification_thread_writable(rest, ticket: dict) -> None:
    """Temporarily reopen the candidate thread for a missing decision notice."""
    channel_id, _user_id = _thread_identity(ticket)
    channel = await rest.fetch_channel(channel_id)
    if bool(getattr(channel, "is_archived", False)):
        channel = await rest.edit_channel(
            channel_id,
            archived=False,
            reason="Delivering an updated ticket decision",
        )
    if bool(getattr(channel, "is_locked", False)):
        await rest.edit_channel(
            channel_id,
            locked=False,
            reason="Delivering an updated ticket decision",
        )


async def _delete_previous_decision_card(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        ticket: dict,
        effects: Mapping,
) -> None:
    """Remove the decision card an overturn is about to replace.

    Preferred by the message id checkpointed in the resolution being
    overturned (``resolution_effects.previous_notification_message_id``,
    carried over by ``store.transition``). A ticket resolved before that
    checkpoint existed has no id to go on; the fallback then scans the
    candidate thread for the newest bot-authored message that structurally
    matches either card kind (``_is_notification_card``) and deletes that.
    A 404 (already gone) is swallowed. Any other error is re-raised so the
    caller checkpoints the notification step ``failed`` instead of posting a
    new card over an old one that may still be sitting there -- the retry
    (via ``reconcile_pending_resolution_effects``) is idempotent: the
    checkpointed message id will 404 by then (already deleted) or the
    structural scan will find nothing, and ``_notification_exists`` still
    guards against the new card being posted twice.
    """
    channel_id, _user_id = _thread_identity(ticket)
    message_id = store.as_int(effects.get("previous_notification_message_id"))
    if not message_id:
        me = bot.get_me()
        if me is None:
            return
        try:
            messages = await _all_messages(bot.rest, channel_id)
        except Exception:
            _log.exception(
                "previous decision card scan failed ticket=%s", ticket.get("_id"),
            )
            raise
        candidates = [
            message for message in messages
            if int(getattr(getattr(message, "author", None), "id", 0)) == int(me.id)
            and not getattr(message, "webhook_id", None)
            and (
                _is_notification_card(message, KIND_APPROVE, user_id=_user_id)
                or _is_notification_card(message, KIND_DENY_CUSTOM, user_id=_user_id)
            )
        ]
        if not candidates:
            return
        message_id = int(max(candidates, key=lambda message: int(message.id)).id)
    try:
        await bot.rest.delete_message(channel_id, message_id)
    except hikari.NotFoundError:
        pass
    except Exception:
        _log.exception(
            "previous decision card deletion failed ticket=%s message=%s",
            ticket.get("_id"), message_id,
        )
        raise
    try:
        await store.update_one(
            mongo,
            {"_id": ticket["_id"], **store.RUNTIME_FILTER},
            {"$push": {"audit": {
                "$each": [{
                    "event": "previous_decision_card_removed",
                    "at": store.utcnow(),
                    "message_id": message_id,
                }],
                "$slice": -store.MAX_AUDIT_ENTRIES,
            }}},
        )
    except Exception:
        _log.exception(
            "previous decision card audit write failed ticket=%s", ticket.get("_id"),
        )


async def _acquire_resolution_effect_lease(
        mongo: MongoClient,
        ticket_id,
        marker: str,
    owner: str,
) -> dict | None:
    now = store.utcnow()
    return await mongo.tickets.find_one_and_update(
        {
            "_id": ticket_id,
            **store.RUNTIME_FILTER,
            "resolution_effects.marker": marker,
            "resolution_effects.complete": {"$ne": True},
            "$or": [
                {"resolution_effects.lease_until": {"$exists": False}},
                {"resolution_effects.lease_until": {"$lte": now}},
                {"resolution_effects.lease_owner": owner},
            ],
        },
        {"$set": {
            "resolution_effects.lease_owner": owner,
            "resolution_effects.lease_until": now + RESOLUTION_EFFECT_LEASE,
            "resolution_effects.updated_at": now,
        }},
        return_document=store.ReturnDocument.AFTER,
    )


async def _release_resolution_effect_lease(
        mongo: MongoClient,
        ticket_id,
        marker: str,
        owner: str,
) -> None:
    try:
        await store.update_one(
            mongo,
            {
                "_id": ticket_id,
                **store.RUNTIME_FILTER,
                "resolution_effects.marker": marker,
                "resolution_effects.lease_owner": owner,
            },
            {"$unset": {
                "resolution_effects.lease_owner": "",
                "resolution_effects.lease_until": "",
            }},
        )
    except Exception:
        _log.exception("resolution effect lease release failed ticket=%s", ticket_id)


def _staff_decision_components(ticket: dict, kind: str, *, template=None) -> list:
    if kind in {"close", "reopen"}:
        from . import lifecycle
        return lifecycle.components(ticket, kind, staff=True)
    approved = kind == KIND_APPROVE
    decision = "Approved" if approved else "Denied"
    number = testing_service.number_label(int(ticket.get("ticket_number") or 0)) if testing_service.is_test_ticket(ticket) else ticket.get("ticket_number")
    title = f"## {'✅' if approved else '❌'} {str(ticket.get('ticket_type') or 'main').upper()} #{number} · {decision}"
    account = ticket.get("ticket_type") == "account"
    body = ("Staff approved the account." if account else "Warriors United accepted the recruit.") if approved else (
        ticket.get("denial_reason") if kind == KIND_DENY_CUSTOM else _DENIAL_BODY[kind]
    )
    if template is not None and not testing_service.is_test_ticket(ticket):
        sections = template["sections"]
        if approved:
            field = "account_approved" if account else "application_approved"
            if sections[field]["body"] != ticket_decision_content.defaults("approval")["sections"][field]["body"]:
                body = sections[field]["body"]
        elif kind != KIND_DENY_CUSTOM:
            body = sections["fwa_reason" if kind == KIND_DENY_FWA else "main_reason"]["body"]
    if account and not approved and kind == KIND_DENY_CUSTOM:
        body = f"Staff denied the account.\n{body}"
    if testing_service.is_test_ticket(ticket):
        body = "TEST MODE — simulated decision.\n" + (ticket.get("denial_reason") or decision)
    return [Container(
        accent_color=WU_GREEN if approved else WU_RED,
        components=[
            Section(components=[Text(content=title), Text(content=(
                f"**{'Member' if account else 'Recruit'}:** <@{ticket['user_id']}>\n"
                f"**Handled by:** <@{ticket.get('handled_by')}>\n"
                f"**Decision time:** {ts(ticket.get('handled_at'), 'F')}"
            ))], accessory=Thumbnail(media=APPROVAL_THUMB if approved else DENIED_THUMB)),
            Text(content=str(body or "No denial reason recorded.")),
            *([Text(content="This decision replaces the earlier decision. We kept the earlier staff record.")]
              if (ticket.get("resolution_effects") or {}).get("overturn") else []),
            Media(items=[MediaItem(media="assets/Green_Footer.png" if approved else "assets/Red_Footer.png")]),
        ],
    )]


async def _deliver_staff_decision(bot, ticket: dict, kind: str, marker: str, *, skip_history=False, template=None):
    """Keep an append-only staff record, identified per resolution, without pings."""
    staff_id = int((ticket.get("location") or {}).get("staff_space_id") or 0)
    nonce = hashlib.sha256(f"staff:{marker}".encode()).hexdigest()[:24]
    me = bot.get_me()
    if me is None:
        raise RuntimeError("bot identity is unavailable")
    for message in ([] if skip_history else await _all_messages(bot.rest, staff_id)):
        if (int(getattr(getattr(message, "author", None), "id", 0)) == int(me.id)
                and str(getattr(message, "nonce", None)) == nonce):
            return message
    await _ensure_notification_thread_writable(
        bot.rest, {**ticket, "location": {**ticket['location'], "id": staff_id}}
    )
    return await bot.rest.create_message(
        channel=staff_id, components=_staff_decision_components(ticket, kind, template=template),
        mentions_everyone=False, user_mentions=False, role_mentions=False,
        nonce=nonce,
    )


async def _process_resolution_effects_owned(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        ticket: dict,
) -> store.Transition:
    """Run resolution effects while the caller owns the durable effect lease."""
    effects = ticket.get("resolution_effects") or {}
    marker = str(effects.get("marker") or "")
    kind = _resolution_kind(ticket)
    template = await _decision_template(mongo, ticket, kind)
    location_id = int((ticket.get("location") or {}).get("id") or 0)
    pending: list[tuple[str, Exception]] = []
    # Set by the GuildThreadDeleteEvent listener in handlers.py. A step that
    # needs the missing half of the pair is marked skipped (with an audit
    # note from _checkpoint_effect) instead of retried every 60s forever.
    candidate_thread_missing = ticket_runtime.thread_missing_has_role(ticket, "candidate")
    staff_thread_missing = ticket_runtime.thread_missing_has_role(ticket, "staff")

    async def rename_thread(role, missing, thread_id):
        step = f"thread_names_{role}"
        saved = effects.get(step) or {}
        saved_details = {
            key: saved[key] for key in ("target", "archived", "locked") if key in saved
        }
        try:
            if saved.get("state") in {"delivered", "skipped"}:
                return
            if missing or not thread_id:
                await _checkpoint_effect(
                    mongo, ticket["_id"], marker, step=step, state="skipped",
                )
                return
            public_name, staff_name = await thread_service.thread_names_for_ticket(mongo, ticket)
            target = public_name if role == "candidate" else staff_name

            async def save_flags(flags, *, _step=step):
                saved_details.update({"target": target, **flags})
                await _checkpoint_effect(
                    mongo, ticket["_id"], marker, step=_step, state="pending",
                    details={"target": target, "archived": flags["archived"], "locked": flags["locked"]},
                )

            async def current_marker():
                latest = await store.find_one(mongo, {"_id": ticket["_id"], **store.RUNTIME_FILTER})
                name_reconcile = (latest or {}).get("thread_name_reconcile") or {}
                name_lease_until = name_reconcile.get("lease_until")
                if (
                    latest is None
                    or str((latest.get("resolution_effects") or {}).get("marker") or "") != marker
                    or str(latest.get("status") or "") != str(ticket.get("status") or "")
                    or (await thread_service.thread_names_for_ticket(mongo, latest))[0 if role == "candidate" else 1] != target
                    or (name_reconcile.get("lease_owner")
                        and isinstance(name_lease_until, datetime)
                        and name_lease_until > datetime.now(timezone.utc))
                ):
                    raise RuntimeError("ticket decision was overturned before thread rename")

            await thread_service.rename_ticket_thread_for_status(
                bot.rest, thread_id, target,
                restore_state=saved if saved.get("archived") is not None else None,
                checkpoint_flags=save_flags,
                before_mutation=current_marker,
            )
            await _checkpoint_effect(
                mongo, ticket["_id"], marker, step=step, state="delivered",
                details=saved_details,
            )
        except Exception as exc:
            await _checkpoint_effect(
                mongo, ticket["_id"], marker, step=step, state="failed", error=exc,
                details=saved_details,
            )
            pending.append((f"{role} thread status name", exc))

    async def candidate_notice():
        notification = effects.get("notification") or {}
        notification_message_id = store.as_int(notification.get("message_id"))
        try:
            notification_state = notification.get("state")
            if notification_state not in {"delivered", "skipped"}:
                if candidate_thread_missing:
                    await _checkpoint_effect(
                        mongo, ticket["_id"], marker, step="notification", state="skipped",
                    )
                else:
                    me = bot.get_me()
                    if me is None:
                        raise RuntimeError("bot identity is unavailable")
                    sent_message = None
                    fresh = bool(effects.get("fast_delivery") and notification_state == "pending")
                    if fresh and not await _checkpoint_effect(
                        mongo, ticket["_id"], marker, step="notification", state="sending"
                    ):
                        raise RuntimeError("notification send checkpoint failed")
                    if fresh or not await _notification_exists(
                        bot.rest,
                        location_id,
                        marker,
                        bot_user_id=int(me.id),
                        kind=kind,
                        message_id=notification_message_id,
                        user_id=int(ticket["user_id"]),
                    ):
                        await _ensure_notification_thread_writable(bot.rest, ticket)
                        if effects.get("overturn"):
                            await _delete_previous_decision_card(bot, mongo, ticket, effects)
                        sent_message = await run_side_effects(
                            bot,
                            mongo,
                            kind=kind,
                            ticket=ticket,
                            reason=ticket.get("denial_reason"),
                            marker=marker,
                            template=template,
                        )
                    notification_message_id = (
                        store.as_int(getattr(sent_message, "id", 0))
                        or notification_message_id
                    )
                    await _checkpoint_effect(
                        mongo, ticket["_id"], marker, step="notification", state="delivered",
                        message_id=notification_message_id or None,
                    )
        except Exception as exc:
            await _checkpoint_effect(
                mongo, ticket["_id"], marker, step="notification", state="failed", error=exc
            )
            pending.append(("applicant notification", exc))

    async def staff_notice_delivery():
        # New decisions carry this obligation in Mongo. Historical completed
        # decisions are not retroactively announced during deployment.
        staff_notice = effects.get("staff_notification")
        if staff_notice is not None and staff_notice.get("state") not in {"delivered", "skipped"}:
            try:
                staff_id = int((ticket.get("location") or {}).get("staff_space_id") or 0)
                if staff_thread_missing or not staff_id:
                    await _checkpoint_effect(mongo, ticket["_id"], marker,
                        step="staff_notification", state="skipped")
                else:
                    fresh = bool(effects.get("fast_delivery") and staff_notice.get("state") == "pending")
                    if fresh and not await _checkpoint_effect(
                        mongo, ticket["_id"], marker, step="staff_notification", state="sending"
                    ):
                        raise RuntimeError("staff notification send checkpoint failed")
                    sent = await _deliver_staff_decision(bot, ticket, kind, marker, template=template, **({"skip_history": True} if fresh else {}))
                    if not await _checkpoint_effect(mongo, ticket["_id"], marker,
                        step="staff_notification", state="delivered", message_id=int(sent.id)):
                        raise RuntimeError("staff decision checkpoint failed")
            except Exception as exc:
                await _checkpoint_effect(mongo, ticket["_id"], marker,
                    step="staff_notification", state="failed", error=exc)
                pending.append(("staff decision notification", exc))

    async def staff_context_refresh():
        try:
            staff_context_state = (effects.get("staff_context") or {}).get("state")
            if staff_context_state in {"delivered", "skipped"}:
                pass
            elif staff_thread_missing:
                await _checkpoint_effect(
                    mongo, ticket["_id"], marker, step="staff_context", state="skipped",
                )
            else:
                # Decisions committed before linked-account snapshots existed have
                # nothing new to render; checkpoint them for upgrade-safe recovery.
                if (ticket.get("linked_accounts") or {}).get("version"):
                    from extensions.commands.tickets import console

                    await console.deliver_staff_identity_context(
                        bot,
                        mongo,
                        ticket,
                        reopen_terminal_thread=True,
                    )
                    state_id = f"ticket_staff_context:{ticket['_id']}"
                    context_state = await mongo.ticket_automation_state.find_one({
                        "_id": state_id,
                        "kind": "ticket_staff_context",
                    }) or {}
                    delivered_at = context_state.get("delivered_at")
                    requested_at = context_state.get("refresh_requested_at")
                    if (
                        context_state.get("delivery_state") != "delivered"
                        or context_state.get("lease_owner")
                        or not isinstance(delivered_at, datetime)
                        or not isinstance(requested_at, datetime)
                        or delivered_at < requested_at
                    ):
                        raise RuntimeError("latest staff context refresh remains pending")
                await _checkpoint_effect(
                    mongo,
                    ticket["_id"],
                    marker,
                    step="staff_context",
                    state="delivered",
                )
        except Exception as exc:
            await _checkpoint_effect(
                mongo,
                ticket["_id"],
                marker,
                step="staff_context",
                state="failed",
                error=exc,
            )
            pending.append(("staff account context", exc))

    async def hub_refresh():
        try:
            if testing_service.is_test_scope(mongo):
                await _checkpoint_effect(
                    mongo, ticket["_id"], marker, step="hub", state="skipped"
                )
            elif (effects.get("hub") or {}).get("state") != "requested":
                from extensions.commands.tickets import console

                queued = await console.request_hub_refresh_best_effort(
                    bot, mongo, reason=f"ticket {ticket.get('status')}"
                )
                if not queued:
                    raise RuntimeError("hub refresh was not queued")
                await _checkpoint_effect(
                    mongo, ticket["_id"], marker, step="hub", state="requested"
                )
        except Exception as exc:
            await _checkpoint_effect(
                mongo, ticket["_id"], marker, step="hub", state="failed", error=exc
            )
            pending.append(("console refresh", exc))

    async def timed_step(label, operation):
        started = time.monotonic()
        try:
            return await operation
        finally:
            _log.info("ticket_resolution_timing ticket=%s step=%s elapsed_ms=%d",
                      ticket["_id"], label, (time.monotonic() - started) * 1000)

    async def candidate_lane():
        await timed_step("candidate_notice", candidate_notice())
        await timed_step("candidate_name", rename_thread("candidate", candidate_thread_missing, location_id))

    async def staff_lane():
        staff_id = int((ticket.get("location") or {}).get("staff_space_id") or 0)
        await timed_step("staff_notice", staff_notice_delivery())
        await timed_step("staff_name", rename_thread("staff", staff_thread_missing, staff_id))
        await timed_step("staff_context", staff_context_refresh())

    # Independent channels progress together. Within each channel, finish delivery
    # before renaming so archive/unlock restoration cannot race a message send.
    # Wait for all lanes even if one raises, before releasing the durable lease.
    results = await asyncio.gather(candidate_lane(), staff_lane(),
                                   timed_step("hub", hub_refresh()), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result

    if kind in {"close", "reopen"} and not pending:
        try:
            from . import lifecycle
            await lifecycle.finish_effects(bot, mongo, ticket, kind)
        except Exception as exc:
            pending.append(("ticket archive/access updates", exc))

    if pending:
        latest = await store.find_one(
            mongo, {"_id": ticket["_id"], **store.RUNTIME_FILTER}
        )
        return store.Transition(
            store.EFFECT_FAILED,
            latest or ticket,
            "; ".join(
                f"{type(error).__name__}: {label} is pending"
                for label, error in pending
            ),
        )

    finalized = await _finalize_effects(mongo, ticket["_id"], marker)
    latest = await store.find_one(
        mongo, {"_id": ticket["_id"], **store.RUNTIME_FILTER}
    )
    if not finalized:
        return store.Transition(
            store.EFFECT_FAILED,
            latest or ticket,
            "resolution completion checkpoint is pending",
        )
    return store.Transition(store.WON, latest or ticket)


async def process_resolution_effects(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        ticket: dict,
) -> store.Transition:
    """Reconcile notify -> staff context -> hub without duplicating notifications."""
    effects = ticket.get("resolution_effects") or {}
    if effects.get("complete"):
        return store.Transition(store.WON, ticket, "effects already complete")
    marker = str(effects.get("marker") or "")
    if not marker:
        return store.Transition(store.EFFECT_FAILED, ticket, "resolution marker is missing")
    kind = _resolution_kind(ticket)
    location_id = int((ticket.get("location") or {}).get("id") or 0)
    if not location_id:
        return store.Transition(store.EFFECT_FAILED, ticket, "ticket thread is missing")
    owner = uuid.uuid4().hex
    try:
        leased = await _acquire_resolution_effect_lease(
            mongo, ticket["_id"], marker, owner
        )
    except Exception as exc:
        _log.exception("resolution effect lease acquisition failed ticket=%s", ticket.get("_id"))
        return store.Transition(
            store.EFFECT_FAILED,
            ticket,
            f"{type(exc).__name__}: resolution delivery is pending",
        )
    if leased is None:
        latest = await store.find_one(
            mongo, {"_id": ticket["_id"], **store.RUNTIME_FILTER}
        )
        if ((latest or {}).get("resolution_effects") or {}).get("complete"):
            return store.Transition(store.WON, latest, "effects already complete")
        return store.Transition(
            store.EFFECT_FAILED,
            latest or ticket,
            "another worker is delivering this decision",
        )
    try:
        return await _process_resolution_effects_owned(bot, mongo, leased)
    finally:
        await _release_resolution_effect_lease(
            mongo, ticket["_id"], marker, owner
        )


# Tracks in-flight background effect runs so asyncio does not garbage-collect
# a Task that nothing else holds a reference to (a task with no other
# referrers can be swept mid-run, silently dropping the applicant
# notification, staff context delivery, and hub refresh it was doing).
_background_effect_tasks: set[asyncio.Task] = set()


def _on_background_effects_done(task: asyncio.Task) -> None:
    _background_effect_tasks.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        _log.error(
            "background resolution effects task %s failed", task.get_name(),
            exc_info=exc,
        )
        return
    # `process_resolution_effects` never raises for a step that failed --
    # it reports failure as `Transition(EFFECT_FAILED, ...)` so the reason
    # and partial doc survive -- so a failed applicant notification only
    # shows up here by reading the result, not by catching an exception.
    result = task.result()
    if not result.won:
        _log.error(
            "[Tickets] resolution effects incomplete ticket=%s reason=%s",
            (result.doc or {}).get("_id"), result.reason,
        )


def _schedule_resolution_effects(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        ticket: dict,
) -> asyncio.Task:
    """Run `process_resolution_effects` off the click path.

    The decision itself (`store.transition`) has already committed by the
    time this is called; everything `process_resolution_effects` does from
    here -- the candidate-thread scan, the decision card, staff-context
    delivery, the hub refresh -- is idempotent and reconciled on its own by
    `reconcile_pending_resolution_effects` on startup, so a crash mid-task
    is already handled without the caller waiting on it.
    """
    task = asyncio.create_task(
        process_resolution_effects(bot, mongo, ticket),
        name=f"ticket-resolution-effects:{ticket.get('_id')}",
    )
    _background_effect_tasks.add(task)
    task.add_done_callback(_on_background_effects_done)
    return task


async def wait_for_background_effects() -> None:
    """Test helper: await every in-flight background effects task, then clear it.

    Production code never calls this -- the whole point of scheduling these
    as background tasks is that nothing on the click path waits for them.
    """
    tasks = list(_background_effect_tasks)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _background_effect_tasks.clear()


async def reconcile_pending_resolution_effects(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        limit: int = 100,
) -> dict[str, int]:
    pending = await store.find(mongo, {
        **store.RUNTIME_FILTER,
        "status": {"$in": ["approved", "denied", "closed", "open"]},
        "resolution_effects.complete": {"$ne": True},
        "resolution_effects.marker": {"$exists": True},
    })
    counts = {"processed": 0, "completed": 0, "pending": 0}
    for ticket in pending[:max(1, int(limit))]:
        counts["processed"] += 1
        result = await process_resolution_effects(bot, mongo, ticket)
        if result.won:
            counts["completed"] += 1
        else:
            counts["pending"] += 1
    return counts


_resolution_reconciler_task: asyncio.Task | None = None


async def _recover_live_account_syncs(
        mongo: MongoClient,
        *,
        bot: hikari.GatewayBot | None = None,
) -> dict[str, int]:
    """Sweep durable account failures while the process remains online."""

    coc_client = account_sync.configured_coc_client()
    if coc_client is None:
        return {"processed": 0, "completed": 0, "failed": 0}

    async def queue_context(ticket: dict) -> str | None:
        from extensions.commands.tickets import console

        return await console.queue_staff_identity_context(mongo, ticket)

    counts = await account_sync.recover_pending_account_syncs(
        mongo,
        coc_client,
        after_sync=queue_context,
    )
    if bot is not None:
        from extensions.commands.tickets import console

        context = await console.recover_pending_staff_identity_contexts(
            bot=bot,
            mongo=mongo,
        )
        counts["context_processed"] = int(context.get("processed", 0))
        counts["context_failed"] = int(context.get("failed", 0))
    return counts


async def _resolution_reconciler(bot: hikari.GatewayBot, mongo: MongoClient) -> None:
    while True:
        try:
            counts = await reconcile_pending_resolution_effects(bot, mongo)
            name_counts = await thread_service.recover_pending_thread_name_reconciles(bot, mongo)
            account_counts = await _recover_live_account_syncs(mongo, bot=bot)
            if (
                account_counts.get("failed")
                or account_counts.get("context_failed")
                or account_counts.get("processed", 0) >= 25
                or account_counts.get("context_processed", 0) >= 25
                or name_counts.get("failed")
                or name_counts.get("processed", 0) >= 50
            ):
                counts["pending"] = 1
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.exception("ticket resolution reconciliation pass failed")
            counts = {"pending": 1}
        await asyncio.sleep(60 if counts.get("pending") else 300)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def recover_resolution_effects(
        _: hikari.StartedEvent,
        mongo: MongoClient = lightbulb.di.INJECTED,
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
) -> None:
    global _resolution_reconciler_task
    if _resolution_reconciler_task is None or _resolution_reconciler_task.done():
        _resolution_reconciler_task = asyncio.create_task(
            _resolution_reconciler(bot, mongo), name="ticket-resolution-reconciler"
        )


async def stop_resolution_reconciler() -> None:
    """Cancel, await, and release the package-owned resolution worker."""
    global _resolution_reconciler_task
    task = _resolution_reconciler_task
    _resolution_reconciler_task = None
    if task is None:
        return
    if not task.done():
        task.cancel()
    result = await asyncio.gather(task, return_exceptions=True)
    error = result[0] if result else None
    if isinstance(error, Exception) and not isinstance(error, asyncio.CancelledError):
        _log.error(
            "ticket resolution reconciler stopped after %s", type(error).__name__
        )


async def _queue_and_deliver_latest_staff_context(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        ticket: dict,
        snapshot: account_sync.AccountSnapshot,
) -> bool:
    """Transfer an account obligation to the outbox, then attempt it now."""

    from extensions.commands.tickets import console

    started = time.monotonic()
    try:
        if account_sync.staff_context_refresh_required(ticket):
            state_id = await console.queue_staff_identity_context(mongo, ticket)
            if not state_id:
                return False
            if not await account_sync.confirm_staff_context_queued(
                mongo,
                ticket["_id"],
                account_revision=snapshot.revision,
            ):
                return False
        terminal = str(ticket.get("status") or "") in {"approved", "denied"}
        await console.deliver_staff_identity_context(
            bot,
            mongo,
            ticket,
            reopen_terminal_thread=terminal,
            open_only_refresh=not terminal,
        )
        return True
    except asyncio.CancelledError:
        raise
    except Exception:
        _log.exception(
            "ticket staff identity refresh could not be queued ticket=%s",
            ticket.get("_id"),
        )
        return False

    finally:
        _log.info("ticket_resolution_timing ticket=%s step=preapproval_staff_context elapsed_ms=%d",
                  ticket.get("_id"), (time.monotonic() - started) * 1000)


async def _resolve_ticket(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        ticket_id,
        member: hikari.Member,
        actor_name: str,
        kind: str,
        reason: str | None = None,
        expected_status: str = "open",
        expected_rev: int | None = None,
        expected_activity_revision: int | None = None,
        expected_inactivity_token: str | None = None,
        override: dict | None = None,
        prior_effect_marker: str | None = None,
        prior_effects_legacy_baseline: bool = False,
        coc_client: coc.Client | None = None,
) -> store.Transition:
    """Authorize, enforce flags, CAS status, then run effects exactly once."""
    if coc_client is None:
        coc_client = account_sync.configured_coc_client()
    if not await perms.is_ticket_staff(member, mongo):
        return store.Transition(store.UNAUTHORIZED, None, "recruiter permission required")
    if kind not in {KIND_APPROVE, *DENIAL_TYPE}:
        raise ValueError("unknown ticket resolution kind")
    if kind == KIND_DENY_CUSTOM:
        reason = str(reason or "").strip()
        if not 5 <= len(reason) <= 1000:
            return store.Transition(store.BLOCKED, None, "custom denial reason must be 5-1000 characters")

    ticket = await store.find_one(mongo, {"_id": ticket_id, **store.RUNTIME_FILTER})
    if ticket is None:
        return store.Transition(store.MISSING, None)
    if ticket.get("ticket_type") == "staff":
        return store.Transition(
            store.BLOCKED, ticket, "Staff requests end with Done, not a decision."
        )
    if not await perms.can_handle(member, mongo, ticket.get("ticket_type")):
        return store.Transition(
            store.UNAUTHORIZED, None, "permission required for this request type"
        )
    if ticket.get("ticket_type") == "account" and kind in {KIND_DENY_FWA, KIND_DENY_MAIN}:
        return store.Transition(
            store.BLOCKED, ticket, "Write a reason to deny an account."
        )
    lifecycle_effects = ticket.get("resolution_effects") or {}
    if lifecycle_effects.get("kind") in {"close", "reopen"} and not lifecycle_effects.get("complete"):
        return store.Transition(store.BLOCKED, ticket, "The close/reopen update is still finishing. Try again shortly.")
    if testing_service.is_test_scope(mongo):
        if not testing_service.is_test_ticket(ticket):
            return store.Transition(store.BLOCKED, None, "unmarked test ticket")
        window = await testing_service.active_window(mongo)
        if window is None or ticket.get("window_generation") != window.get("generation"):
            return store.Transition(store.BLOCKED, ticket, "this test window has ended")
        extra = {}
        if kind != KIND_APPROVE:
            extra["denial_type"] = DENIAL_TYPE[kind]
            if reason:
                extra["denial_reason"] = reason
        previous_message_id = store.as_int(
            ((ticket.get("resolution_effects") or {}).get("notification") or {}).get("message_id")
        ) or None
        result = await store.transition(
            mongo, ticket_id,
            to_status="approved" if kind == KIND_APPROVE else "denied",
            actor_id=member.id, actor_name=actor_name,
            expect=expected_status, expected_rev=expected_rev,
            expected_activity_revision=expected_activity_revision,
            expected_inactivity_token=expected_inactivity_token,
            extra=extra, overrides=override, effect_kind=kind,
            prior_effect_marker=prior_effect_marker,
            prior_effects_legacy_baseline=prior_effects_legacy_baseline,
            previous_notification_message_id=previous_message_id,
        )
        if result.won:
            _schedule_resolution_effects(testing_service.test_bot(bot, mongo), mongo, result.doc)
        return result
    # Only meaningful on an override (overturn): the card this resolution's
    # own effects will delete before posting a replacement. Read here,
    # before store.transition() replaces resolution_effects wholesale.
    previous_notification_message_id = store.as_int(
        ((ticket.get("resolution_effects") or {}).get("notification") or {}).get(
            "message_id"
        )
    ) or None
    if override is not None:
        effects = ticket.get("resolution_effects") or {}
        marker = str(prior_effect_marker or "")
        legacy_baseline = bool(
            prior_effects_legacy_baseline
            and store.is_markerless_legacy_terminal(ticket)
        )
        if not legacy_baseline and (
            not marker or str(effects.get("marker") or "") != marker
        ):
            return store.Transition(store.LOST, ticket, "prior resolution changed")
        if not legacy_baseline and effects.get("complete") is not True:
            return store.Transition(
                store.BLOCKED,
                ticket,
                OVERRIDE_EFFECT_PENDING_MESSAGE,
            )
    sync_retry: dict | None = None
    snapshot = account_sync.snapshot_from_ticket(ticket)
    sync_source = (
        account_sync.SOURCE_FINAL_APPROVE
        if kind == KIND_APPROVE
        else account_sync.SOURCE_FINAL_DENY
    )
    if coc_client is None:
        if kind == KIND_APPROVE:
            try:
                failed = await account_sync.record_ticket_account_failure(
                    mongo,
                    ticket_id,
                    source=sync_source,
                    error="ClashClientUnavailable",
                )
            except account_sync.AccountSyncError:
                failed = None
            if failed is not None and failed.ticket is not None:
                ticket = failed.ticket
                snapshot = failed.snapshot
            else:
                snapshot = account_sync.AccountSnapshot(
                    state=account_sync.STATE_FAILED,
                    current_accounts=snapshot.current_accounts,
                    current_tags=snapshot.current_tags,
                    observed_tags=snapshot.observed_tags,
                    retry_required=True,
                    source=sync_source,
                    last_attempt_at=store.utcnow(),
                    last_success_at=snapshot.last_success_at,
                    error="ClashClientUnavailable",
                    revision=snapshot.revision,
                )
        else:
            sync_retry = {
                "source": sync_source,
                "error": "ClashClientUnavailable",
            }
            snapshot = account_sync.AccountSnapshot(
                state=account_sync.STATE_FAILED,
                current_accounts=snapshot.current_accounts,
                current_tags=snapshot.current_tags,
                observed_tags=snapshot.observed_tags,
                retry_required=True,
                source=sync_source,
                last_attempt_at=store.utcnow(),
                last_success_at=snapshot.last_success_at,
                error=sync_retry["error"],
                revision=snapshot.revision + 1,
            )
    else:
        try:
            sync_started = time.monotonic()
            synced = await account_sync.sync_ticket_accounts(
                mongo,
                coc_client,
                ticket_id,
                source=sync_source,
            )
            _log.info("ticket_resolution_timing ticket=%s step=account_sync elapsed_ms=%d",
                      ticket_id, (time.monotonic() - sync_started) * 1000)
        except account_sync.AccountSyncError:
            latest = await store.find_one(
                mongo, {"_id": ticket_id, **store.RUNTIME_FILTER}
            )
            if latest is None:
                return store.Transition(store.MISSING, None)
            ticket = latest
            snapshot = account_sync.snapshot_from_ticket(ticket)
            sync_retry = {
                "source": sync_source,
                "error": "AccountSyncCASFailed",
            }
            snapshot = account_sync.AccountSnapshot(
                state=account_sync.STATE_FAILED,
                current_accounts=snapshot.current_accounts,
                current_tags=snapshot.current_tags,
                observed_tags=snapshot.observed_tags,
                retry_required=True,
                source=sync_source,
                last_attempt_at=store.utcnow(),
                last_success_at=snapshot.last_success_at,
                error=sync_retry["error"],
                revision=snapshot.revision + 1,
            )
        else:
            if synced.ticket is None:
                return store.Transition(store.MISSING, None)
            ticket = synced.ticket
            snapshot = synced.snapshot
    if kind == KIND_APPROVE and account_sync.staff_context_refresh_required(ticket):
        # Context delivery has its own durable retry obligation. The recruiter
        # has made the decision; a delayed refresh must not veto that decision.
        await _queue_and_deliver_latest_staff_context(bot, mongo, ticket, snapshot)
    if kind == KIND_APPROVE and not snapshot.current_tags:
        return store.Transition(
            store.BLOCKED, ticket, "approval requires at least one linked Clash account"
        )
    target = "approved" if kind == KIND_APPROVE else "denied"
    extra = {}
    if kind == KIND_APPROVE and (ticket.get("linked_accounts") or {}).get("approval_review", {}).get("state") == "pending":
        extra.update({
            "linked_accounts.approval_review.state": "acknowledged",
            "linked_accounts.approval_review.acknowledged_at": store.utcnow(),
            "linked_accounts.approval_review.acknowledged_by": member.id,
        })
    if kind != KIND_APPROVE:
        extra["denial_type"] = DENIAL_TYPE[kind]
        if reason:
            extra["denial_reason"] = reason
    transition_kwargs = {
        "to_status": target,
        "actor_id": member.id,
        "actor_name": actor_name,
        "expect": expected_status,
        "expected_rev": (
            max(0, int(ticket.get("rev") or 0))
            if kind == KIND_APPROVE and expected_rev is None and override is None
            else expected_rev
        ),
        "extra": extra,
        "overrides": override,
        "effect_kind": kind,
        "prior_effect_marker": prior_effect_marker,
        "prior_effects_legacy_baseline": prior_effects_legacy_baseline,
        "linked_account_snapshot": {
            "state": snapshot.state,
            "revision": snapshot.revision,
            "current_tags": snapshot.current_tags,
            "retry_required": snapshot.retry_required,
        },
        "linked_account_retry": sync_retry,
        "expected_linked_account_revision": account_sync.snapshot_from_ticket(
            ticket
        ).revision,
        "previous_notification_message_id": previous_notification_message_id,
    }
    if expected_activity_revision is not None:
        transition_kwargs["expected_activity_revision"] = expected_activity_revision
    if expected_inactivity_token is not None:
        transition_kwargs["expected_inactivity_token"] = expected_inactivity_token
    if kind == KIND_APPROVE:
        try:
            async with flag_store.identity_guard(
                mongo,
                discord_ids=ticket.get("user_id"),
                player_tags=ticket.get("player_tags") or (),
            ):
                blocker = await flag_store.active_blacklist(
                    mongo,
                    user_id=ticket.get("user_id"),
                    player_tags=ticket.get("player_tags") or (),
                )
                if blocker is not None:
                    return store.Transition(
                        store.BLOCKED,
                        ticket,
                        "applicant is blacklisted",
                        blocker=blocker,
                    )
                # The lookup and blacklist check can take long enough for a
                # recruiter role change to arrive.  Authorization is required
                # at the write boundary, not only when the action began.
                if not await perms.can_handle(member, mongo, ticket.get("ticket_type")):
                    return store.Transition(
                        store.UNAUTHORIZED, None, "recruiter permission required"
                    )
                result = await store.transition(mongo, ticket_id, **transition_kwargs)
        except flag_store.IdentityLockBusy as exc:
            return store.Transition(store.BLOCKED, ticket, str(exc))
    else:
        if not await perms.can_handle(member, mongo, ticket.get("ticket_type")):
            return store.Transition(
                store.UNAUTHORIZED, None, "recruiter permission required"
            )
        result = await store.transition(mongo, ticket_id, **transition_kwargs)
    if not result.won:
        return result
    # The decision itself is already committed at this point. Everything
    # process_resolution_effects still has to do -- the candidate-thread
    # scan, the decision card, staff-context delivery, the hub refresh --
    # can take seconds to tens of seconds, and none of it needs to finish
    # before the clicker sees a result: it is idempotent and reconciled on
    # its own by reconcile_pending_resolution_effects on startup, so a
    # crash mid-task loses nothing. Only failing to even schedule it should
    # still surface as EFFECT_FAILED.
    try:
        _schedule_resolution_effects(bot, mongo, result.doc)
    except Exception as exc:
        _log.exception(
            "failed to schedule resolution effects ticket=%s", ticket_id,
        )
        return store.Transition(
            store.EFFECT_FAILED,
            result.doc,
            f"{type(exc).__name__}: resolution effects could not be scheduled",
        )
    return result


async def approve_ticket(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        ticket_id,
        member: hikari.Member,
        actor_name: str,
        expected_status: str = "open",
        expected_rev: int | None = None,
        override: dict | None = None,
        prior_effect_marker: str | None = None,
        prior_effects_legacy_baseline: bool = False,
        coc_client: coc.Client | None = None,
) -> store.Transition:
    return await _resolve_ticket(
        bot, mongo, ticket_id=ticket_id, member=member, actor_name=actor_name,
        kind=KIND_APPROVE, expected_status=expected_status,
        expected_rev=expected_rev, override=override,
        prior_effect_marker=prior_effect_marker,
        prior_effects_legacy_baseline=prior_effects_legacy_baseline,
        coc_client=coc_client,
    )


async def deny_ticket(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        ticket_id,
        member: hikari.Member,
        actor_name: str,
        kind: str,
        reason: str | None = None,
        expected_status: str = "open",
        expected_rev: int | None = None,
        expected_activity_revision: int | None = None,
        expected_inactivity_token: str | None = None,
        override: dict | None = None,
        prior_effect_marker: str | None = None,
        prior_effects_legacy_baseline: bool = False,
        coc_client: coc.Client | None = None,
) -> store.Transition:
    if kind not in DENIAL_TYPE:
        raise ValueError("kind must be deny_fwa, deny_main, or deny_custom")
    return await _resolve_ticket(
        bot, mongo, ticket_id=ticket_id, member=member, actor_name=actor_name,
        kind=kind, reason=reason, expected_status=expected_status,
        expected_rev=expected_rev, override=override,
        expected_activity_revision=expected_activity_revision,
        expected_inactivity_token=expected_inactivity_token,
        prior_effect_marker=prior_effect_marker,
        prior_effects_legacy_baseline=prior_effects_legacy_baseline,
        coc_client=coc_client,
    )


# --- overturning a decided ticket from the console ---------------------------

OVERTURN_NOT_DECIDED_MESSAGE = "This ticket has not been decided yet."


async def _remove_granted_roles(bot: hikari.GatewayBot, ticket: Mapping) -> None:
    """Undo whatever roles the earlier approval granted, if any were recorded.

    Nothing in this pipeline grants roles yet, so `granted_role_ids` is
    normally absent and this is a no-op. It exists so that whenever approval
    does start granting a role, it only has to record the id here to make
    deny-after-approve overturn-safe automatically.
    """
    role_ids = [
        int(value) for value in (ticket.get("granted_role_ids") or ()) if int(value or 0)
    ]
    if not role_ids:
        return
    guild_id = int(ticket.get("guild_id") or 0)
    user_id = int(ticket.get("user_id") or 0)
    if not guild_id or not user_id:
        return
    for role_id in role_ids:
        try:
            await bot.rest.remove_role_from_member(
                guild_id, user_id, role_id,
                reason="Approval overturned to a denial",
            )
        except Exception:
            _log.exception(
                "overturn role removal failed ticket=%s role=%s",
                ticket.get("_id"), role_id,
            )


async def overturn_ticket(
        bot: hikari.GatewayBot,
        mongo: MongoClient,
        *,
        ticket_id,
        member: hikari.Member,
        actor_name: str,
        to_status: str,
        reason: str | None = None,
        coc_client: coc.Client | None = None,
) -> store.Transition:
    """Flip a decided ticket the other way. Any recruiter may do this.

    Reuses the normal approve/deny path with the same override CAS the
    legacy race-loss flow uses, so the candidate thread gets a fresh decision
    card (unarchived first if Discord had auto-archived it, then posted --
    never re-archived) and approve-after-deny still runs the usual approval
    checks (blacklist, linked accounts). Deny-after-approve additionally
    removes whatever roles the earlier approval granted.
    """
    if to_status not in schema.TERMINAL_STATUSES:
        raise ValueError("to_status must be approved or denied")
    if not await perms.is_ticket_staff(member, mongo):
        return store.Transition(store.UNAUTHORIZED, None, "recruiter permission required")
    current = await store.find_one(mongo, {"_id": ticket_id, **store.RUNTIME_FILTER})
    if current is None:
        return store.Transition(store.MISSING, None)
    if current.get("ticket_type") == "staff" or not await perms.can_handle(
        member, mongo, current.get("ticket_type")
    ):
        return store.Transition(
            store.UNAUTHORIZED, None, "recruiter permission required"
        )
    if current.get("status") not in schema.TERMINAL_STATUSES:
        return store.Transition(store.LOST, current, OVERTURN_NOT_DECIDED_MESSAGE)
    if current.get("status") == to_status:
        return store.Transition(store.LOST, current, f"already {to_status}")

    effects = current.get("resolution_effects") or {}
    prior_effect_marker = str(effects.get("marker") or "")
    prior_effects_legacy_baseline = (
        not prior_effect_marker and store.is_markerless_legacy_terminal(current)
    )
    if not prior_effect_marker and not prior_effects_legacy_baseline:
        return store.Transition(store.BLOCKED, current, OVERRIDE_EFFECT_PENDING_MESSAGE)
    if not prior_effects_legacy_baseline and effects.get("complete") is not True:
        return store.Transition(store.BLOCKED, current, OVERRIDE_EFFECT_PENDING_MESSAGE)

    prior = _prior(current)
    # No expected_rev snapshot here: the ticket is re-fetched inside
    # store.transition() right before the CAS, after the account-sync
    # network round-trip, so a snapshot taken now would be stale. The
    # status filter (expected_status/override["status"]) is the only guard;
    # store.transition() reads the current revision itself.
    common = dict(
        ticket_id=ticket_id,
        member=member,
        actor_name=actor_name,
        expected_status=current.get("status"),
        override={
            "status": current.get("status"),
            "by": prior["by"],
            "by_name": None,
            "at": prior["at"],
        },
        prior_effect_marker=prior_effect_marker,
        prior_effects_legacy_baseline=prior_effects_legacy_baseline,
        coc_client=coc_client,
    )
    if to_status == "approved":
        return await approve_ticket(bot, mongo, **common)

    reason = str(reason or "").strip()
    if not 5 <= len(reason) <= 1000:
        return store.Transition(
            store.BLOCKED, current, "custom denial reason must be 5-1000 characters"
        )
    result = await deny_ticket(bot, mongo, kind=KIND_DENY_CUSTOM, reason=reason, **common)
    if result.won and not testing_service.is_test_scope(mongo):
        await _remove_granted_roles(bot, current)
    return result


# --- losing the race ---------------------------------------------------------

def _prior(current: dict) -> dict:
    """Who resolved it first, and when, from whichever pair of fields was written."""
    if current.get("status") == "approved":
        return {"verb": "approved", "by": current.get("approved_by"), "at": current.get("approved_at")}
    return {"verb": "denied", "by": current.get("denied_by"), "at": current.get("denied_at")}
