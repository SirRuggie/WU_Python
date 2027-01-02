"""Bot-owned web management operations; durable claim before any side effect."""

import asyncio
import time
import logging
import os
import re
import weakref
from types import SimpleNamespace as NS
from datetime import datetime, timezone, timedelta
import hikari
from pymongo import ReturnDocument, timeout
from utils.manage_poll_cache import state_for
from utils.member_profiles import ProfileOutcomeUncertain
from utils.ticket_errors import ThreadConfigurationError
from utils.user_copy import NOT_CONFIRMED, STOPPED_UNCONFIRMED
from utils.ints import strict_int

WORKER_ID = "manage-web-worker:644963518025826315"
GUILD_ID = 644963518025826315
ACTIONS = {
    ("town_halls", "refresh"),
    ("roles", "bulk_one"),
    *{("member_profiles", x) for x in ("save", "import", "standardize_one")},
    ("clans", "emoji"),
    ("clans", "thread"),
    ("fwa_points", "enable"),
    ("fwa_points", "disable"),
    ("fwa_sync", "check_feed"),
    ("fwa_sync", "test_dm"),
    ("band_monitor", "status"),
    ("band_monitor", "debug_on"),
    ("band_monitor", "debug_off"),
    ("ticket_settings", "save"),
    ("ticket_settings", "check"),
    ("ticket_settings", "restore_entry"),
    ("ticket_settings", "restore_desk_entry"),
    ("ticket_settings", "restore_console"),
    ("ticket_testing", "start"),
    ("ticket_testing", "end"),
    ("ticket_testing", "access"),
    ("ticket_testing", "main"),
    ("ticket_testing", "fwa"),
    ("ticket_testing", "clear"),
    *{
        ("cwl_rosters", x)
        for x in (
            "save",
            "replace",
            "clear",
            "add",
            "remove",
            "send",
            "send_reviewed",
            "start_expiry",
            "schedule_expiry",
            "schedule",
            "start",
            "pause",
            "resume",
            "away",
        )
    },
    ("recruit", "send"),
    ("recruit", "update"),
}


async def context(bot, mongo, row):
    from utils.role_permissions import guild_permissions
    from utils.dashboard_access import dashboard_allowed as allowed

    if row.get("section") == "roles":
        from extensions.member_role_dashboard import request_context

        return await request_context(bot, mongo, row)
    if row.get("section") == "member_profiles":
        from extensions.warrior.profile_dashboard import request_context

        return await request_context(bot, mongo, row)
    user = await bot.rest.fetch_member(GUILD_ID, int(row["user_id"]))
    role_list = await bot.rest.fetch_roles(GUILD_ID)
    guild = await bot.rest.fetch_guild(GUILD_ID)
    role_map = {r.id: r for r in role_list}
    view = NS(id=GUILD_ID, owner_id=guild.owner_id, get_role=role_map.get)
    permissions = guild_permissions(user, view)
    member = NS(
        id=user.id,
        guild_id=GUILD_ID,
        role_ids=user.role_ids,
        permissions=permissions,
        display_name=user.display_name,
        get_roles=lambda: [r for r in role_list if r.id in user.role_ids],
    )
    actor = {
        "user_id": str(user.id),
        "role_ids": set(map(int, user.role_ids)),
        "permissions": int(permissions),
        "guild_owner": user.id == guild.owner_id,
        "dashboard": True,
    }
    if not await allowed(actor, row["section"], mongo):
        raise ValueError("Your Discord access changed. This action was not run.")

    async def noop(*args, **kwargs):
        return None

    captured = []

    async def respond(*args, **kwargs):
        if kwargs.get("content"):
            captured.append(str(kwargs["content"]))

    interaction = NS(
        app=bot,
        guild_id=GUILD_ID,
        member=member,
        application_id=bot.get_me().id,
        edit_initial_response=respond,
        create_initial_response=noop,
    )
    return NS(
        user=user,
        member=member,
        guild_id=GUILD_ID,
        interaction=interaction,
        defer=noop,
        respond=respond,
        captured=captured,
        dashboard_actor=actor,
    )


