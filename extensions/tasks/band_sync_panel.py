# Channel panel and DM interactions for the FWA sync panel (docs/band-sync-panel.md).
#
# Owns every component builder and register_action handler this brief adds: the one
# Components V2 Container per event, styled like band_monitor's old red panel (D001),
# carrying Yes / Maybe / No / DM me the time and a reminder select in the channel
# (D002, D003). Interactive DMs mirror the response controls; scheduled reminder DMs
# are passive timestamp notices.
#
# Deliberately does NOT import extensions.tasks.band_sync_ical - that module imports
# THIS one (to post/replace the panel on discovery and to render DM content from
# deliver_outstanding), so the reverse import would cycle. Everything this module needs
# from Mongo is read directly through the four fwa_sync_* collections.

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from weakref import WeakValueDictionary

import hikari
import lightbulb
from hikari.impl import (
    ContainerComponentBuilder as Container,
    InteractiveButtonBuilder as Button,
    LinkButtonBuilder as LinkButton,
    MessageActionRowBuilder as ActionRow,
    SelectOptionBuilder as SelectOption,
    SeparatorComponentBuilder as Separator,
    TextDisplayComponentBuilder as Text,
    TextSelectMenuBuilder as TextSelectMenu,
)

from extensions.components import register_action
from extensions.tasks import band_monitor
from extensions.tasks import band_sync_schema as schema
from utils.band_ical_parser import discord_timestamp, normalize_start
from utils.constants import WU_GOLD
from utils.emoji import EmojiType, emojis
from utils.mongo import MongoClient

BAND_LINK_LABEL = "Check Sync Time on BAND"
BAND_LINK_EMOJI = EmojiType("<:BAND:1549523677337358436>")
DM_ME_EMOJI = EmojiType("<a:mail:1549528319760924722>")
DM_ME_LABEL = "DM Me the Sync Time"
STATUS_LINE = {
    "in": f"{str(emojis.yes)} Available",
    "maybe": f"{str(emojis.maybe)} Maybe",
    "no": f"{str(emojis.no)} Unavailable",
    None: "*not answered yet*",
}
REMINDER_LABEL = {
    "60": "1 hour before",
    "10": "10 minutes before",
    "0": "at sync time",
}
MSG_PASSED = "This sync has passed."
MSG_OPT_IN_FIRST = "Select Yes or Maybe first. Then select your reminders."

# D006, 2026-12-30: retain the latest DM through the sync, including late sends.
DM_AFTER_SYNC_SECONDS = 600
DM_MIN_VISIBLE_SECONDS = 300

# Tasks scheduled by _schedule_dm_delete, kept alive here (not by the caller) so they
# are never garbage-collected mid-sleep - same pattern as
# extensions/commands/recruit/questions.py's _warning_delete_tasks. This module has no
# loader/listener of its own (see the note above), so band_sync_ical.py's
# on_bot_stopping calls cancel_dm_delete_tasks() directly for a clean shutdown.
_dm_delete_tasks: set = set()
_dm_delete_by_response: dict = {}
_dm_locks: WeakValueDictionary = WeakValueDictionary()
_event_locks: WeakValueDictionary = WeakValueDictionary()
_untracked_dms: dict = {}
_untracked_dm_worker = None
_untracked_dm_changed = None

PERMANENT_DM_ERRORS = (
    hikari.BadRequestError,
    hikari.UnauthorizedError,
    hikari.ForbiddenError,
    hikari.NotFoundError,
)

# No lightbulb.Loader here on purpose: this module has no commands or listeners of its
# own, only @register_action handlers, which run at import time. It is not scanned by
# utils/startup.py:load_cogs (that only walks extensions/commands/); it is loaded
# transitively because extensions/tasks/band_sync_ical.py (already in main.py's
# explicit_extensions) imports it.


@dataclass(frozen=True)
class DmSendResult:
    """Mirrors band_sync_ical._DmResult's fields so the poller can wrap this into its
    own retry/backoff bookkeeping without this module importing that one."""
    sent: bool
    permanent: bool = False
    error_type: str = ""
    detail: str = ""


def _error_detail(exc: Exception) -> str:
    return " ".join(str(exc).split())[:300]


# ---- Reads ----
async def event_row(mongo, uid):
    """The normalized fwa_sync_events row for uid, or None if it has passed/never
    existed - the one signal every handler uses for "This sync has passed."."""
    doc = await mongo.fwa_sync_events.find_one({"_id": schema.event_id(uid)})
    return schema.normalize_event(doc) if doc else None


async def config_row(mongo):
    doc = await mongo.fwa_sync_config.find_one({"_id": schema.CONFIG_ID})
    return schema.normalize_config(doc)


def band_url(event, config):
    """event['url'] if the feed ever carries one (utils/band_ical_parser.py does not
    extract one today - see docs/band-sync-panel.md), else the configured fallback."""
    return event.get("url") or config.get("band_url") or "https://www.band.us"


