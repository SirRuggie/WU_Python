"""Private administrator controls for the running FWA points monitor."""
from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any
import uuid

import hikari
import lightbulb

from extensions.components import register_action
from extensions.tasks import fwa_points_monitor as monitor
from utils.component_state import get_state, insert_state
from utils.constants import WU_GOLD, WU_RED
from utils.mongo import MongoClient
from utils.manage_ui import breadcrumb, button_emoji


loader = lightbulb.Loader()
TTL = timedelta(minutes=30)
PAGE_SIZE = 5
NO_MENTIONS = {"user_mentions": False, "role_mentions": False, "mentions_everyone": False}


def _identity(ctx: Any) -> tuple[int | None, int | None]:
    user = getattr(getattr(ctx, "user", None), "id", None)
    guild = getattr(getattr(ctx, "interaction", None), "guild_id", None)
    return (int(user) if user is not None else None,
            int(guild) if guild is not None else None)


def _admin(ctx: Any) -> bool:
    member = getattr(ctx.interaction, "member", None) or getattr(ctx, "member", None)
    permissions = getattr(member, "permissions", hikari.Permissions.NONE)
    return bool(permissions & hikari.Permissions.ADMINISTRATOR)


def _safe(value: Any, limit: int = 80) -> str:
    return (str(value).replace("@", "＠").replace("`", "ˋ")
            .replace("<", "‹").replace(">", "›")
            .replace("\n", " ").replace("\r", " ")[:limit])


def _updated_stamp(iso: str) -> str:
    try:
        return f"<t:{int(datetime.fromisoformat(iso).timestamp())}:R>"
    except (TypeError, ValueError):
        return "unknown"


def _error(message: str, state: dict | None = None) -> list:
    rows = [hikari.impl.TextDisplayComponentBuilder(content=f"## FWA Points Monitor\n{message}")]
    if state is not None:
        rows.append(_buttons(
            (f"fwa_points_refresh:{state['_id']}", "Refresh", hikari.ButtonStyle.SECONDARY, False),
            (f"manage_fwa:{state['manage_token']}", "Back to FWA", hikari.ButtonStyle.SECONDARY, False),
        ))
    return [hikari.impl.ContainerComponentBuilder(accent_color=WU_RED, components=rows)]


async def _state(ctx: Any, mongo: MongoClient, token: str) -> tuple[dict | None, str | None]:
    state = await get_state(mongo, token)
    user, guild = _identity(ctx)
    if (state is None or user is None or guild is None
            or state.get("user_id") != user or state.get("guild_id") != guild):
        return None, "Open your own FWA Points Monitor from `/manage`."
    if not _admin(ctx):
        return None, "You need Administrator permission."
    return state, None


async def _new(mongo: MongoClient, **fields: Any) -> dict:
    state = {**fields, "_id": uuid.uuid4().hex}
    await insert_state(mongo, state, ttl=TTL)
    return state


async def _next(mongo: MongoClient, state: dict, **changes: Any) -> dict:
    return await _new(mongo, **{**state, **changes})


def _buttons(*options: tuple[str, str, hikari.ButtonStyle, bool]) -> hikari.impl.MessageActionRowBuilder:
    row = hikari.impl.MessageActionRowBuilder()
    for custom_id, label, style, disabled in options:
        row.add_interactive_button(style, custom_id, label=label, emoji=button_emoji(label), is_disabled=disabled)
    return row


def _monitor_status() -> tuple[str, str, int]:
    running = bool(monitor.detector_task and not monitor.detector_task.done())
    recovery = (monitor.startup_reconciler.status_text()
                if monitor.startup_reconciler is not None else "Stopped")
    retries = sum(not task.done() for task in monitor.active_catchups.values())
    return ("Running" if running else "Not running", recovery, retries)


async def _snapshot(mongo: MongoClient) -> tuple[dict, list[dict]]:
    config = await monitor.load_config(mongo)
    watch = await monitor.effective_watch_list(config, mongo, strict=True)
    return config, watch


