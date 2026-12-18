import asyncio
import dataclasses
import datetime
import functools
import inspect
import logging
import os
import uuid
from contextvars import ContextVar
from typing import Any, Callable, get_type_hints

import hikari.events
import lightbulb
import pendulum as pend

from hikari.events.interaction_events import ComponentInteractionCreateEvent
from utils.constants import WU_GOLD
from utils.mongo import MongoClient
from utils.recruit_error_reporting import is_recruit_action, notify as notify_recruit_error
from utils.gauntlet_diagnostics import click_trace, observed, event as gauntlet_event
from utils.component_state import get_state, prepare_storage

loader = lightbulb.Loader()

_log = logging.getLogger(__name__)
_expired_interaction = ContextVar("expired_component_interaction", default=None)


def interaction_token_dead(ctx) -> bool:
    """Report expired acknowledgement for this handler without mutating slotted contexts."""
    return ctx is not None and _expired_interaction.get() is ctx


# The only copy a clicker ever sees from the dispatcher itself. It says what to
# DO, because "unknown action" is never actionable to the person who clicked.
MSG_STALE_PANEL = (
    "⚠️ This panel is out of date and can no longer be used.\n"
    "Use the command again to get a new panel."
)

# The ref is the whole point: without it, "the button didn't work" cannot be
# matched to a traceback across the ~120 handlers in 40 files.
MSG_INTERNAL_ERROR = (
    "❌ Something went wrong handling that.\n"
    "The error was saved (ref `{ref}`). Try again, or use the command again."
)


@dataclasses.dataclass(frozen=True, slots=True)
class Action:
    """One registered component handler.

    Replaces the 7-tuple this registry used to hold. That tuple was unpacked by
    position in two places with hand-matched names, and had already drifted from
    its own type annotation, which declared five elements while seven were stored.
    """

    fn: Callable[..., Any]
    name: str
    user_only: bool  # stored, NOT enforced - see docs/component-dispatcher.md
    no_return: bool
    is_modal: bool
    ephemeral: bool  # legacy metadata; message edits cannot change visibility
    opens_modal: bool
    requires_state: bool
    preload_state: bool
    group: str | None
    declared_at: str  # "file:line" of the @register_action, for duplicate reporting


registered_functions: dict[str, Action] = {}

# Routing keys declared via register_action(group=...). Held separately from
# registered_functions so a group key can never be mistaken for an action name.
group_keys: set[str] = set()

# Retired action name -> current name.
#
# WHY THIS EXISTS: component custom_ids never expire. Discord does not garbage
# collect messages, and a button posted a year ago still fires an interaction
# carrying whatever action name it was built with. Renaming an action therefore
# breaks every message already in the guild, permanently, with no deprecation
# path - and a dashboard's panels are exactly the messages that linger.
#
# Declaring the old name as an alias keeps those messages working:
#
#     @register_action("ticket_console", aliases=("ticket_dashboard",))
#
# This is what makes an iterating dashboard project safe. Leave aliases in place
# indefinitely; they cost one dict entry and removing one re-breaks old panels.
action_aliases: dict[str, str] = {}


def _declaration_site(depth: int = 2) -> str:
    """`file:line` of the @register_action application.

    Read from the call frame, NOT from the decorated function. register_action is
    applied above @lightbulb.di.with_di, so the function it receives is already
    linkd's wrapper and reports `linkd.solver` as its module regardless of which
    file registered the action - which made the duplicate warning useless, since
    both sides of a collision printed the same name.
    """
    frame = inspect.currentframe()
    try:
        for _ in range(depth):
            if frame is None:
                return "<unknown>"
            frame = frame.f_back
        if frame is None:
            return "<unknown>"
        filename = frame.f_code.co_filename
        try:
            filename = os.path.relpath(filename)
        except (ValueError, OSError):
            # ValueError: different drive on Windows. OSError: relpath calls
            # getcwd(). Either way the absolute path is still useful, and this
            # runs at import for every action - it must not be able to raise.
            pass
        return f"{filename}:{frame.f_lineno}"
    finally:
        # Frames hold references to locals; drop ours rather than leaving a cycle.
        del frame