async def load_responses(mongo, uid):
    projection = {"user_id": 1, "status": 1, "reminders": 1,
                  "dm_channel_id": 1, "dm_message_id": 1}
    rows = []
    async for doc in mongo.fwa_sync_responses.find({"uid": uid}, projection).limit(500):
        rows.append(schema.normalize_response(doc))
    return rows


async def response_row(mongo, uid, user_id):
    doc = await mongo.fwa_sync_responses.find_one({"_id": schema.response_id(uid, user_id)})
    return schema.normalize_response(doc) if doc else None


async def upsert_response(mongo, uid, event, user_id, status, reminders):
    """Replace the response doc in place (never appended, per schema.new_response_doc's
    own docstring). Preserves any dm_channel_id/dm_message_id already on file so a
    status change never orphans the DM-replace tracking in D001."""
    async with event_lock(uid):
        if not await _current_event_matches(mongo, event):
            return None
        response_id = schema.response_id(uid, user_id)
        async with _dm_lock(response_id):
            existing = await response_row(mongo, uid, user_id)
            doc = schema.new_response_doc(
                uid, user_id, event["start_at"], event["event_version"], status,
                reminders=reminders,
                dm_channel_id=existing.get("dm_channel_id") if existing else None,
                dm_message_id=existing.get("dm_message_id") if existing else None,
                dm_delete_at=existing.get("dm_delete_at") if existing else None,
                now=datetime.now(timezone.utc),
            )
            await mongo.fwa_sync_responses.update_one({"_id": doc["_id"]}, {"$set": doc}, upsert=True)
            return doc


async def upsert_dm_only(mongo, uid, event, user_id):
    """Create a response row for a user who has no status yet, purely so send_dm has
    somewhere to store dm_channel_id/dm_message_id. status stays None - "DM me the
    time" is a one-time send, not an RSVP, so it must never mark anyone Not going
    (refuter-03 must-fix 3)."""
    async with event_lock(uid):
        if not await _current_event_matches(mongo, event):
            return None
        doc = schema.new_response_doc(
            uid, user_id, event["start_at"], event["event_version"], None,
            reminders=[], now=datetime.now(timezone.utc),
        )
        await mongo.fwa_sync_responses.update_one(
            {"_id": doc["_id"]}, {"$setOnInsert": doc}, upsert=True
        )
        return await response_row(mongo, uid, user_id)


# ---- Rendering ----
def _start_of(event):
    """Always run start_at/start through normalize_start(): Mongo hands back a naive
    datetime, the feed hands back an aware one, and Embed(timestamp=...) plus
    discord_timestamp() must agree on the same instant (refuter-03 must-fix 2)."""
    return normalize_start(event.get("start_at", event.get("start")))


_LINES_MAX_CHARS = 4000  # Text component hard cap (was 1024, an embed field cap, pre-restyle)
_CONTAINER_MAX_CHARS = 4000  # Discord's per-message Text-content ceiling (refuter-01 must-fix 2)
_CAP_SAFETY_MARGIN = 100  # headroom below the ceiling so rounding/emoji width never tips it over


def _cap_lines(lines, max_chars=_LINES_MAX_CHARS) -> str:
    """Join lines with newlines, capping total length and summarizing the rest as a
    trailing "+N more" line rather than truncating mid-line - same idea the old
    embed-field _mentions() cap used, now sized for a Components V2 Text block."""
    kept = []
    for index, line in enumerate(lines):
        candidate = "\n".join([*kept, line])
        remaining_after = len(lines) - (index + 1)
        suffix = f"\n*+{remaining_after} more*" if remaining_after else ""
        if len(candidate) + len(suffix) > max_chars:
            remaining = len(lines) - len(kept)
            joined = "\n".join(kept)
            return f"{joined}\n*+{remaining} more*" if joined else f"*+{remaining} more*"
        kept.append(line)
    return "\n".join(kept)


def _availability_lines(responses, max_chars=_LINES_MAX_CHARS) -> str:
    """"Rep Availability" body text, in -> maybe -> no order, verbatim wording from
    band_monitor's on_war_response (band-sync-panel-restyle, DECISIONS.md D001).
    `max_chars` is the budget left for THIS Text after every other Text in the
    container (panel_container measures that, rather than this function assuming it
    owns the whole 4000-char ceiling - refuter-01 must-fix 2)."""
    groups = {"in": [], "maybe": [], "no": []}
    for response in responses:
        status = response.get("status")
        # DM-once with no opt-in stores status=None (refuter-03 must-fix 3) - it is not
        # an RSVP, so it must not appear in any of the three groups.
        if status in groups:
            groups[status].append(response["user_id"])

    lines = []
    for uid in groups["in"]:
        lines.append(f"{str(emojis.yes)} **Available** - <@{uid}>")
    for uid in groups["maybe"]:
        lines.append(f"{str(emojis.maybe)} **Maybe** - <@{uid}>")
    for uid in groups["no"]:
        lines.append(f"{str(emojis.no)} **Unavailable** - <@{uid}>")
    if not lines:
        return "*No responses yet...*"
    return _cap_lines(lines, max_chars)


POSTED_TITLE = "## <a:alarm_clock:1549521421841997836> FWA Sync Time Posted"