async def _panel(mongo: MongoClient, state: dict, notice: str | None = None, *, details: bool = False) -> list:
    try:
        config, watch = await _snapshot(mongo)
    except Exception:
        return _error("Could not refresh monitor status. Try Refresh when clan data recovers.", state)
    pages = max(1, math.ceil(len(watch) / PAGE_SIZE))
    page = max(0, min(int(state.get("page", 0)), pages - 1))
    showing = watch[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    detector, recovery, retries = _monitor_status()
    auto = bool(config.get('auto_post_enabled', False))
    revision = int(config.get('auto_post_revision', 0))
    rows = [
        hikari.impl.TextDisplayComponentBuilder(content=breadcrumb("FWA", "Points Monitor") + "\n## FWA Points Monitor"),
        hikari.impl.TextDisplayComponentBuilder(content=(
            f"**Monitoring: {'On' if config['enabled'] else 'Off'}** · {len(watch)} clans\n"
            f"**Auto-post war plans: {'On' if auto else 'Off'}**\n"
            + ("**Needs attention:** Monitoring is not running. Open Details." if config['enabled'] and detector != "Running" else "**Needs attention:** Some checks are retrying. Open Details." if retries else "Latest results and update times are shown below.")
        )),
        hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL),
        hikari.impl.TextDisplayComponentBuilder(content=(
            f"### Effective watch list · {len(watch)} clans · Page {page + 1}/{pages}\n"
            "FWA clans are watched automatically."
        )),
    ]
    if notice:
        rows.append(hikari.impl.TextDisplayComponentBuilder(content=f"-# {_safe(notice, 700)}"))
    for entry in showing:
        tag = entry["tag"]
        record = await mongo.fwa_points.find_one({"_id": tag})
        if record and record.get("raw_verdict"):
            verdict = _safe(record["raw_verdict"], 90)
            last = (
                f"{verdict}\nWar #{record.get('war_number', '?')} · "
                f"Sync #{record.get('sync_number', '?')} · "
                f"Balance {_safe(record.get('point_balance', '?'), 50)} · "
                f"updated {_updated_stamp(record.get('scraped_at', ''))}"
            )
        else:
            last = "No verdict yet"
        rows.append(hikari.impl.SectionComponentBuilder(
            components=[hikari.impl.TextDisplayComponentBuilder(content=(
                f"**{_safe(entry['name'], 55)}** (`{tag}`)\n-# {last}"
            ))],
            accessory=hikari.impl.LinkButtonBuilder(
                url=f"https://points.fwafarm.com/clan?tag={tag}", label="Open Page",
            ),
        ))
    if not showing:
        rows.append(hikari.impl.TextDisplayComponentBuilder(content="No clans are watched yet."))
    rows.append(_buttons(
        (f"fwa_points_page:{state['_id']}|{page - 1}", "Previous", hikari.ButtonStyle.SECONDARY, page == 0),
        (f"fwa_points_page:{state['_id']}|{page + 1}", "Next", hikari.ButtonStyle.SECONDARY, page >= pages - 1),
        (f"fwa_points_refresh:{state['_id']}", "Refresh", hikari.ButtonStyle.SECONDARY, False),
    ))
    rows.append(_buttons(
        (f"fwa_points_toggle:{state['_id']}|on", "Enable", hikari.ButtonStyle.SECONDARY, bool(config["enabled"])),
        (f"fwa_points_toggle:{state['_id']}|off", "Disable", hikari.ButtonStyle.SECONDARY, not bool(config["enabled"])),
        (f"fwa_points_auto_toggle:{state['_id']}|{int(not auto)}|{revision}|{int(auto)}",
         'Turn auto-post Off' if auto else 'Turn auto-post On', hikari.ButtonStyle.SECONDARY, False),
    ))
    rows.append(_buttons((f"fwa_points_details:{state['_id']}", "Details", hikari.ButtonStyle.SECONDARY, False)))
    if details:
        rows.append(hikari.impl.TextDisplayComponentBuilder(content=f"### Details\nDetector: {detector} · Active retries: {retries}\nStartup recovery: {_safe(recovery, 180)}"))
    rows.append(hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL))
    rows.append(_buttons(
        (f"manage_fwa:{state['manage_token']}", "Back to FWA", hikari.ButtonStyle.SECONDARY, False),
        (f"manage_home:{state['manage_token']}", "Management Home", hikari.ButtonStyle.SECONDARY, False),
    ))
    return [hikari.impl.ContainerComponentBuilder(accent_color=WU_GOLD, components=rows)]