def register_action(
        name: str,
        user_only: bool = False,
        no_return: bool = False,
        is_modal: bool = False,
        ephemeral: bool = False,
        opens_modal: bool = False,
        group: str | None = None,
        aliases: tuple[str, ...] = (),
        requires_state: bool = False,
        preload_state: bool = True,
):
    if requires_state and not preload_state:
        # _dispatch only checks requires_state inside the `if action.preload_state`
        # branch (see the `else: kw = {}` right below it) -- with preload_state=False
        # that check never runs, so requires_state=True is a silent no-op: an
        # expired/missing state row is never refused, it is just handed to the
        # handler as an empty dict. Fail at registration instead of at runtime.
        raise ValueError(
            f"register_action({name!r}): requires_state=True has no effect when "
            "preload_state=False -- state is never loaded to check. Drop "
            "requires_state, or drop preload_state=False if the handler does "
            "need preloaded state before it runs."
        )

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(func)
        hints = get_type_hints(func)

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            # bind the incoming args/kwargs to parameter names
            bound = sig.bind_partial(*args, **kwargs)

            # for each argument, if the hint is pendulum.DateTime
            # but the value is a stdlib datetime, convert it
            for param_name, value in bound.arguments.items():
                hint = hints.get(param_name)
                if hint is pend.DateTime \
                        and isinstance(value, datetime.datetime) \
                        and not isinstance(value, pend.DateTime):
                    bound.arguments[param_name] = pend.instance(value)

            # call the original, with converted values
            return await func(*bound.args, **bound.kwargs)

        if group:
            group_keys.add(group)

        # Warn, do not raise. Static registrations are enforced as unique by
        # tests/test_component_action_names.py; retaining the warning here keeps
        # a dynamic/plugin collision visible without turning it into a boot outage.
        declared_at = _declaration_site()

        existing = registered_functions.get(name)
        if existing is not None:
            _log.warning(
                "duplicate component action %r: %s replaces %s - "
                "import order is deciding which one runs",
                name, declared_at, existing.declared_at,
            )

        registered_functions[name] = Action(
            fn=wrapper,
            name=name,
            user_only=user_only,
            no_return=no_return,
            is_modal=is_modal,
            ephemeral=ephemeral,
            opens_modal=opens_modal,
            requires_state=requires_state,
            preload_state=preload_state,
            group=group,
            declared_at=declared_at,
        )

        for alias in aliases:
            action_aliases[alias] = name

        return wrapper

    return decorator


def _resolve(name: str) -> Action | None:
    """Follow retired aliases to the live action. Returns None if there isn't one."""
    seen: set[str] = set()
    while name in action_aliases and name not in seen:
        seen.add(name)
        name = action_aliases[name]
    return registered_functions.get(name)


async def _refuse(ctx, message: str) -> None:
    """Tell the clicker something, without touching the message they clicked.

    Safe both before and after defer: lightbulb sends an initial response when the
    interaction is unacknowledged and a followup when it is not. Ephemeral either
    way - a dashboard message can be visible to a whole channel, and an error
    belongs to the person who clicked, not to everyone watching.
    """
    try:
        raw = getattr(ctx.interaction, "custom_id", "")
        name = raw.partition(":")[0]
        if name in group_keys:
            name = next(iter(getattr(ctx.interaction, "values", ()) or ()), name)
        if is_recruit_action(_resolve(name)):
            message = await notify_recruit_error(ctx, message)
        await ctx.respond(message, ephemeral=True)
    except Exception:
        _log.exception("failed to deliver dispatcher message to user")


def build_ctx(interaction: hikari.ComponentInteraction | hikari.ModalInteraction, client: lightbulb.Client, is_modal = False):
    if not is_modal:
        return lightbulb.components.MenuContext(client, None, interaction, None, None, None, asyncio.Event())
    else:
        return lightbulb.components.ModalContext(client, None, interaction, asyncio.Event())