def _header_components(event, url, include_role_ping, include_time=True):
    """Items 1-11 of the mockup (DECISIONS.md D001): title, optional role ping, the new
    Sync Time line, the "Check FWA Sync Time" link, and the yes/maybe/no legend -
    verbatim wording from band_monitor's original Container. Shared by the channel
    panel and every DM; only the role ping differs between them.

    A reschedule never re-renders this title (DECISIONS.md D009: it is handled like a
    new sync - old panel deleted, fresh one posted) - there is no "change" variant.
    """
    start = _start_of(event)
    title = POSTED_TITLE
    components = [Text(content=title)]
    if include_role_ping:
        # Channel panel: role ping on its own normal-size line right under the title
        # (user rule 2026-09-15: the heading-size ping wrapped badly on mobile). DMs
        # never ping a role.
        components.append(Text(content=f"<@&{band_monitor.ALLOWED_ROLE_ID}>"))
    components.append(Separator(divider=True))
    if include_time:
        # The channel panel never shows the time (user rule 2026-09-15): reps open BAND
        # for it, and only the DM carries the timestamp.
        components.append(Text(
            content=f"**Sync Time:** {discord_timestamp(start, 'F')} · {discord_timestamp(start, 'R')}"
        ))
    time_row = ActionRow(components=[
        LinkButton(url=url, label=BAND_LINK_LABEL, emoji=BAND_LINK_EMOJI.partial_emoji),
    ])
    if include_role_ping:
        # Channel panel only: both time actions sit together on this row (user rule
        # 2026-09-15). The DM already IS the time, so it gets no DM-me button.
        time_row.add_component(Button(style=hikari.ButtonStyle.SECONDARY,
                                      custom_id=f"fwa_sync_dm_once:{event['uid']}",
                                      label=DM_ME_LABEL, emoji=DM_ME_EMOJI.partial_emoji))
    components.append(time_row)
    components.append(Text(content=(
        "Check the **FWA Sync Time**. Then select your availability below."
    )))
    components.append(Separator(divider=True))
    components.append(Text(content=f"{str(emojis.yes)} - I can start"))
    components.append(Text(content=f"{str(emojis.maybe)} - I may be able to start"))
    components.append(Text(content=f"{str(emojis.no)} - I cannot start"))
    components.append(Separator(divider=True))
    return components


CHANGED_NOTE = "*If your availability changes, select another button to update your response.*"


def status_rows(uid):
    """Row 1 (Yes / Maybe / No) and Row 2 (reminder select). Identical shape in the
    channel panel and every DM. The BAND link and "DM me the time" live on the time row
    in the header (user rule 2026-09-15: both are times, keep them together).

    The reminder select is always present - components are per-message, not per-user,
    so there is no way to hide it only from users who have not opted in. The handler
    (fwa_sync_reminders) rejects it ephemerally instead.
    """
    row1 = ActionRow(components=[
        Button(style=hikari.ButtonStyle.SUCCESS, custom_id=f"fwa_sync_in:{uid}", label="Yes",
               emoji=emojis.yes.partial_emoji),
        Button(style=hikari.ButtonStyle.SECONDARY, custom_id=f"fwa_sync_maybe:{uid}", label="Maybe",
               emoji=emojis.maybe.partial_emoji),
        Button(style=hikari.ButtonStyle.DANGER, custom_id=f"fwa_sync_no:{uid}", label="No",
               emoji=emojis.no.partial_emoji),
    ])
    row2 = ActionRow(components=[
        TextSelectMenu(
            custom_id=f"fwa_sync_reminders:{uid}",
            placeholder="Reminders (select Yes or Maybe first)…",
            min_values=0,
            max_values=4,
            options=[
                SelectOption(label="1 hour before", value="60"),
                SelectOption(label="10 minutes before", value="10"),
                SelectOption(label="At sync time", value="0"),
                SelectOption(label="All", value="all"),
            ],
        ),
    ])
    return [row1, row2]


def panel_container(event, url, responses):
    """The channel panel (items 1-15, DECISIONS.md D001): event is a normalized
    fwa_sync_events row; responses are this uid's normalize_response()'d rows.

    The availability list's budget is measured against the OTHER Text content already
    in the container, not hardcoded at 4000 on its own - the header alone runs ~600
    chars, so a message-wide 4000 ceiling meant a full availability list could still
    push the whole container over it and 400 on edit (refuter-01 must-fix 2)."""
    components = _header_components(event, url, include_role_ping=True, include_time=False)
    heading = Text(content="## Rep Availability")
    components.append(heading)
    other_chars = sum(len(c.content) for c in components if hasattr(c, "content"))
    budget = max(0, _CONTAINER_MAX_CHARS - other_chars - _CAP_SAFETY_MARGIN)
    components.append(Text(content=_availability_lines(responses, budget)))
    components.extend(status_rows(event["uid"]))
    # Note at the very bottom under its own separator (user rule 2026-09-15).
    components.append(Separator(divider=True))
    components.append(Text(content=CHANGED_NOTE))
    return [Container(accent_color=WU_GOLD, components=components)]


