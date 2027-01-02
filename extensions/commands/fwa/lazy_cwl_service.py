# extensions/commands/fwa/lazy_cwl_service.py
"""Scheduler lifecycle and orchestration for LazyCWL saved player lists.

Sits on top of utils/lazy_cwl_store.py, the only module allowed to touch
the LazyCWL saved-list collection (reports/design-01-main.md section 9). This
module owns the AsyncIOScheduler, the daily expiry job, the reminder jobs,
and the four operations a later dashboard brief calls: save_list,
remind_now, add_player_by_tag, set_reminders (plus away_players and
finish). No slash command, component action, or bot-event hook is wired up
here; a later brief calls start()/stop() from StartedEvent/StoppingEvent.
"""

from __future__ import annotations
from utils.clan_directory import active_clan_tag, is_active_clan

from utils.dashboard_urls import ASSIGNMENTS_URL, TASKS_URL, WARS_URL

from utils.return_schedule import window_end, before_start

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

import coc
import hikari
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.base import JobLookupError
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from hikari.impl import (
    ContainerComponentBuilder as Container,
    TextDisplayComponentBuilder as Text,
    SeparatorComponentBuilder as Separator,
    MessageActionRowBuilder as ActionRow,
    LinkButtonBuilder as LinkButton,
)

from utils import lazy_cwl_store as store
from utils import return_reminder_settings
from utils.mongo import MongoClient
from utils.startup_reconciler import StartupReconciler
from utils.constants import WU_GOLD
from utils.account_links import linked_owners
from utils.clash_tags import normalize

_log = logging.getLogger(__name__)

# Backwards-compatible defaults; actual sends resolve shared Mongo settings.
PING_CHANNEL = 1424256751913668770
# Main roster player pings: separate from CWL campaign announcements.
MAIN_CWL_CHANNEL = 1555939498016374985

JOB_DEFAULTS = {
    "coalesce": True,
    "max_instances": 1,
    "misfire_grace_time": 300,
}
EXPIRY_JOB_ID = "lazycwl_expiry"

# Module globals, set once by start().
scheduler: Optional[AsyncIOScheduler] = None
bot_instance: Optional[hikari.GatewayBot] = None
coc_client: Optional[coc.Client] = None
mongo_client: Optional[MongoClient] = None
startup_reconciler: Optional[StartupReconciler] = None


def reminder_channel(section: str = store.DEFAULT_SECTION) -> int | None:
    """Configured return-reminder destination for a roster section."""
    destination = store.SECTION_POLICY[store.normalize_section(section)]["reminder_destination"]
    return {"fwa_return": PING_CHANNEL, "main_cwl": MAIN_CWL_CHANNEL}.get(destination)


async def effective_reminder_channel(section: str = store.DEFAULT_SECTION, *, mongo=None) -> int:
    """Read the live shared destination; database failures must not fall back."""
    return await return_reminder_settings.destination(mongo if mongo is not None else mongo_client, section)


async def get_discord_ids(player_tags: list[str]) -> Optional[dict[str, Optional[str]]]:
    """Resolve unambiguous owners from both sources, preserving caller tag keys.

    None means the lookup failed. An empty dict is a successful lookup with
    no unambiguous linked accounts, so callers must keep them distinct.
    """
    if not player_tags:
        return {}

    normalized_tags = [normalize(tag) for tag in player_tags]
    try:
        owners = await linked_owners(normalized_tags)
    except Exception:
        _log.warning("lazycwl_service.get_discord_ids: link lookup failed")
        return None
    return {
        original: owners[normalized]
        for original, normalized in zip(player_tags, normalized_tags)
        if normalized in owners
    }


def _reminder_job_id(list_id) -> str:
    return f"lazycwl_reminder_{list_id}"


def _remove_job(job_id: str) -> None:
    if scheduler is None:
        return
    try:
        scheduler.remove_job(job_id)
    except JobLookupError:
        pass
    except Exception:
        _log.warning("lazycwl_service._remove_job: unexpected error removing job_id=%s", job_id, exc_info=True)


def _reminder_expired(reminders: dict, now: datetime) -> bool:
    """Check the saved stop selected by staff; list expiry is checked separately."""
    end = window_end(reminders)
    return bool(end and now >= end)