@lightbulb.di.with_di
async def component_handler(
        ctx: lightbulb.components.MenuContext | lightbulb.components.ModalContext,
        mongo: MongoClient = lightbulb.di.INJECTED,
):
    """Entry point. No exception may escape this function.

    Before this boundary existed, a raising handler produced the worst failure a
    component can have: `defer(edit=True)` sends DEFERRED_MESSAGE_UPDATE, which
    acknowledges silently and shows no loading state, so the button simply
    un-pressed and nothing happened - no error, no spinner, nothing. Discord had
    already been acknowledged, so it never showed "This interaction failed"
    either. Indistinguishable from a slow bot, which invites re-clicking.
    """
    try:
        await _dispatch(ctx, mongo)
    except Exception:
        gauntlet_event("dispatch_failed")
        ref = uuid.uuid4().hex[:8]
        _log.exception(
            "component dispatch failed ref=%s custom_id=%r user=%s",
            ref, getattr(ctx.interaction, "custom_id", "<unknown>"), ctx.user.id,
        )
        await _refuse(ctx, MSG_INTERNAL_ERROR.format(ref=ref))


async def _dispatch(ctx, mongo):
    """Test-prefixed controls enter isolation before any state or action lookup."""
    from utils.ticket_testing_context import PREFIX, test_dependencies
    raw = ctx.interaction.custom_id
    if raw.startswith('ct:'):
        from utils.text_command_actions import handle
        return await handle(ctx.interaction, mongo)
    if not raw.startswith(PREFIX):
        return await _dispatch_impl(ctx, mongo)
    inner = raw[len(PREFIX):]
    action_name = inner.partition(":")[0]
    if not action_name.startswith("ticket_v2_"):
        await _refuse(ctx, "That control is not available in ticket testing.")
        return
    action = _resolve(action_name)
    if action is None:
        await _refuse(ctx, MSG_STALE_PANEL)
        return
    deferred = not action.is_modal and not action.opens_modal
    if deferred:
        await observed("acknowledgement", ctx.defer, edit=True)
    from utils.ticket_testing_control import require_test_access
    bot = ctx.interaction.app
    try:
        scoped, window = await require_test_access(ctx, mongo, bot)
        channel_id = int(getattr(ctx, "channel_id", None) or ctx.interaction.channel_id)
        test_ticket = await scoped.tickets.find_one({
            "mode": "test", "window_generation": window.get("generation"),
            "$or": [{"location.id": channel_id}, {"location.staff_space_id": channel_id}],
        })
        if not test_ticket:
            raise ValueError("This ticket belongs to an earlier test window. Open a new test ticket.")
    except ValueError as exc:
        if deferred:
            await ctx.interaction.execute(content=str(exc), flags=hikari.MessageFlag.EPHEMERAL)
        else:
            await _refuse(ctx, str(exc))
        return
    async with test_dependencies(scoped, bot, ctx) as (test_ctx, _test_bot):
        test_ctx._test_already_deferred = deferred
        return await _dispatch_impl(test_ctx, scoped)