def dm_container(event, url, response, delete_at=None, delivery_type=None):
    """Interactive DM (user rule 2026-09-15): title, sync time, the reader's own
    status, then Yes / Maybe / No and the reminder select. Timed reminder DMs use a
    passive timestamp-only layout. No "change" variant exists - a reschedule is
    handled like a new sync (DECISIONS.md D009), never a DM here.

    `delete_at` (DECISIONS.md D006, only ever passed by send_dm) is an aware UTC
    datetime. Scheduled reminder DMs are passive time notices; other DM types keep
    the interactive response layout below.
    """
    start = _start_of(event)
    if delivery_type == "timed_reminder":
        timestamp = int(start.timestamp())
        components = [
            Text(content="## <a:alarm_clock:1549521421841997836> FWA SYNC TIME REMINDER"),
            Text(content=f"# <t:{timestamp}:R>"),
            Text(content=f"-# <t:{timestamp}:F>"),
        ]
        delete_at = normalize_start(delete_at)
        if delete_at is not None:
            components.extend([
                Separator(divider=True),
                Text(content=f"-# This message will be deleted <t:{int(delete_at.timestamp())}:R>"),
            ])
        return [Container(accent_color=WU_GOLD, components=components)]
    components = [
        Text(content=POSTED_TITLE),
        Text(content=f"**Sync Time:** {discord_timestamp(start, 'F')} · {discord_timestamp(start, 'R')}"),
    ]
    # No BAND link in the DM (user rule 2026-09-15): the DM already carries the time.
    components.append(Separator(divider=True))
    status = (response or {}).get("status")
    components.append(Text(content=f"**Your response:** {STATUS_LINE.get(status, STATUS_LINE[None])}"))
    components.extend(status_rows(event["uid"]))
    # Mongo returns BSON datetimes as naive UTC values. Rendering a naive value with
    # datetime.timestamp() interprets it as the host's local time, which changes the
    # displayed countdown after an interaction re-reads the stored deadline.
    delete_at = normalize_start(delete_at)
    if delete_at is not None:
        # Very bottom, under its own separator (user rule 2026-09-15).
        components.append(Separator(divider=True))
        components.append(Text(
            content=f"-# This message will be deleted <t:{int(delete_at.timestamp())}:R>"
        ))
    return [Container(accent_color=WU_GOLD, components=components)]


def dm_delete_time(start_at, sent_at):
    """Return the shared UTC deadline for scheduled and button DMs."""
    start = normalize_start(start_at)
    sent = normalize_start(sent_at)
    return max(
        start + timedelta(seconds=DM_AFTER_SYNC_SECONDS),
        sent + timedelta(seconds=DM_MIN_VISIBLE_SECONDS),
    )


def event_lock(uid):
    """Serialize event time changes with response creation and DM delivery."""
    lock = _event_locks.get(uid)
    if lock is None:
        lock = asyncio.Lock()
        _event_locks[uid] = lock
    return lock


async def _current_event_matches(mongo, event):
    current = await event_row(mongo, event["uid"])
    return current is not None and _start_of(current) == _start_of(event)


def _dm_lock(response_id):
    lock = _dm_locks.get(response_id)
    if lock is None:
        lock = asyncio.Lock()
        _dm_locks[response_id] = lock
    return lock


async def delete_due_dm(mongo, bot, response_id, now, expected_message_id=None):
    """Delete the current due message under the same lock used by replacements."""
    if not bot:
        return
    async with _dm_lock(response_id):
        current = await mongo.fwa_sync_responses.find_one({"_id": response_id})
        if not current:
            return
        message_id = current.get("dm_message_id")
        channel_id = current.get("dm_channel_id")
        delete_at = normalize_start(current.get("dm_delete_at"))
        if expected_message_id is not None and message_id != expected_message_id:
            return
        if not (channel_id and message_id and delete_at) or delete_at > normalize_start(now):
            return
        try:
            await bot.rest.delete_message(channel_id, message_id)
        except hikari.NotFoundError:
            pass
        except Exception as exc:
            print(f"[FWA Sync Panel] dm auto-delete failed id={response_id}: "
                  f"{type(exc).__name__}: {exc}")
            return
        await mongo.fwa_sync_responses.update_one(
            {"_id": response_id, "dm_message_id": message_id},
            {"$unset": {"dm_channel_id": "", "dm_message_id": "", "dm_delete_at": ""}},
        )


async def _delete_dm_after(mongo, bot, response_id, channel_id, message_id, delete_at):
    """Wait for the stored deadline. Superseded timers cannot affect replacements."""
    delay = max(0.0, (delete_at - datetime.now(timezone.utc)).total_seconds())
    await asyncio.sleep(delay)
    try:
        await delete_due_dm(mongo, bot, response_id, datetime.now(timezone.utc), message_id)
    except Exception as exc:
        print(f"[FWA Sync Panel] dm auto-delete failed id={response_id}: "
              f"{type(exc).__name__}: {exc}")