def calculate_next_run(doc: dict, now: Optional[datetime] = None) -> datetime:
    """Find the next future reminder run while preserving the persisted
    cadence, ported from the old auto-ping cadence math (lazy_cwl.py:64-88).

    Missed intervals are skipped rather than replayed after a reboot: the
    next run stays aligned to the last successful send (or the start time
    for a job that has never sent).
    """
    now = store._utc(now)
    reminders = doc.get("reminders", {})
    if before_start(reminders, now):
        return store._utc(reminders["schedule_start_at"])
    interval_minutes = max(1, int(reminders.get("every_minutes") or 60))
    interval = timedelta(minutes=interval_minutes)
    anchor = (
        (store._utc(reminders["last_sent_at"]) if reminders.get("last_sent_at") else None)
        or (store._utc(reminders["started_at"]) if reminders.get("started_at") else None)
        or now
    )

    next_run = anchor + interval
    if next_run <= now:
        missed_intervals = ((now - anchor) // interval) + 1
        next_run = anchor + (interval * missed_intervals)
    return next_run


async def start(bot: hikari.GatewayBot, coc_api: coc.Client, mongo: MongoClient) -> None:
    """Create the scheduler and reconciler once; safe to call repeatedly.

    A later brief calls this from a StartedEvent hook, which can fire
    more than once for the same process; only the first call builds the
    scheduler and reconciler, matching lazy_cwl.py's on_bot_started guard.
    """
    global scheduler, bot_instance, coc_client, mongo_client, startup_reconciler

    bot_instance = bot
    coc_client = coc_api
    mongo_client = mongo

    if scheduler is None:
        scheduler = AsyncIOScheduler(timezone="UTC", job_defaults=JOB_DEFAULTS)
    if startup_reconciler is None:
        startup_reconciler = StartupReconciler("lazy_cwl_service", reconcile)
    startup_reconciler.start()


async def stop() -> None:
    """Shut down the scheduler and reconciler cleanly; safe to call twice."""
    global scheduler, startup_reconciler

    if startup_reconciler is not None:
        await startup_reconciler.stop()
        startup_reconciler = None

    current_scheduler = scheduler
    scheduler = None
    if current_scheduler is None:
        return
    try:
        current_scheduler.shutdown(wait=False)
    except Exception:
        _log.exception("lazycwl_service: scheduler shutdown failed")


async def reconcile() -> None:
    """Repair indexes, stop jobs for expired lists, restore reminder jobs,
    and (re)install the daily expiry cron. Called by StartupReconciler with
    retries, so it must be idempotent.

    ensure_indexes failures re-raise so the reconciler retries instead of
    letting restore run against unrepaired data (audit item 7).
    """
    if scheduler is None:
        raise RuntimeError("service not started")
    if not scheduler.running:
        scheduler.start()

    try:
        await store.ensure_indexes(mongo_client)
    except Exception:
        _log.exception("lazycwl_service: ensure_indexes failed")
        raise

    await store.migrate_legacy_active_snapshots(mongo_client)
    await expire_due_and_stop_jobs()
    await restore_reminder_jobs()

    scheduler.add_job(
        expire_due_and_stop_jobs,
        trigger=CronTrigger(hour=0, minute=10, timezone="UTC"),
        id=EXPIRY_JOB_ID,
        replace_existing=True,
        **JOB_DEFAULTS,
    )


_SAVE_LIST_DEFAULTS = {
    "ok": False, "clan_name": None, "clan_tag": None, "player_count": 0,
    "linked_count": 0, "already_saved": False, "existing_saved_at": None,
    "section": None, "cwl_season": None, "list_id": None, "error": None,
}


async def save_list(clan_tag: str, saved_by: int, *, section: str = store.DEFAULT_SECTION, expected_list_id=None) -> dict:
    """Save clan_tag's current roster as its active saved list."""
    section = store.normalize_section(section)
    try:
        clan = await coc_client.get_clan(clan_tag)
    except coc.NotFound:
        return {**_SAVE_LIST_DEFAULTS, "error": f"Clan {clan_tag} not found."}
    except Exception as exc:
        reason = "Maintenance" if isinstance(exc, coc.Maintenance) else "Clash"
        raise ReminderPreflightError("Could not read clan members. Nothing was saved.", reason) from exc

    tags = [member.tag for member in clan.members]
    # Main links are resolved when staff manually review or send reminders,
    # so a link-service outage cannot prevent staff from capturing its roster.
    links = await get_discord_ids(tags) if section == "FWA" else {}
    if section == "FWA" and links is None:
        return {
            **_SAVE_LIST_DEFAULTS,
            "clan_name": clan.name,
            "clan_tag": clan.tag,
            "error": "Could not reach the link service. Nothing was saved. Try again in a minute.",
        }

    players = []
    linked_count = 0
    for member in clan.members:
        discord_raw = links.get(member.tag)
        discord_id = int(discord_raw) if discord_raw else None
        if discord_id is not None:
            linked_count += 1
        players.append({
            "tag": member.tag,
            "name": member.name,
            "town_hall": member.town_hall,
            "discord_id": discord_id,
        })

    try:
        kwargs = dict(clan_tag=clan.tag, clan_name=clan.name, players=players,
                      saved_by=saved_by, section=section)
        document = await (store.replace_list(mongo_client, expected_list_id=expected_list_id, **kwargs)
                          if expected_list_id is not None else store.save_list(mongo_client, **kwargs))
    except store.StaleListError:
        return {**_SAVE_LIST_DEFAULTS, **_stale_result()}
    except store.AlreadySavedError as exc:
        existing = exc.existing_doc
        return {
            **_SAVE_LIST_DEFAULTS,
            "clan_name": clan.name,
            "clan_tag": clan.tag,
            "already_saved": True,
            "existing_saved_at": existing.get("saved_at") if existing else None,
            "error": "This clan already has a saved list.",
        }

    if expected_list_id is not None:
        _remove_job(expected_list_id and _reminder_job_id(expected_list_id))
    return {
        "ok": True,
        "clan_name": document["clan_name"],
        "clan_tag": document["clan_tag"],
        "player_count": len(document["players"]),
        "linked_count": linked_count,
        "already_saved": False,
        "existing_saved_at": None,
        "section": document["section"],
        "cwl_season": document["cwl_season"],
        "list_id": document["_id"],
        "error": None,
    }


async def replace_list(clan_tag: str, saved_by: int, *, expected_list_id, section: str = store.DEFAULT_SECTION) -> dict:
    """Capture a replacement roster from the currently displayed list.

    This explicit form is useful to dashboard callers; it delegates to
    :func:`save_list` so link lookup, normal member capture, and result shape
    stay identical while the store performs the transactional swap.
    """
    return await save_list(clan_tag, saved_by, section=section, expected_list_id=expected_list_id)


async def away_players(doc: dict) -> list[dict]:
    """Players on doc's saved list who are not in the clan right now."""
    clan = await coc_client.get_clan(doc["clan_tag"])
    current = {member.tag.upper() for member in clan.members}
    return [
        player for player in doc.get("players", [])
        if player.get("tag", "").upper() not in current
    ]


class ReminderPreflightError(ValueError, RuntimeError):
    """A failed check before Discord, compatible with existing native errors."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


class ReminderDeliveryError(RuntimeError):
    """Delivery stopped after at least one Discord request may have succeeded."""

    reason = "Channel"


async def reminder_recipients(doc: dict) -> list[dict]:
    """Refresh away status and current Discord links before review or send."""
    try:
        away = await away_players(doc)
    except Exception as exc:
        reason = "Maintenance" if isinstance(exc, coc.Maintenance) else "Clash"
        raise ReminderPreflightError("Could not check away players. Nothing was sent.", reason) from exc
    if not away:
        return away
    links = await get_discord_ids([player["tag"] for player in away])
    if links is None:
        raise ReminderPreflightError("Could not reach the link service. Nothing was sent.", "Account links")
    try:
        return [
            {**player, "discord_id": int(links[player["tag"]]) if links.get(player["tag"]) else None}
            for player in away
        ]
    except (TypeError, ValueError) as exc:
        raise ReminderPreflightError("Account links are unavailable. Nothing was sent.", "Account links") from exc


async def _send_reminder_message(doc: dict, away: list[dict], *, expected_channel=None, scheduled=False) -> None:
    try:
        channel = await effective_reminder_channel(doc.get("section", store.DEFAULT_SECTION))
    except Exception as exc:
        raise ReminderPreflightError("Could not check the return channel. Nothing was sent.", "Channel") from exc
    if channel is None:
        raise ReminderPreflightError("No reminder destination is configured for this section", "Channel")
    if expected_channel is not None and channel != expected_channel:
        raise ReminderPreflightError("Return channel changed. Review again before sending.", "Channel")
    try:
        clan_data = await mongo_client.clans.find_one({"tag": doc["clan_tag"]})
    except Exception as exc:
        raise ReminderPreflightError("Could not check the destination clan. Nothing was sent.", "Channel") from exc
    if not is_active_clan(clan_data):
        raise ReminderPreflightError("This clan is paused. Change its type before sending a reminder.", "Channel")
    role_id = clan_data.get("role_id") if clan_data else None

    # Components V2 has a 40-component and an aggregate text budget.  One
    # Text per player breaches both for a normal 50-player clan.  Split the
    # recipient display into bounded messages; unlinked players remain
    # visible, but only explicit Discord ids are allowed to create mentions.
    chunks: list[tuple[list[str], list[int]]] = []
    lines: list[str] = []
    recipient_ids: list[int] = []
    size = 0
    section = store.normalize_section(doc.get("section"))
    for player in away:
        raw_name = str(player.get("name") or "Unknown")
        safe_name = raw_name.replace("@", "@\u200b")
        try:
            discord_id = int(player["discord_id"]) if player.get("discord_id") else None
        except (TypeError, ValueError):
            discord_id = None
        recipient = f"<@{discord_id}>" if discord_id else "no Discord link"
        suffix = f" · `{player['tag']}` · {recipient}"
        # Reserve room for header and footer. Shorten only the display name so
        # a long name cannot hide the player tag or Discord recipient.
        safe_name = safe_name[:max(0, 500 - len(suffix) - 4)]
        line = f"**{safe_name}**{suffix}"
        if lines and size + len(line) + 1 > 3000:
            chunks.append((lines, recipient_ids))
            lines, recipient_ids, size = [], [], 0
        lines.append(line)
        size += len(line) + 1
        if discord_id is not None and discord_id not in recipient_ids:
            recipient_ids.append(discord_id)
    if lines:
        chunks.append((lines, recipient_ids))

    try:
        parsed_role_id = int(role_id) if role_id else None
    except (TypeError, ValueError):
        parsed_role_id = None

    for index, (chunk_lines, chunk_recipient_ids) in enumerate(chunks):
        if section == "FWA":
            clan_name = doc["clan_name"]
            clan_tag = doc["clan_tag"]
            lines = [
                Text(content=f"## 📢 FWA Sync War - Return to {clan_name}"),
                Separator(),
                Text(content="⚔️ **FWA SYNC WAR TIME** ⚔️"),
                Text(content=f"Return to **{clan_name}** `{clan_tag}` before the next FWA sync!"),
                Separator(),
                Text(content="**Workflow: Join CWL Clan ⇨ Attack ⇨ Return to FWA Clan (15-30min tops)**"),
                Separator(),
                Text(content="**Players to return:**"),
                Text(content="\n".join(chunk_lines)),
                Separator(),
                Text(content=f"**Players not yet in their clan:** {len(away)} of {len(doc.get('players', []))}"),
                Separator(),
                ActionRow(components=[LinkButton(
                    url=f"https://link.clashofclans.com/en?action=OpenClanProfile&tag={quote(clan_tag, safe='')}",
                    label=f"Open {clan_name} in the game",
                )]),
            ]
        else:
            lines = [
                Text(content="## ⚔️ Want to join the next war?"),
                Separator(),
                Text(content=f"Our next war starts soon. To join it and earn extra ore and loot, return to **{doc['clan_name']}**."),
                Separator(),
                Text(content="**Players currently away:**"),
                Text(content="\n".join(chunk_lines)),
                ActionRow(components=[LinkButton(
                    url=f"https://link.clashofclans.com/en?action=OpenClanProfile&tag={quote(doc['clan_tag'], safe='')}",
                    label=f"Open {doc['clan_name']} in the game",
                )]),
            ]
        lines.append(ActionRow().add_link_button(ASSIGNMENTS_URL, label="My clan assignments").add_link_button(TASKS_URL, label="My tasks").add_link_button(WARS_URL, label="Wars"))
        current_time = datetime.now(timezone.utc)
        if (store._utc(doc["expires_at"]) <= current_time or
                scheduled and _reminder_expired(doc.get("reminders", {}), current_time)):
            if index == 0:
                raise ReminderPreflightError("This reminder window has ended. Nothing was sent.", "Channel")
            raise ReminderDeliveryError("This reminder window ended after part of the reminder was sent.")
        await bot_instance.rest.create_message(
            channel=channel,
            components=[Container(accent_color=WU_GOLD, components=lines)],
            user_mentions=chunk_recipient_ids,
            role_mentions=[parsed_role_id] if section == "FWA" and parsed_role_id and index == 0 else [],
        )


_REMIND_NOW_DEFAULTS = {
    "ok": False, "clan_name": None, "away_count": 0, "total_count": 0,
    "sent": False, "error": None,
}


def _stale_result() -> dict:
    return {"ok": False, "stale": True, "error": "This saved list changed. Refresh and try again."}


def _reminder_failure_reason(exc):
    if isinstance(exc, (ReminderPreflightError, ReminderDeliveryError)):
        return exc.reason
    if isinstance(exc, coc.Maintenance):
        return "Maintenance"
    if isinstance(exc, (hikari.HTTPError, ValueError)):
        return "Channel"
    return "Clash"


async def remind_now(clan_tag: str, *, expected_list_id=None, section: str = store.DEFAULT_SECTION,
                     scheduled: bool = False, expected_channel=None, expected_recipient_revision=None) -> dict:
    """Run a send attempt and save its result for the displayed list."""
    section = store.normalize_section(section)
    doc = await store.get_active(mongo_client, clan_tag, section=section)
    if doc is None or (expected_list_id is not None and doc.get("_id") != expected_list_id):
        return await _remind_now(clan_tag, expected_list_id=expected_list_id, section=section,
                                 scheduled=scheduled, expected_channel=expected_channel, expected_recipient_revision=expected_recipient_revision)
    attempted_at = datetime.now(timezone.utc)
    try:
        result = await _remind_now(clan_tag, expected_list_id=expected_list_id, section=section,
                                   scheduled=scheduled, expected_channel=expected_channel, expected_recipient_revision=expected_recipient_revision)
    except Exception as exc:
        reason = _reminder_failure_reason(exc)
        await store.record_reminder_result(mongo_client, doc["_id"], result="failed", reason=reason,
                                           now=attempted_at)
        raise
    if not result.get("stale"):
        await store.record_reminder_result(
            mongo_client, doc["_id"],
            result="sent" if result.get("sent") else "nobody_away" if result.get("ok") else "failed",
            reason="Channel" if not result.get("ok") else None, now=attempted_at,
        )
    return result


async def _remind_now(clan_tag: str, *, expected_list_id=None, section: str = store.DEFAULT_SECTION, scheduled: bool = False, expected_channel=None, expected_recipient_revision=None) -> dict:
    """Send an away-players reminder for clan_tag's active saved list."""
    section = store.normalize_section(section)
    if not await active_clan_tag(mongo_client, clan_tag):
        return {**_REMIND_NOW_DEFAULTS, "error": "This clan is not active. No reminder was sent."}
    try:
        destination = await effective_reminder_channel(section)
    except Exception as exc:
        raise ReminderPreflightError("Could not check the return channel. Nothing was sent.", "Channel") from exc
    if destination is None:
        return {**_REMIND_NOW_DEFAULTS, "error": "No reminder destination is configured."}
    doc = await store.get_active(mongo_client, clan_tag, section=section)
    if doc is not None and store._utc(doc["expires_at"]) <= datetime.now(timezone.utc):
        return {**_REMIND_NOW_DEFAULTS, "error": "This saved member list has expired. No ping was sent."}
    if doc is None or (expected_list_id is not None and doc.get("_id") != expected_list_id):
        if expected_list_id is not None:
            return {**_REMIND_NOW_DEFAULTS, **_stale_result()}
        return {**_REMIND_NOW_DEFAULTS, "error": "No saved list for this clan."}

    away = await reminder_recipients(doc)
    total_count = len(doc.get("players", []))
    if expected_recipient_revision is not None:
        from utils.return_bulk import recipient_revision
        if recipient_revision(away) != expected_recipient_revision:
            return {**_REMIND_NOW_DEFAULTS, **_stale_result()}
    if store._utc(doc["expires_at"]) <= datetime.now(timezone.utc):
        return {**_REMIND_NOW_DEFAULTS, **_stale_result()}
    if not away:
        return {
            "ok": True,
            "clan_name": doc["clan_name"],
            "away_count": 0,
            "total_count": total_count,
            "sent": False,
            "error": None,
        }

    # Re-check immediately before the irreversible external send.  A finish
    # followed by a replacement list must not receive an old confirmation's
    # reminder.
    current = await store.get_by_id(mongo_client, doc["_id"])
    if current is None or current.get("status") != "active" or store._utc(current["expires_at"]) <= datetime.now(timezone.utc) or (
        expected_list_id is not None and current.get("_id") != expected_list_id
    ) or current.get("players") != doc.get("players"):
        return {**_REMIND_NOW_DEFAULTS, **_stale_result()}

    if scheduled and (before_start(current.get("reminders", {}), datetime.now(timezone.utc)) or not current.get("reminders", {}).get("enabled") or _reminder_expired(current.get("reminders", {}), datetime.now(timezone.utc))):
        return {**_REMIND_NOW_DEFAULTS, "error": "Return pings are paused or outside their scheduled window."}

    # Recipient lookup above can take time; the active-list check immediately
    # before this send prevents a finish or replacement during that lookup.
    send_options = {"scheduled": True} if scheduled else {}
    if expected_channel is not None:
        send_options["expected_channel"] = expected_channel
    await _send_reminder_message(current, away, **send_options)
    await store.record_reminder_sent(mongo_client, current["_id"])

    return {
        "ok": True,
        "clan_name": doc["clan_name"],
        "away_count": len(away),
        "total_count": total_count,
        "sent": True,
        "error": None,
    }


async def add_player_by_tag(clan_tag: str, tag: str, *, expected_list_id=None, section: str = store.DEFAULT_SECTION) -> dict:
    """Add one player, found by tag, to clan_tag's active saved list."""
    section = store.normalize_section(section)
    tag = store._normalize_tag(tag)
    if not coc.utils.is_valid_tag(tag):
        return {
            "ok": False, "name": None, "town_hall": None, "discord_id": None,
            "away_now": None, "error": "This is not a player tag.",
            "reason": "invalid_tag",
        }

    try:
        player = await coc_client.get_player(tag)
    except coc.NotFound:
        return {
            "ok": False, "name": None, "town_hall": None, "discord_id": None,
            "away_now": None, "error": "Player not found.", "reason": "not_found",
        }
    except Exception as exc:
        reason = "Maintenance" if isinstance(exc, coc.Maintenance) else "Clash"
        raise ReminderPreflightError("Could not read this player. Nothing was saved.", reason) from exc

    links = await get_discord_ids([player.tag]) if section == "FWA" else {}
    reason = None
    discord_id = None
    if links is None:
        reason = "link_service_down"
    else:
        raw = links.get(player.tag)
        discord_id = int(raw) if raw else None

    try:
        doc = await store.add_player(
            mongo_client,
            clan_tag,
            {"tag": player.tag, "name": player.name, "town_hall": player.town_hall, "discord_id": discord_id},
            added_manually=True,
            expected_list_id=expected_list_id, section=section,
        )
    except store.StaleListError:
        return {
            "ok": False, "name": None, "town_hall": None, "discord_id": None,
            "away_now": None, "error": "This saved list changed. Refresh and try again.", "reason": "stale",
            "stale": True,
        }
    except store.NoActiveListError:
        return {
            "ok": False, "name": None, "town_hall": None, "discord_id": None,
            "away_now": None, "error": "No saved list for this clan.", "reason": "no_list",
        }
    except store.PlayerAlreadyListedError:
        return {
            "ok": False, "name": player.name, "town_hall": player.town_hall, "discord_id": None,
            "away_now": None, "error": f"{player.name} is already on the list.",
            "reason": "already_listed",
        }

    if section == "FWA":
        clan = await coc_client.get_clan(doc["clan_tag"])
        current = {member.tag.upper() for member in clan.members}
        away_now = player.tag.upper() not in current
    else:
        away_now = None

    return {
        "ok": True,
        "name": player.name,
        "town_hall": player.town_hall,
        "discord_id": discord_id,
        "away_now": away_now,
        "error": None,
        "reason": reason,
    }


async def capture_and_start_returns(clan_tag: str, saved_by: int, every_minutes: int, *, section: str = store.DEFAULT_SECTION) -> dict:
    """Capture a missing home list and start it; never replace an existing list."""
    section = store.normalize_section(section)
    if section != "FWA":
        return {"ok": False, "error": "Main CWL reminders are manual only."}
    captured = await save_list(clan_tag, saved_by, section=section)
    if not captured.get("ok"):
        return captured
    current = await store.get_by_id(mongo_client, captured["list_id"])
    if current is None:
        return _stale_result()
    result = await set_reminders(
        clan_tag, True, every_minutes, section=section,
        expected_list_id=captured["list_id"],
        expected_reminders=current.get("reminders") or {}, start_now=True,
    )
    if not result.get("ok"):
        return {**result, "error": "Members were saved, but reminders did not start. " +
                (result.get("error") or "Refresh and review this clan.")}
    return {**result, "saved_count": captured["player_count"]}


async def set_reminders(clan_tag: str, enabled: bool, every_minutes: Optional[int] = None, *, expected_list_id=None, section: str = store.DEFAULT_SECTION, schedule: dict | None = None, start_now: bool = False, expected_reminders: dict | None = None) -> dict:
    """Turn a clan's reminders on or off and (un)schedule its job."""
    section = store.normalize_section(section)
    if section == "MAIN":
        return {"ok": False, "error": "Main CWL reminders are manual only."}
    try:
        doc = await store.set_reminders(
            mongo_client, clan_tag, enabled=enabled, every_minutes=every_minutes,
            expected_list_id=expected_list_id, section=section, **({"schedule": schedule} if schedule is not None else {}),
            **({"expected_reminders": expected_reminders} if expected_reminders is not None else {}),
            **({"start_now": True} if start_now else {}),
        )
    except ValueError as exc:
        raise ReminderPreflightError(str(exc), "Channel") from exc
    if doc is None:
        if expected_list_id is not None:
            return _stale_result()
        return {"ok": False, "error": "No saved list for this clan."}

    job_id = _reminder_job_id(doc["_id"])
    if not enabled:
        _remove_job(job_id)
        return {"ok": True, "error": None}

    try:
        scheduler.add_job(
            reminder_job,
            trigger=IntervalTrigger(minutes=doc["reminders"]["every_minutes"]),
            args=[doc["_id"]],
            id=job_id,
            replace_existing=True,
            next_run_time=datetime.now(timezone.utc) if start_now else calculate_next_run(doc),
            **JOB_DEFAULTS,
        )
    except Exception as exc:
        # Mirror lazy_cwl.py:91-99: never advertise reminders as on when the
        # scheduler could not actually create the job.
        await store.set_reminders(
            mongo_client, clan_tag, enabled=False, every_minutes=every_minutes,
            expected_list_id=doc["_id"], section=section, expected_reminders=doc.get("reminders"),
        )
        _log.error("lazycwl_service.set_reminders: add_job failed clan_tag=%s error=%s", clan_tag, exc)
        return {"ok": False, "error": "Could not schedule reminders. Try again."}

    return {"ok": True, "error": None}


async def reminder_job(list_id) -> None:
    """Scheduled callback for one saved list's reminders.

    Re-reads current state on every run so a stale in-memory doc never
    drives a send; stops itself once the list is no longer eligible.
    Never propagates: an uncaught exception here would surface inside
    APScheduler rather than the bot's normal error handling.
    """
    doc = None
    attempted = False
    try:
        doc = await store.get_by_id(mongo_client, list_id)
        job_id = _reminder_job_id(list_id)

        if doc is None or store.normalize_section(doc.get("section")) == "MAIN" or doc.get("status") != "active" or not doc.get("reminders", {}).get("enabled"):
            _remove_job(job_id)
            return

        if not await active_clan_tag(mongo_client, doc["clan_tag"]):
            return
        now = datetime.now(timezone.utc)
        if store._utc(doc["expires_at"]) <= now or _reminder_expired(doc["reminders"], now):
            disabled = await store.set_reminders(
                mongo_client, doc["clan_tag"], enabled=False,
                every_minutes=doc["reminders"].get("every_minutes"), expected_list_id=list_id,
                expected_reminders=doc["reminders"],
            )
            if disabled is not None:
                latest = await store.get_by_id(mongo_client, list_id)
                if latest is not None and latest.get("reminders") == disabled.get("reminders"):
                    _remove_job(job_id)
            return

        if before_start(doc["reminders"], now):
            return
        attempted = True
        await remind_now(doc["clan_tag"], expected_list_id=list_id, scheduled=True)
    except Exception as exc:
        if doc is not None and not attempted:
            try:
                await store.record_reminder_result(mongo_client, list_id, result="failed",
                                                   reason=_reminder_failure_reason(exc))
            except Exception:
                _log.exception("lazycwl_service.reminder_job: result save failed list_id=%s", list_id)
        _log.exception("lazycwl_service.reminder_job: unhandled error list_id=%s", list_id)


async def restore_reminder_jobs() -> None:
    """Recreate scheduler jobs for every saved list with reminders enabled,
    skipping existing jobs and disabling windows at their saved stop."""
    docs = await store.list_reminder_enabled(mongo_client)
    now = datetime.now(timezone.utc)

    for doc in docs:
        if store._utc(doc["expires_at"]) <= now or _reminder_expired(doc["reminders"], now):
            disabled = await store.set_reminders(
                mongo_client, doc["clan_tag"], enabled=False,
                every_minutes=doc["reminders"].get("every_minutes"), expected_list_id=doc["_id"],
                expected_reminders=doc["reminders"],
            )
            if disabled is not None:
                continue
            # Staff may have extended the saved end after the scan. Restore
            # that current version rather than dropping its future job.
            doc = await store.get_by_id(mongo_client, doc["_id"])
            if (doc is None or doc.get("status") != "active" or
                    not doc.get("reminders", {}).get("enabled") or
                    store._utc(doc["expires_at"]) <= now or
                    _reminder_expired(doc["reminders"], now)):
                continue

        job_id = _reminder_job_id(doc["_id"])
        if scheduler.get_job(job_id) is not None:
            continue

        try:
            scheduler.add_job(
                reminder_job,
                trigger=IntervalTrigger(minutes=doc["reminders"]["every_minutes"]),
                args=[doc["_id"]],
                id=job_id,
                replace_existing=True,
                next_run_time=calculate_next_run(doc, now),
                **JOB_DEFAULTS,
            )
        except Exception:
            _log.exception("lazycwl_service.restore_reminder_jobs: add_job failed list_id=%s", doc["_id"])
            raise


async def expire_due_and_stop_jobs(now: Optional[datetime] = None) -> int:
    """Flip due active lists to expired and remove their reminder jobs.

    Wrapped so a store failure never raises into the scheduler: this also
    runs directly as the daily expiry cron's callback.
    """
    try:
        docs = await store.expire_due(mongo_client, now)
    except Exception:
        _log.exception("lazycwl_service.expire_due_and_stop_jobs: expire_due failed")
        return 0

    for doc in docs:
        _remove_job(_reminder_job_id(doc["_id"]))
    return len(docs)


async def finish(clan_tag: str, *, expected_list_id=None, section: str = store.DEFAULT_SECTION) -> dict:
    """Mark a clan's saved list finished and stop its reminder job."""
    doc = await store.finish(mongo_client, clan_tag, expected_list_id=expected_list_id, section=section)
    if doc is None:
        if expected_list_id is not None:
            return _stale_result()
        return {"ok": False, "clan_name": None, "error": "No saved list for this clan."}
    _remove_job(_reminder_job_id(doc["_id"]))
    return {"ok": True, "clan_name": doc["clan_name"], "error": None}