@register_action("fwa_points_details", preload_state=False)
@lightbulb.di.with_di
async def details_panel(ctx: Any, action_id: str, mongo: MongoClient = lightbulb.di.INJECTED, **_: Any):
    state, problem = await _state(ctx, mongo, action_id)
    return _error(problem) if problem else await _panel(mongo, state, details=True)


async def open_dashboard(
    ctx: Any, mongo: MongoClient, *, manage_token: str, deferred: bool = False,
) -> None:
    if not deferred:
        await ctx.defer(ephemeral=True)
    user, guild = _identity(ctx)
    if user is None or guild is None or not _admin(ctx):
        await ctx.interaction.edit_initial_response(
            components=_error("You need Administrator permission."), **NO_MENTIONS,
        )
        return
    state = await _new(mongo, user_id=user, guild_id=guild, manage_token=manage_token, page=0)
    await ctx.interaction.edit_initial_response(components=await _panel(mongo, state), **NO_MENTIONS)


@register_action("fwa_points_refresh", preload_state=False)
@lightbulb.di.with_di
async def refresh(ctx: Any, action_id: str,
                  mongo: MongoClient = lightbulb.di.INJECTED, **_: Any) -> list:
    state, problem = await _state(ctx, mongo, action_id)
    if problem:
        return _error(problem)
    return await _panel(mongo, await _next(mongo, state), "Status refreshed.")


@register_action("fwa_points_page", preload_state=False)
@lightbulb.di.with_di
async def page(ctx: Any, action_id: str,
               mongo: MongoClient = lightbulb.di.INJECTED, **_: Any) -> list:
    sid, sep, number = action_id.partition("|")
    state, problem = await _state(ctx, mongo, sid)
    if problem:
        return _error(problem)
    try:
        target = int(number) if sep else 0
    except ValueError:
        target = 0
    return await _panel(mongo, await _next(mongo, state, page=max(0, target)))


@register_action("fwa_points_toggle", preload_state=False)
@lightbulb.di.with_di
async def toggle(ctx: Any, action_id: str,
                 mongo: MongoClient = lightbulb.di.INJECTED, **_: Any) -> list:
    sid, sep, choice = action_id.partition("|")
    state, problem = await _state(ctx, mongo, sid)
    if problem:
        return _error(problem)
    if not sep or choice not in {"on", "off"}:
        return await _panel(mongo, state, "Select Enable or Disable.")
    cancelled = await monitor.set_monitor_enabled(mongo, choice == "on")
    notice = ("Monitor enabled. Checks start again within 10 minutes." if choice == "on" else
              f"Monitor disabled. Active retry tasks stopped: {cancelled}.")
    return await _panel(mongo, await _next(mongo, state), notice)


@register_action('fwa_points_auto_toggle', preload_state=False)
@lightbulb.di.with_di
async def auto_toggle(ctx: Any, action_id: str, mongo: MongoClient = lightbulb.di.INJECTED, **_: Any):
    try:
        sid, desired, revision, old = action_id.split('|')
        if desired not in ('0', '1') or old not in ('0', '1') or not revision.isdigit():
            raise ValueError('Select the Auto-post control again.')
    except ValueError:
        return _error('Open FWA Points Monitor again.')
    state, problem = await _state(ctx, mongo, sid)
    if problem:
        return _error(problem)
    try:
        await monitor.set_auto_post_enabled(mongo, desired == '1', expected_config={
            'auto_post_enabled': old == '1', 'auto_post_revision': int(revision)})
        notice = 'Auto-post war plans is On.' if desired == '1' else 'Auto-post war plans is Off.'
    except ValueError as exc:
        notice = str(exc)
    return await _panel(mongo, await _next(mongo, state), notice)


REMOVED_CONTROL = "This control was removed. Run /fwapoints again."


@register_action("fwa_points_add", no_return=True, preload_state=False)
@register_action("fwa_points_add_submit", is_modal=True, no_return=True, preload_state=False)
@register_action("fwa_points_select_extra", no_return=True, preload_state=False)
@register_action("fwa_points_remove", no_return=True, preload_state=False)
@lightbulb.di.with_di
async def removed_control(ctx: Any, action_id: str, **_: Any) -> None:
    """Acknowledge obsolete controls without touching stored configuration."""
    await ctx.respond(REMOVED_CONTROL, ephemeral=True, **NO_MENTIONS)