async def _delete_untracked_dms(changed):
    """One worker retains cleanup for acknowledged DMs whose stores both failed."""
    while _untracked_dms:
        changed.clear()
        next_deadline = min(item[1] for item in _untracked_dms.values())
        delay = max(0.0, (next_deadline - datetime.now(timezone.utc)).total_seconds())
        if delay:
            try:
                await asyncio.wait_for(changed.wait(), timeout=delay)
                continue
            except asyncio.TimeoutError:
                pass
        now = datetime.now(timezone.utc)
        due = [key for key, item in _untracked_dms.items() if item[1] <= now]
        for channel_id, message_id in due:
            item = _untracked_dms.pop((channel_id, message_id), None)
            if item is None:
                continue
            bot = item[0]
            try:
                await bot.rest.delete_message(channel_id, message_id)
            except hikari.NotFoundError:
                pass
            except Exception as exc:
                print(f"[FWA Sync Panel] untracked DM cleanup failed message={message_id}: "
                      f"{type(exc).__name__}: {exc}")


def _schedule_dm_delete(mongo, bot, response_id, channel_id, message_id, delete_at,
                        tracked=True, uid=None, user_id=None):
    global _untracked_dm_worker, _untracked_dm_changed
    if not tracked:
        _untracked_dms[(channel_id, message_id)] = (bot, delete_at, uid, user_id)
        if _untracked_dm_worker is None or _untracked_dm_worker.done():
            _untracked_dm_changed = asyncio.Event()
            _untracked_dm_worker = asyncio.create_task(_delete_untracked_dms(_untracked_dm_changed))
            _dm_delete_tasks.add(_untracked_dm_worker)
            _untracked_dm_worker.add_done_callback(_dm_delete_tasks.discard)
        _untracked_dm_changed.set()
        return
    previous = _dm_delete_by_response.get(response_id)
    if previous is not None:
        previous.cancel()
    task = asyncio.create_task(
        _delete_dm_after(mongo, bot, response_id, channel_id, message_id, delete_at)
    )
    _dm_delete_tasks.add(task)
    _dm_delete_by_response[response_id] = task

    def finished(completed):
        _dm_delete_tasks.discard(completed)
        if _dm_delete_by_response.get(response_id) is completed:
            _dm_delete_by_response.pop(response_id, None)

    task.add_done_callback(finished)


async def delete_untracked_event_dms(uid):
    """Retire known accepted old-time DMs while reschedule owns the event lock."""
    keys = [key for key, item in _untracked_dms.items() if item[2] == uid]
    for channel_id, message_id in keys:
        item = _untracked_dms.pop((channel_id, message_id), None)
        if item is not None:
            await _delete_replaced_dm(item[0], channel_id, message_id, uid, item[3])
    if _untracked_dm_changed is not None:
        _untracked_dm_changed.set()


async def cancel_dm_delete_tasks() -> None:
    """Cancel all sleeping DM timers during shutdown."""
    tasks = list(_dm_delete_tasks)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _dm_delete_tasks.clear()
    _dm_delete_by_response.clear()
    _untracked_dms.clear()


async def _correct_dm_footer(bot, channel_id, message_id, event, response, url,
                             delivery_type, displayed_deadline, delete_at):
    if int(displayed_deadline.timestamp()) == int(delete_at.timestamp()):
        return
    try:
        await bot.rest.edit_message(
            channel_id, message_id,
            components=dm_container(event, url, response, delete_at, delivery_type),
        )
    except Exception as exc:
        print(f"[FWA Sync Panel] DM deadline footer update failed uid={event.get('uid')} "
              f"user={response['user_id']} message={message_id}: {type(exc).__name__}: {exc}")


async def _delete_replaced_dm(bot, channel_id, message_id, uid, user_id):
    for attempt in range(2):
        try:
            await bot.rest.delete_message(channel_id, message_id)
            return
        except hikari.NotFoundError:
            return
        except Exception as exc:
            if isinstance(exc, PERMANENT_DM_ERRORS) or attempt == 1:
                print(f"[FWA Sync Panel] could not delete previous DM uid={uid} "
                      f"user={user_id}: {type(exc).__name__}: {exc}")
                return


# ---- DM delivery (D001: one DM per user per event, replaced not appended) ----
async def send_dm(mongo, bot, event, response, url, delivery_type, *, nonce=None,
                  reminder_offset=None):
    """Send, track, then replace the previous DM for this member and event."""
    async with event_lock(event["uid"]):
        if not await _current_event_matches(mongo, event):
            return DmSendResult(False, permanent=True, error_type="EventChanged")
        return await _send_dm_for_current_event(
            mongo, bot, event, response, url, delivery_type, nonce=nonce,
            reminder_offset=reminder_offset
        )