async def _dispatch_impl(
        ctx: lightbulb.components.MenuContext | lightbulb.components.ModalContext,
        mongo: MongoClient,
):
    raw = ctx.interaction.custom_id
    # partition never raises; split(":", 1) raised ValueError on a colon-less id
    command_name, _, action_id = raw.partition(":")

    # Route on whether the CUSTOM_ID names a group, not on whether the resolved
    # action happens to belong to one. The old check read the action's own group
    # field, so a button pointing straight at a grouped action took the select
    # branch, found no .values, and returned silently - which is why
    # fwa_data.py:773's "Back to Main Menu" button has never worked.
    if command_name in group_keys:
        # ModalInteraction has no .values at all, so getattr rather than access.
        values = getattr(ctx.interaction, "values", None)
        if not values:
            _log.warning("group %r routed with no selection (custom_id=%r)", command_name, raw)
            await _refuse(ctx, MSG_STALE_PANEL)
            return
        command_name = values[0]

    action = _resolve(command_name)
    if action is None:
        # Previously: .get() returned None and was tuple-unpacked immediately,
        # raising TypeError before any response, so the user got a 3-second hang
        # and "This interaction failed".
        _log.warning(
            "unknown component action %r (custom_id=%r, user=%s)",
            command_name, raw, ctx.user.id,
        )
        await _refuse(ctx, MSG_STALE_PANEL)
        return

    from extensions.commands.clan.dashboard.permissions import dashboard_guard_for, require_dashboard_role
    dashboard_guard = dashboard_guard_for(command_name)
    if dashboard_guard and not await require_dashboard_role(ctx, *dashboard_guard):
        return

    # Only defer if not a modal AND not opening a modal. The defer comes
    # before ANY other await (state load, handler) on purpose: it is the
    # 3-second acknowledgement, and everything after it has 15 minutes.
    token_dead = False
    if not action.is_modal and not action.opens_modal and not getattr(ctx, "_test_already_deferred", False):
        try:
            await observed("acknowledgement", ctx.defer, edit=True)
        except hikari.NotFoundError as exc:
            if getattr(exc, "code", None) != 10062:
                raise
            # (10062) Unknown interaction: the 3-second window was already
            # gone when the defer arrived - on a busy host the event loop can
            # stall that long. Live symptom: "WU Wizard didn't respond in
            # time" on Save confirmed cards. The button still sits on a real
            # message, so the work continues and the result is delivered by
            # editing that message over REST instead of dying silently.
            gauntlet_event("acknowledgement_token_expired")
            token_dead = True
            _log.warning(
                "interaction token dead before defer custom_id=%r user=%s; "
                "falling back to editing the message over REST",
                raw, ctx.user.id,
            )

    if action.preload_state:
        kw = await get_state(mongo, action_id, {"_id": 0})
        if kw is None and action.requires_state:
            _log.info("expired component state action=%s id=%s", action.name, action_id)
            await _refuse(ctx, MSG_STALE_PANEL)
            return
        kw = kw or {}
    else:
        # Modal submissions cannot be deferred by the dispatcher in the
        # general case: several legacy handlers answer by updating the source
        # message, while others create a private response. Opted-in handlers
        # acknowledge first, then load and validate their own state.
        kw = {}
    kw = kw | {"color" : WU_GOLD, "action_id" : action_id, "ctx": ctx}
    token = _expired_interaction.set(ctx if token_dead else None)
    try:
        components = await action.fn(**kw)
    except hikari.NotFoundError as exc:
        if not interaction_token_dead(ctx) or getattr(exc, "code", None) not in (10015, 10062):
            raise
        _log.warning(
            "skipped expired interaction reply custom_id=%r user=%s",
            raw, ctx.user.id,
        )
        gauntlet_event("reply_skipped_token_expired")
        return
    finally:
        _expired_interaction.reset(token)

    if not action.no_return:
        if token_dead:
            # The interaction can no longer answer, but the originating
            # message can still be edited directly - same visible result as
            # the deferred edit would have had.
            message = getattr(ctx.interaction, "message", None)
            if components is not None and message is not None:
                await ctx.interaction.app.rest.edit_message(
                    message.channel_id, message.id, components=components,
                    user_mentions=False, role_mentions=False,
                    mentions_everyone=False,
                )
        elif action.is_modal:
            # ModalContext inherits the plain response mixin, which has no edit=
            # parameter at all - passing one raises TypeError. Unreached so far
            # only because all 12 is_modal registrations also set no_return=True,
            # so the first modal handler written without it would have crashed.
            await ctx.respond(components=components)
        else:
            # An edit preserves the existing message's visibility. Passing
            # ephemeral= here is ignored by Discord/lightbulb and suggests a
            # guarantee the dispatcher cannot make.
            # components=None would strip every component from the source
            # message (hikari documents None as "remove all"), which on a
            # components-v2 message is a 400. A handler returning None means
            # "leave the message exactly as it is".
            if components is not None:
                await ctx.respond(components=components, edit=True)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def prepare_component_state(
    _: hikari.StartedEvent,
    mongo: MongoClient = lightbulb.di.INJECTED,
) -> None:
    """Install expiry and migrate only audited legacy state after startup."""
    await prepare_storage(mongo)



@loader.listener(hikari.events.ComponentInteractionCreateEvent)
async def component_interaction(
        event: ComponentInteractionCreateEvent,
        client: lightbulb.Client = lightbulb.di.INJECTED,
):
    with click_trace(event.interaction):
        ctx = build_ctx(event.interaction, client)
        await component_handler(ctx=ctx)


@loader.listener(hikari.events.ModalInteractionCreateEvent)
async def modal_interaction(
        event: hikari.events.ModalInteractionCreateEvent,
        client: lightbulb.Client = lightbulb.di.INJECTED,
):
    ctx = build_ctx(event.interaction, client, True)
    await component_handler(ctx=ctx)