def _safe_uncertain_message(error):
    """Bounded diagnostic detail without credential values or credential URLs."""
    try:
        text = str(error)
    except Exception:
        return "Exception message unavailable"
    for key, value in sorted(os.environ.items(), key=lambda item: len(item[1]), reverse=True):
        if len(value) >= 8 and any(word in key.upper() for word in (
                "TOKEN", "SECRET", "PASSWORD", "MONGODB_URI", "DATABASE_URL", "API_KEY", "BAND_KEY")):
            text = text.replace(value, "[redacted]")
    text = re.sub(r"(?i)\b(?:https?|mongodb(?:\+srv)?)://\S+", "[redacted URL]", text)
    text = re.sub(r"(?i)\b(?:token|secret|password|authorization|api[_-]?key)\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|(?:Bearer\s+)?[^\s,;]+)", "[redacted credential]", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [redacted]", text)
    return text.replace("\r", " ").replace("\n", " ")[:1200]


def _warn_uncertain(row, error):
    logging.getLogger(__name__).warning(
        "Management uncertain request=%s section=%s action=%s exception=%s message=%s",
        row["_id"], row.get("section"), row.get("action"),
        type(error).__name__, _safe_uncertain_message(error),
    )


async def _ticket_settings_precheck(mongo, rest, cfg):
    """Only this read-only boundary can reclassify a known setup failure."""
    from extensions.commands.tickets import settings

    try:
        return await settings.validate(mongo, rest, cfg, GUILD_ID)
    except ThreadConfigurationError as error:
        reason = str(error).rstrip(".")
        raise ValueError(
            f"Ticket settings check failed: {reason}. Nothing was saved or posted."
        ) from error


async def dispatch(bot, mongo, row, ctx):
    section, action, values = row["section"], row["action"], row["values"]
    if (section, action) not in ACTIONS or not isinstance(values, dict):
        raise ValueError("Unknown management action.")
    if section == "cwl_rosters" and action in {"start_expiry", "schedule_expiry"}:
        action = {"start_expiry": "start", "schedule_expiry": "schedule"}[action]
    if section == "cwl_rosters" and action == "send_reviewed":
        recipient_hash = values.get("expected_recipient_revision")
        if not isinstance(recipient_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", recipient_hash):
            raise ValueError("Review the away players before sending.")
        action = "send"
    if section == "town_halls":
        from utils.manage_operations_runtime import apply_town_halls_refresh

        return await apply_town_halls_refresh(mongo, row, getattr(ctx, "dashboard_actor", None))
    if section == "roles":
        from extensions.member_role_dashboard import apply

        return await apply(bot, mongo, row, ctx)
    if section == "member_profiles":
        from extensions.warrior.profile_dashboard import apply

        return await apply(bot, mongo, row, request_context=ctx)
    if section == "clans":
        from utils.manage_operations_runtime import revision
        from cwl_web.manage_clans import audit
        from utils.clan_dashboard_actions import replace_emoji, ensure_thread

        clan = await mongo.clans.find_one({"tag": values.get("tag")})
        if not clan or revision(clan) != row["revision"]:
            raise ValueError("Clan changed. Reload and review before trying again.")
        await audit(mongo, {"user_id": row["user_id"]}, "before_" + action, clan)
        if action == "emoji":
            if not clan.get("logo"):
                raise ValueError("Save a clan logo first.")
            await replace_emoji(bot, mongo, clan, clan["logo"])
        else:
            await ensure_thread(bot, mongo, clan, GUILD_ID)
        return {
            "message": (
                "Clan emoji updated." if action == "emoji" else "Clan thread ready."
            )
        }
    if section == "ticket_testing":
        for key in ("allowed_user_ids", "allowed_role_ids"):
            if key in values and (
                not isinstance(values[key], list)
                or len(values[key]) > 25
                or any(
                    not isinstance(v, (str, int)) or not str(v).isdigit()
                    for v in values[key]
                )
            ):
                raise ValueError("Choose up to 25 valid members or roles.")
        if "allow_admins" in values and type(values["allow_admins"]) is not bool:
            raise ValueError("Choose whether administrators are allowed.")
    if section == "cwl_rosters" and action in {"start", "resume", "schedule"}:
        if not strict_int(values.get("every_minutes", 60)) or values.get(
            "every_minutes", 60
        ) not in (30, 60, 120):
            raise ValueError("Choose every 30 minutes, 1 hour, or 2 hours.")
    if section in {"fwa_points", "fwa_sync"}:
        from utils.manage_operations_runtime import revision

        collection = (
            mongo.fwa_points if section == "fwa_points" else mongo.fwa_sync_config
        )
        current = await collection.find_one({"_id": "config"}) or {}
        if revision(current) != row["revision"]:
            raise ValueError("Settings changed. Reload and review before trying again.")
        if section == "fwa_points":
            from extensions.tasks import fwa_points_monitor

            stopped = await fwa_points_monitor.set_monitor_enabled(
                mongo, action == "enable", expected_config=current
            )
            return {
                "message": f"Points monitoring {'enabled' if action=='enable' else 'disabled'}. {stopped} pending checks stopped."
            }
        from extensions.tasks import band_sync_ical as sync

        config = await sync.load_config(mongo)
        events, errors = await sync.collect_events(config["summary_filter"])
        if action == "check_feed":
            return {
                "message": f"Found {len(events)} upcoming events. {len(errors)} feed errors. No messages sent."
            }
        event = (
            events[0]
            if events
            else {
                "uid": "preview",
                "start": datetime.now(timezone.utc) + timedelta(minutes=61),
                "end": datetime.now(timezone.utc) + timedelta(minutes=101),
                "summary": "PREVIEW — Sync reminder",
                "calendar": "Sync3",
            }
        )
        await sync.send_test_dm(
            int(row["user_id"]),
            sync.build_embed(
                event,
                (str(config["offsets"][0]) if config["offsets"] else "discovery"),
            ),
        )
        return {"message": "Test reminder sent to your Discord DMs."}
    if section == "band_monitor":
        from extensions.tasks import band_monitor as monitor

        if action != "status":
            monitor.DEBUG_MODE = action == "debug_on"
        from utils.manage_operations_runtime import runtime_snapshot

        await mongo.bot_config.update_one(
            {"_id": "manage-web-band-status"},
            {"$set": runtime_snapshot(monitor)},
            upsert=True,
        )
        if action == "status":
            return {"message": "BAND status refreshed."}
        return {
            "message": f"BAND debug is {'on' if monitor.DEBUG_MODE else 'off'}. It turns off on restart."
        }
    if section == "ticket_settings":
        from extensions.commands.tickets import settings

        cfg = await mongo.ticket_setup.find_one({"_id": "config"}) or {}
        from utils.ticket_settings import settings_revision

        if settings_revision(cfg) != row["revision"]:
            raise ValueError("Ticket settings changed. Reload before trying again.")
        if action == "save":
            from utils.ticket_settings import validated_settings

            changes = validated_settings(values)
            # Native Save validates again. Only this first check is guaranteed
            # to precede even the dashboard's pending history audit.
            await _ticket_settings_precheck(mongo, bot.rest, dict(cfg, **changes))
            from cwl_web.change_history import begin, finish
            from utils.ticket_settings import history_values

            histories = []
            actor = {
                "user_id": str(row["user_id"]),
                "member": {
                    "nick": getattr(ctx.member, "display_name", str(row["user_id"]))
                },
            }
            for part in ("timers", "main", "fwa", "viewers", "desk"):
                before = history_values(cfg, part)
                if set(before).intersection(changes):
                    token = await begin(
                        mongo,
                        "/api/cwl/manage/ticket-settings/" + part,
                        actor,
                        before,
                        row.get("history_action", "edit"),
                    )
                    histories.append((token, part))
            result = await settings.save(
                ctx,
                mongo,
                bot.rest,
                {"draft": dict(cfg, **changes), "baseline": cfg},
            )
            fresh = await mongo.ticket_setup.find_one({"_id": "config"}) or {}
            for token, part in histories:
                await finish(mongo, token, history_values(fresh, part))
            return {"message": result}
        if action == "check":
            desk = await _ticket_settings_precheck(mongo, bot.rest, cfg)
            return {
                "message": f"Ticket channels, permissions, and entry binding are valid. {desk}"
            }
        if action == "restore_entry":
            message = await settings.repair_entry(ctx, mongo, bot)
            return {"message": message}
        if action == "restore_desk_entry":
            await _ticket_settings_precheck(mongo, bot.rest, cfg)
            message = await settings.repair_desk_entry(ctx, mongo, bot)
            return {"message": message}
        from extensions.commands.tickets import console

        await console.configure_hub_here(
            bot,
            mongo,
            guild_id=GUILD_ID,
            channel_id=int(values.get("console_channel") or 0),
        )
        return {"message": "Staff console checked."}
    if section == "ticket_testing":
        from utils import ticket_testing_control as control
        from extensions.commands.tickets import testing_service
        from cwl_web.manage_content import fingerprint

        current = await testing_service.active_window(testing_service.test_mongo(mongo))
        if fingerprint(current) != row["revision"]:
            raise ValueError("The test window changed. Reload before trying again.")
        if action == "start":
            await control.start_window(
                bot,
                mongo,
                ctx,
                int(values.get("duration_minutes", 60)),
                int(values.get("cleanup_minutes", 60)),
            )
        elif action == "end":
            await control.end_window(bot, mongo, ctx)
        elif action == "clear":
            await testing_service.request_clear(testing_service.test_mongo(mongo))
        elif action == "access":
            await control.update_access(
                bot,
                mongo,
                ctx,
                user_ids=values.get("allowed_user_ids", []),
                role_ids=values.get("allowed_role_ids", []),
                allow_admins=values.get("allow_admins", True),
            )
        else:
            await control.open_test_ticket(ctx, bot, mongo, action)
        return {"message": "Test ticket action completed. " + " ".join(ctx.captured)}
    if section == "cwl_rosters":
        from extensions.commands.fwa import lazy_cwl_service as service
        from utils import lazy_cwl_store as store
        from bson import ObjectId

        tag = values["clan_tag"]
        pool = store.normalize_section(values["section"])
        current = await store.get_active(mongo, tag, section=pool)
        from cwl_web.manage_content import fingerprint

        if fingerprint(current) != row["revision"]:
            raise ValueError(
                "This saved clan changed. Reload and review before trying again."
            )
        if action == "schedule":
            from utils.return_schedule import validate_window

            if pool != "FWA" or current is None:
                raise ValueError("Only saved FWA lists can be scheduled.")
            validate_window(
                values.get("schedule_start"),
                values.get("schedule_end"),
                current,
            )
        expected = current["_id"] if current else None
        kwargs = dict(section=pool, expected_list_id=expected)
        if action == "send":
            from utils.return_reminder_settings import destination

            if not values.get("destination") or int(
                values["destination"]
            ) != await destination(mongo, pool):
                raise ValueError(
                    "Return channel changed. Reload and review before sending."
                )
        try:
            if action == "save":
                result = await service.save_list(tag, int(row["user_id"]), **kwargs)
            elif action == "replace":
                result = await service.replace_list(tag, int(row["user_id"]), **kwargs)
            elif action == "clear":
                result = await service.finish(tag, **kwargs)
            elif action == "add":
                result = await service.add_player_by_tag(
                    tag, values["player_tag"], **kwargs
                )
            elif action == "remove":
                result = {
                    "removed": await store.remove_players(
                        mongo, tag, values["player_tags"], **kwargs
                    )
                }
            elif action == "send":
                review_kwargs = {}
                if values.get("expected_recipient_revision"):
                    review_kwargs["expected_recipient_revision"] = values["expected_recipient_revision"]
                result = await service.remind_now(
                    tag, expected_channel=values.get("destination"),
                    **review_kwargs, **kwargs,
                )
            elif action == "schedule":
                result = await service.set_reminders(
                    tag,
                    True,
                    int(values.get("every_minutes", 60)),
                    schedule={
                        "start": values["schedule_start"],
                        "end": values["schedule_end"],
                    },
                    expected_reminders=current.get("reminders") or {},
                    **kwargs,
                )
            elif action == "start" and current is None:
                result = await service.capture_and_start_returns(
                    tag,
                    int(row["user_id"]),
                    int(values.get("every_minutes", 60)),
                    section=pool,
                )
            elif action == "start":
                result = await service.set_reminders(
                    tag,
                    True,
                    int(values.get("every_minutes", 60)),
                    start_now=True,
                    expected_reminders=(
                        current.get("reminders") or {} if current else {}
                    ),
                    **kwargs,
                )
            elif action == "away":
                result = (
                    {"accounts": await service.away_players(current)}
                    if current
                    else {"accounts": []}
                )
            else:
                result = await service.set_reminders(
                    tag,
                    action != "pause",
                    int(values.get("every_minutes", 60)),
                    expected_reminders=(current.get("reminders") or {} if current else {}),
                    **kwargs,
                )
        except Exception as exc:
            if action == "away" or isinstance(exc, service.ReminderPreflightError):
                raise ValueError(str(exc) or "The return action failed. Try again.") from exc
            raise RuntimeError("Native action outcome needs checking") from exc
        if isinstance(result, dict) and result.get("error"):
            raise ValueError(str(result["error"]))
        if action == "away":
            accounts = [
                {
                    "tag": p.get("tag", ""),
                    "name": p.get("name") or p.get("tag", ""),
                }
                for p in result["accounts"]
            ]
            return {
                "message": (f"{current.get('clan_name') or tag}: {len(accounts)} away"
                            if accounts else "Nobody away"),
                "accounts": accounts,
                "away_count": len(accounts),
                "clan_name": current.get("clan_name") if current else tag,
            }
        if action == "send" and isinstance(result, dict):
            count = result.get("away_count", 0)
            clan_name = result.get("clan_name") or (current or {}).get("clan_name") or tag
            return {
                "message": (f"{clan_name}: return reminder sent to {count} players."
                            if result.get("sent") else "Nobody away. Nothing sent."),
                "clan_name": clan_name, "away_count": count,
                "sent": bool(result.get("sent")),
            }
        summary = []
        if isinstance(result, dict):
            for key, label in (
                ("removed", "Players removed"),
                ("saved_count", "Players saved"),
                ("sent", "Reminders sent"),
                ("failed", "Failed deliveries"),
                ("skipped", "Skipped"),
            ):
                if key in result and isinstance(result[key], (int, str, bool)):
                    summary.append(f"{label}: {result[key]}")
        return {
            "message": "Return reminder action completed.",
            "details": "\n".join(summary),
        }
    if section == "recruit":
        from cwl_web.manage_delivery import publish

        return await publish(bot, mongo, row, ctx)
    raise ValueError("Unknown management action.")


async def _write_heartbeat(mongo):
    state = state_for(mongo)
    async with state.heartbeat_lock:
        if time.monotonic() - state.heartbeat_at < 30:
            return False
        # Bound command time as well as cadence, leaving margin inside the
        # existing 60-second readiness rule. Failed writes never advance it.
        with timeout(5):
            checked_at = time.time()
            await mongo.bot_config.update_one(
                {"_id": WORKER_ID},
                {"$set": {"checked_at": checked_at,
                          "return_recipient_review_at": checked_at}},
                upsert=True,
            )
        state.heartbeat_at = time.monotonic()
        return True


async def maintain_worker_heartbeat(mongo):
    last_warning = float("-inf")
    while True:
        try:
            await _write_heartbeat(mongo)
        except Exception as error:
            # A temporary Mongo failure must not kill the independent heartbeat
            # for the rest of a slow Discord delivery. Cancellation still escapes.
            now = time.monotonic()
            if now - last_warning >= 60:
                logging.getLogger(__name__).warning(
                    "Management heartbeat unavailable: %s", type(error).__name__
                )
                last_warning = now
        await asyncio.sleep(10)


_QUEUE_LOCKS = weakref.WeakKeyDictionary()


def queue_lock():
    return _QUEUE_LOCKS.setdefault(asyncio.get_running_loop(), asyncio.Lock())


async def poll(bot, mongo, *, fast=False, known_work=False):
    lock = queue_lock()
    if lock.locked():
        return 0
    async with lock:
        if fast and not known_work and not await ready_work(mongo):
            return 0
        task = asyncio.create_task(maintain_worker_heartbeat(mongo))
        try:
            if fast:
                return await _process_requests(bot, mongo)
            return await _poll(bot, mongo)
        finally:
            task.cancel()
            import contextlib

            with contextlib.suppress(asyncio.CancelledError):
                await task


_WORK_INDEXES = weakref.WeakKeyDictionary()
_OTHER_WINDOWS = weakref.WeakKeyDictionary()


async def ready_work(mongo):
    from utils.member_profile_runs import ProfileRuns

    loop = asyncio.get_running_loop()
    if _WORK_INDEXES.get(loop) is not mongo:
        await ProfileRuns(mongo).ensure_work_index()
        _WORK_INDEXES[loop] = mongo
    started = time.perf_counter()
    work = await ProfileRuns(mongo).ready_work()
    state = state_for(mongo)
    state.ready, state.ready_at = work, time.monotonic()
    if work:
        logging.getLogger(__name__).info(
            "Management timing stage=ready_lookup run=%s elapsed_ms=%.2f next_in_ms=%.2f",
            work.get("_id", "-"),
            1000 * (time.perf_counter() - started),
            1000 * max(0, work.get("next_at", 0) - time.time()),
        )
    return work


def idle_poll_due(mongo):
    """Idle detection may wait two seconds; active pacing is never slowed."""
    state = state_for(mongo)
    return state.ready is not None or time.monotonic() - state.ready_at >= 2


async def fast_poll(bot, mongo):
    # Idle: one indexed, projected query. Active work releases the lane between
    # checks so the bridge/fallback can proceed, without rounding pacing to ticks.
    work = await ready_work(mongo)
    while work:
        handled = await poll(bot, mongo, fast=True, known_work=True)
        remaining = work.get("next_at", 0) - time.time()
        delay = (
            min(1, max(0.05, remaining)) if remaining > 0 else (0.05 if handled else 1)
        )
        sleep_started = time.perf_counter()
        await asyncio.sleep(delay)
        logging.getLogger(__name__).info(
            "Management timing stage=scheduler_wake run=%s scheduled_ms=%.2f actual_ms=%.2f",
            work.get("_id", "-"),
            1000 * delay,
            1000 * (time.perf_counter() - sleep_started),
        )
        work = await ready_work(mongo)


async def _poll(bot, mongo):
    from utils.manage_operations_runtime import (
        refresh_base_image_cache,
        refresh_town_halls_cache,
        runtime_snapshot,
    )
    from extensions.tasks import band_monitor

    state = state_for(mongo)
    await refresh_town_halls_cache(mongo)
    try:
        await refresh_base_image_cache(mongo)
        snapshot = runtime_snapshot(band_monitor)
        values = {key: value for key, value in snapshot.items() if key != "checked_at"}
        if values != state.band_values or time.monotonic() - state.band_at >= 60:
            await mongo.bot_config.update_one(
                {"_id": "manage-web-band-status"}, {"$set": snapshot}, upsert=True
            )
            state.band_values, state.band_at = values, time.monotonic()
    except Exception:
        logging.getLogger(__name__).warning(
            "Management runtime snapshot unavailable", exc_info=True
        )
    await _write_heartbeat(mongo)
    if time.monotonic() - state.activation_at >= 60:
        from utils.return_bulk import activate

        await activate(mongo)
        state.activation_at = time.monotonic()
    # Cache sweeps only after a fresh confirmed-empty work observation. Pending
    # or unknown work must retain the original immediate stale-claim cleanup.
    idle = time.monotonic() - state.ready_at <= 2 and state.ready is None
    if idle:
        await _expire_requests(mongo, idle=True)
        from utils.member_profile_runs import ProfileRuns

        await ProfileRuns(mongo).prune_throttled(time.time())
        return 0
    return await _process_requests(bot, mongo)


async def _expire_requests(mongo, *, idle=False):
    state = state_for(mongo)
    if idle and time.monotonic() - state.sweep_at < 60:
        return
    # A crashed sending claim is never replayed: the Discord effect may exist.
    await mongo.bot_config.update_many(
        {
            "kind": "manage_web_request",
            "status": "running",
            "started_at": {"$lt": time.time() - 300},
        },
        {
            "$set": {
                "status": "uncertain",
                "finished_at": time.time(),
                "message": STOPPED_UNCONFIRMED,
            }
        },
    )
    state.sweep_at = time.monotonic()


async def _process_requests(bot, mongo):
    from utils.member_profile_runs import ProfileRuns, ProfileRunStopped

    dispatch_started = time.perf_counter()
    try:
        await ProfileRuns(mongo).advance()
    except Exception:
        logging.getLogger(__name__).warning(
            "Member profile run scheduling unavailable", exc_info=True
        )
    advance_ms = 1000 * (time.perf_counter() - dispatch_started)
    sweep_started = time.perf_counter()
    await _expire_requests(mongo)
    sweep_ms = 1000 * (time.perf_counter() - sweep_started)
    handled = 0
    for _ in range(5):
        loop = asyncio.get_running_loop()
        window, used = _OTHER_WINDOWS.get(loop, (time.monotonic(), 0))
        if time.monotonic() - window >= 10:
            window, used = time.monotonic(), 0
        query = {"kind": "manage_web_request", "status": "pending"}
        if used >= 5:
            query["section"] = {"$in": ["member_profiles", "roles"]}
        # Do not claim a standalone or already-materialized child while another
        # member write's known Discord backoff is active. Other sections flow.
        backoff = await ProfileRuns(mongo).lane_backoff(GUILD_ID)
        if backoff:
            if used >= 5:
                break
            query["section"] = {"$nin": ["member_profiles", "roles"]}
        claim_started = time.perf_counter()
        row = await mongo.bot_config.find_one_and_update(
            query,
            {"$set": {"status": "running", "started_at": time.time()}},
            return_document=ReturnDocument.AFTER,
        )
        if not row:
            break
        if row.get("section") == "member_profiles":
            logging.getLogger(__name__).info(
                "Management timing stage=claim_query request=%s elapsed_ms=%.2f advance_ms=%.2f expired_sweep_ms=%.2f dispatch_ms=%.2f",
                row["_id"],
                1000 * (time.perf_counter() - claim_started),
                advance_ms,
                sweep_ms,
                1000 * (time.perf_counter() - dispatch_started),
            )
        if row.get("section") not in ("member_profiles", "roles"):
            used += 1
        _OTHER_WINDOWS[loop] = (window, used)
        handled += 1
        claimed = time.perf_counter()
        try:
            logging.getLogger(__name__).info(
                "Management timing stage=claimed request=%s section=%s action=%s queued_ms=%.2f",
                row["_id"],
                row.get("section"),
                row.get("action"),
                1000 * (time.time() - row["created_at"]),
            )
            if (
                row.get("guild_id") != GUILD_ID
                or (row["section"], row["action"]) not in ACTIONS
                or time.time()
                > min(
                    row.get("expires_at", row["created_at"] + 120),
                    row["created_at"] + 900,
                )
            ):
                raise ValueError(
                    "This request expired. Reload the page before trying again."
                )
            ctx = await context(bot, mongo, row)
            logging.getLogger(__name__).info(
                "Management timing stage=authorization request=%s elapsed_ms=%.2f",
                row["_id"],
                1000 * (time.perf_counter() - claimed),
            )
            result = await asyncio.wait_for(
                dispatch(bot, mongo, row, ctx),
                200 if row["section"] in ("member_profiles", "roles") else 120,
            )
            update = {
                "status": "done",
                "message": result.get("message", "Completed."),
                "result": result,
            }
        except ProfileRunStopped as exc:
            update = {"status": "stopped", "message": str(exc)[:400]}
        except ProfileOutcomeUncertain as exc:
            _warn_uncertain(row, exc)
            update = {"status": "uncertain", "message": str(exc)[:400]}
            if isinstance(getattr(exc, "counts", None), dict):
                update["result"] = {"counts": exc.counts}
        except ValueError as exc:
            update = {"status": "failed", "message": str(exc)[:400]}
        except Exception as error:
            _warn_uncertain(row, error)
            update = {
                "status": "uncertain",
                "message": NOT_CONFIRMED,
            }
            if row.get("section") in ("member_profiles", "roles"):
                retry_after = getattr(error, "retry_after", None)
                if isinstance(retry_after, (int, float)) and retry_after > 0:
                    update["retry_not_before"] = time.time() + retry_after
        await mongo.bot_config.update_one(
            {"_id": row["_id"], "status": "running"},
            {"$set": dict(update, finished_at=time.time())},
        )
        logging.getLogger(__name__).info(
            "Management timing stage=finished request=%s status=%s elapsed_ms=%.2f",
            row["_id"],
            update["status"],
            1000 * (time.perf_counter() - claimed),
        )
        if row.get("parent_id") and (row.get("section"), row.get("action")) in {
            ("member_profiles", "standardize_one"),
            ("roles", "bulk_one"),
        }:
            try:
                await ProfileRuns(mongo).advance()
            except Exception:
                logging.getLogger(__name__).warning(
                    "Member profile completion scheduling unavailable",
                    exc_info=True,
                )

    return handled