async def _send_dm_for_current_event(mongo, bot, event, response, url, delivery_type,
                                     *, nonce=None, reminder_offset=None):
    if not bot:
        return DmSendResult(False, error_type="BotUnavailable",
                            detail="bot instance unavailable")
    async with _dm_lock(response["_id"]):
        current = await mongo.fwa_sync_responses.find_one({"_id": response["_id"]})
        if current is None:
            error_type = "OptInRemoved" if reminder_offset is not None else "ResponseRemoved"
            return DmSendResult(False, permanent=True, error_type=error_type)
        if reminder_offset is not None and (
            current.get("status") not in schema.REMINDER_STATUSES
            or reminder_offset not in (current.get("reminders") or ())
        ):
            return DmSendResult(False, permanent=True, error_type="OptInRemoved")
        response = schema.normalize_response(current)
        old_channel_id = current.get("dm_channel_id")
        old_message_id = current.get("dm_message_id")
        user_id = response["user_id"]
        try:
            user = await bot.rest.fetch_user(user_id)
            channel = await bot.rest.create_dm_channel(user.id)
            delete_at = dm_delete_time(_start_of(event), datetime.now(timezone.utc))
            displayed_deadline = delete_at
            components = dm_container(
                event, url, response, delete_at=delete_at, delivery_type=delivery_type
            )
            message_options = {"nonce": nonce} if nonce is not None else {}
            message = await bot.rest.create_message(
                channel=channel, components=components, **message_options
            )
        except Exception as exc:
            return DmSendResult(
                False, permanent=isinstance(exc, PERMANENT_DM_ERRORS),
                error_type=type(exc).__name__, detail=_error_detail(exc),
            )

        sent_at = normalize_start(getattr(message, "timestamp", None)) or datetime.now(timezone.utc)
        delete_at = dm_delete_time(_start_of(event), sent_at)
        channel_id = int(getattr(channel, "id", channel))
        message_id = int(message.id)
        if old_message_id == message_id and current.get("dm_delete_at"):
            _schedule_dm_delete(
                mongo, bot, response["_id"], channel_id, message_id,
                normalize_start(current["dm_delete_at"]),
            )
            return DmSendResult(True)
        if old_message_id and message_id < int(old_message_id):
            # Discord snowflakes increase with creation time. A stable nonce can
            # recover an earlier reminder after a newer DM already replaced it.
            await _delete_replaced_dm(bot, channel_id, message_id, event.get("uid"), user_id)
            return DmSendResult(True)
        tracking_error = None
        for attempt in range(2):
            try:
                stored = await mongo.fwa_sync_responses.update_one(
                    {"_id": response["_id"], "event_version": current.get("event_version")},
                    {"$set": {"dm_channel_id": channel_id, "dm_message_id": message_id,
                               "dm_delete_at": delete_at}},
                )
                if not stored.matched_count:
                    # A reschedule removed this response or created a newer version
                    # while Discord was sending. Retire the now-stale accepted DM.
                    await _delete_replaced_dm(
                        bot, channel_id, message_id, event.get("uid"), user_id
                    )
                    return DmSendResult(True, error_type="ResponseChanged")
                tracking_error = None
                break
            except Exception as exc:
                tracking_error = exc
        if tracking_error is not None:
            print(f"[FWA Sync Panel] DM sent but tracking failed uid={event.get('uid')} "
                  f"user={user_id} message={message_id} old_message={old_message_id}: "
                  f"{type(tracking_error).__name__}: {tracking_error}")
            _schedule_dm_delete(mongo, bot, response["_id"], channel_id, message_id,
                                delete_at, tracked=False, uid=event["uid"], user_id=user_id)
            await _correct_dm_footer(
                bot, channel_id, message_id, event, response, url, delivery_type,
                displayed_deadline, delete_at,
            )
            return DmSendResult(True, error_type="TrackingStoreError",
                                detail=_error_detail(tracking_error))

        _schedule_dm_delete(mongo, bot, response["_id"], channel_id, message_id, delete_at)
        await _correct_dm_footer(
            bot, channel_id, message_id, event, response, url, delivery_type,
            displayed_deadline, delete_at,
        )
        if old_channel_id and old_message_id and old_message_id != message_id:
            await _delete_replaced_dm(
                bot, old_channel_id, old_message_id, event.get("uid"), user_id
            )
        return DmSendResult(True)


