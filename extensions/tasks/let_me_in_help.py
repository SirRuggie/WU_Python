"""Silent return-to-clan help sticky in the let-me-in channel."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import hikari
import lightbulb
from hikari.impl import (
    ContainerComponentBuilder as Container,
    SeparatorComponentBuilder as Separator,
    TextDisplayComponentBuilder as Text,
)

from extensions.tasks.sticky_transport import DiscordStickyTransport
from utils.constants import WU_GOLD
from utils.mongo import MongoClient
from utils.sticky_message import StickyMessage, StickyTarget, aware

loader = lightbulb.Loader()
log = logging.getLogger(__name__)
GUILD_ID = 644963518025826315
CHANNEL_ID = 1087536314582323221
CHECK_SECONDS = 60
STICKY_AFTER = timedelta(minutes=30)
BODY = (
    "Ping <@&769130325460254740> with your clan name. Do not ping clan roles. "
    "A clan ping reaches every member of that clan."
)
STICKY = StickyMessage(StickyTarget(GUILD_ID, CHANNEL_ID), quiet=STICKY_AFTER)
_bot = None
_mongo = None
_task = None


def _sticky_components():
    return [
        Container(
            accent_color=WU_GOLD,
            components=[
                Text(content="### 🚪 Need back in?"),
                Separator(divider=True, spacing=hikari.SpacingType.SMALL),
                Text(content=BODY),
            ],
        )
    ]


@loader.listener(hikari.GuildMessageCreateEvent)
@lightbulb.di.with_di
async def on_help_message(
    event: hikari.GuildMessageCreateEvent,
    mongo: MongoClient = lightbulb.di.INJECTED,
):
    if int(event.guild_id) != GUILD_ID or int(event.channel_id) != CHANNEL_ID:
        return
    author = getattr(event.message, "author", None)
    if author is None or getattr(author, "is_bot", False):
        return
    await STICKY.note_human(
        mongo,
        aware(getattr(event.message, "created_at", None))
        or datetime.now(timezone.utc),
    )


async def sweep_once(bot=None, mongo=None, *, now: datetime | None = None):
    bot, mongo = bot or _bot, mongo or _mongo
    now = now or datetime.now(timezone.utc)
    if bot is None or mongo is None:
        return
    try:
        transport = DiscordStickyTransport(bot, STICKY.target, _sticky_components)
        if await transport.validated_channel() is None:
            return
        await STICKY.drain_pending(mongo, now)
        await STICKY.drain_deletes(transport, mongo, now)
        await STICKY.refresh(transport, mongo, now)
        await STICKY.drain_deletes(transport, mongo, now)
    except Exception:
        log.exception("Let-me-in help sticky check failed for %s", CHANNEL_ID)


async def _loop():
    while True:
        await sweep_once()
        await asyncio.sleep(CHECK_SECONDS)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def on_started(
    event: hikari.StartedEvent,
    bot: hikari.GatewayBot = lightbulb.di.INJECTED,
    mongo: MongoClient = lightbulb.di.INJECTED,
):
    global _bot, _mongo, _task
    _bot, _mongo = bot, mongo
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop(), name="let-me-in-help")


@loader.listener(hikari.StoppingEvent)
async def on_stopping(event: hikari.StoppingEvent):
    global _task
    if _task and not _task.done():
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    _task = None