# ---- Channel panel lifecycle (D003) ----
async def post_or_replace_panel(mongo, bot, event):
    """Post `event`'s panel to the configured channel, deleting whichever panel is
    currently tracked there first. No-op if no panel channel is configured or the bot
    is unavailable. `event` is a normalized fwa_sync_events row (already
    inserted/updated).

    The previous panel's ids come from fwa_sync_config.current_panel, not from the
    event row - the event row that posted it may already be gone by the time the NEXT
    event is discovered (purge_finished_events() deletes it, D003/D013), so the config
    singleton is the only place that survives to tell us what to delete. The delete is
    unconditional on uid (not only "some OTHER event's panel"): a reschedule reposts
    the SAME uid's panel fresh (DECISIONS.md D009), and current_panel still points at
    the old message for that uid at that point, so gating on uid mismatch would skip
    deleting it (builder-06 must-fix).
    """
    config = await config_row(mongo)
    channel_id = config.get("panel_channel_id")
    if not channel_id or not bot:
        return

    previous = config.get("current_panel") or {}
    prev_channel = previous.get("channel_id")
    prev_message = previous.get("message_id")
    if prev_channel and prev_message:
        try:
            await bot.rest.delete_message(prev_channel, prev_message)
        except hikari.NotFoundError:
            pass
        except Exception as exc:
            print(f"[FWA Sync Panel] could not delete previous panel "
                  f"uid={previous.get('uid')}: {type(exc).__name__}: {exc}")

    responses = await load_responses(mongo, event["uid"])
    url = band_url(event, config)
    try:
        message = await bot.rest.create_message(
            channel_id, components=panel_container(event, url, responses),
            role_mentions=[band_monitor.ALLOWED_ROLE_ID], user_mentions=True,
        )
    except Exception as exc:
        print(f"[FWA Sync Panel] could not post panel uid={event['uid']}: "
              f"{type(exc).__name__}: {exc}")
        return
    await mongo.fwa_sync_events.update_one(
        {"_id": event["_id"]},
        {"$set": {
            "panel_channel_id": channel_id,
            "panel_message_id": int(message.id),
            "panel_version": event["event_version"],
        }},
    )
    await mongo.fwa_sync_config.update_one(
        {"_id": schema.CONFIG_ID},
        {"$set": {"current_panel": {
            "uid": event["uid"], "channel_id": channel_id, "message_id": int(message.id),
        }}},
        upsert=True,
    )


async def refresh_panel_message(mongo, bot, event, responses, url):
    """Re-render the channel panel FROM MONGO. Reposts once and re-stores the id if
    the stored message was hand-deleted (NotFound, D003)."""
    channel_id = event.get("panel_channel_id")
    message_id = event.get("panel_message_id")
    if not (channel_id and message_id and bot):
        return
    components = panel_container(event, url, responses)
    try:
        await bot.rest.edit_message(channel_id, message_id, components=components)
    except hikari.NotFoundError:
        try:
            message = await bot.rest.create_message(
                channel_id, components=components,
                role_mentions=[band_monitor.ALLOWED_ROLE_ID], user_mentions=True,
            )
        except Exception as exc:
            print(f"[FWA Sync Panel] repost after NotFound failed uid={event['uid']}: "
                  f"{type(exc).__name__}: {exc}")
            return
        await mongo.fwa_sync_events.update_one(
            {"_id": event["_id"]},
            {"$set": {
                "panel_message_id": int(message.id),
                "panel_version": event["event_version"],
            }},
        )
        # config.current_panel is the source of truth post_or_replace_panel reads to
        # find "the panel to delete next" (D013) - a repost that only updates the event
        # row leaves current_panel pointing at the hand-deleted message id, orphaning
        # THIS repost once the event row is purged (refuter-04 must-fix).
        await mongo.fwa_sync_config.update_one(
            {"_id": schema.CONFIG_ID},
            {"$set": {"current_panel": {
                "uid": event["uid"], "channel_id": channel_id, "message_id": int(message.id),
            }}},
            upsert=True,
        )
    except (hikari.BadRequestError, hikari.HTTPError) as exc:
        # e.g. the edit was rejected as too large - never let it escape and crash the
        # button handler that triggered this refresh (refuter-01 must-fix 2).
        print(f"[FWA Sync Panel] panel refresh failed uid={event['uid']}: "
              f"{type(exc).__name__}: {exc}")
        return
    except Exception as exc:
        print(f"[FWA Sync Panel] panel refresh failed uid={event['uid']}: "
              f"{type(exc).__name__}: {exc}")
        return
    else:
        await mongo.fwa_sync_events.update_one(
            {"_id": event["_id"]}, {"$set": {"panel_version": event["event_version"]}},
        )


# ---- Component handlers ----
async def _answer(ctx, text: str) -> None:
    """A short ephemeral followup. The dispatcher already deferred with edit=True (a
    DEFERRED_MESSAGE_UPDATE ack), which leaves no slot for a second, differently-scoped
    reply - a followup is a separate message and can be ephemeral. Same pattern as
    extensions/tasks/cards_sticky.py:cards_help."""
    try:
        await ctx.interaction.execute(content=text, flags=hikari.MessageFlag.EPHEMERAL)
    except Exception as exc:
        print(f"[FWA Sync Panel] ephemeral reply failed: {type(exc).__name__}: {exc}")


async def _render_after_change(ctx, mongo, bot, uid, event, url, user_id):
    """Edit the message that was actually clicked (channel panel or DM), then, if the
    click came from a DM, also refresh the channel panel - the two are different
    messages and only one of them is `ctx.interaction.message`.

    ctx.respond(edit=True) is a raw interaction response, not a refresh_panel_message
    call, so it needs its own BadRequestError/HTTPError guard - the RSVP itself has
    already been written by the time this runs, so a click must never crash even if
    Discord rejects the render (refuter-01 must-fix 2)."""
    responses = await load_responses(mongo, uid)
    if ctx.interaction.guild_id is None:
        my_response = await response_row(mongo, uid, user_id)
        delete_at = my_response.get("dm_delete_at") if my_response else None
        try:
            await ctx.respond(
                components=dm_container(event, url, my_response, delete_at=delete_at),
                edit=True,
            )
        except (hikari.BadRequestError, hikari.HTTPError) as exc:
            print(f"[FWA Sync Panel] DM render failed uid={uid}: {type(exc).__name__}: {exc}")
        await refresh_panel_message(mongo, bot, event, responses, url)
    else:
        try:
            await ctx.respond(components=panel_container(event, url, responses), edit=True)
        except (hikari.BadRequestError, hikari.HTTPError) as exc:
            print(f"[FWA Sync Panel] panel render failed uid={uid}: {type(exc).__name__}: {exc}")


async def _apply_status(ctx, mongo, bot, uid, status):
    event = await event_row(mongo, uid)
    if event is None:
        await _answer(ctx, MSG_PASSED)
        return

    user_id = int(ctx.user.id)
    reminders = []
    if status in schema.REMINDER_STATUSES:
        existing = await response_row(mongo, uid, user_id)
        if existing and existing.get("status") in schema.REMINDER_STATUSES:
            reminders = existing.get("reminders") or []
    # "no" clears reminders - only Yes/Maybe count as attending (DECISIONS.md D007).
    updated = await upsert_response(mongo, uid, event, user_id, status, reminders)
    if updated is None:
        await _answer(ctx, MSG_PASSED)
        return

    config = await config_row(mongo)
    url = band_url(event, config)
    await _render_after_change(ctx, mongo, bot, uid, event, url, user_id)


@register_action("fwa_sync_in", no_return=True)
@lightbulb.di.with_di
async def fwa_sync_in(
        ctx: lightbulb.components.MenuContext,
        action_id: str = "",
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        mongo: MongoClient = lightbulb.di.INJECTED,
        **kwargs,
) -> None:
    await _apply_status(ctx, mongo, bot, action_id, "in")


@register_action("fwa_sync_maybe", no_return=True)
@lightbulb.di.with_di
async def fwa_sync_maybe(
        ctx: lightbulb.components.MenuContext,
        action_id: str = "",
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        mongo: MongoClient = lightbulb.di.INJECTED,
        **kwargs,
) -> None:
    await _apply_status(ctx, mongo, bot, action_id, "maybe")


@register_action("fwa_sync_no", no_return=True)
@lightbulb.di.with_di
async def fwa_sync_no(
        ctx: lightbulb.components.MenuContext,
        action_id: str = "",
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        mongo: MongoClient = lightbulb.di.INJECTED,
        **kwargs,
) -> None:
    await _apply_status(ctx, mongo, bot, action_id, "no")


@register_action("fwa_sync_dm_once", no_return=True)
@lightbulb.di.with_di
async def fwa_sync_dm_once(
        ctx: lightbulb.components.MenuContext,
        action_id: str = "",
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        mongo: MongoClient = lightbulb.di.INJECTED,
        **kwargs,
) -> None:
    """One-time DM, no schedule, no opt-in required - available to anyone who clicks
    it. Still goes through send_dm so it replaces any DM already on file (D001)."""
    uid = action_id
    event = await event_row(mongo, uid)
    if event is None:
        await _answer(ctx, MSG_PASSED)
        return

    user_id = int(ctx.user.id)
    response = await response_row(mongo, uid, user_id)
    if response is None:
        response = await upsert_dm_only(mongo, uid, event, user_id)
        if response is None:
            await _answer(ctx, MSG_PASSED)
            return

    config = await config_row(mongo)
    url = band_url(event, config)
    result = await send_dm(mongo, bot, event, response, url, "once")
    outcome = "sent" if result.sent else result.error_type
    print(f"[FWA Sync Panel] button DM uid={uid} user={user_id} result={outcome}")
    if result.sent:
        await _answer(ctx, "Sent - check your DMs.")
    else:
        await _answer(ctx, "Could not DM you. Check that your DMs are open to server members.")


@register_action("fwa_sync_reminders", no_return=True)
@lightbulb.di.with_di
async def fwa_sync_reminders(
        ctx: lightbulb.components.MenuContext,
        action_id: str = "",
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        mongo: MongoClient = lightbulb.di.INJECTED,
        **kwargs,
) -> None:
    uid = action_id
    event = await event_row(mongo, uid)
    if event is None:
        await _answer(ctx, MSG_PASSED)
        return

    user_id = int(ctx.user.id)
    response = await response_row(mongo, uid, user_id)
    if response is None or response.get("status") not in schema.REMINDER_STATUSES:
        await _answer(ctx, MSG_OPT_IN_FIRST)
        return

    values = list(getattr(ctx.interaction, "values", None) or [])
    if "all" in values:
        reminders = [60, 10, 0]
    else:
        reminders = sorted({int(v) for v in values if v != "all"}, reverse=True)
    updated = await upsert_response(mongo, uid, event, user_id, response["status"], reminders)
    if updated is None:
        await _answer(ctx, MSG_PASSED)
        return

    config = await config_row(mongo)
    url = band_url(event, config)
    await _render_after_change(ctx, mongo, bot, uid, event, url, user_id)

    label = ", ".join(REMINDER_LABEL[str(m)] for m in reminders) or "none"
    await _answer(ctx, f"Reminders set: {label}.")
