"""/fwa bases in a DM posts as an interaction follow-up, members only."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import hikari

from test_town_halls_discord_bases_245 import built, snapshot  # noqa: F401  (pytest fixture)


def _ctx():
    return NS(user=NS(id=222, mention="<@222>"), respond=AsyncMock(), guild_id=None, channel_id=333,
              member=None, interaction=NS(values=["th19_new"]))


def _bot(member=True):
    side = None if member else hikari.NotFoundError("u", {}, b"")
    return NS(rest=NS(fetch_member=AsyncMock(side_effect=side), create_message=AsyncMock()))


def _select(ctx, bot, base_only=False):
    from extensions.commands.fwa.bases import fwa_bases_th_select
    mongo = NS()
    asyncio.run(fwa_bases_th_select.__wrapped__._func(user_id=111, base_only=base_only, bot=bot, mongo=mongo, ctx=ctx))


def test_dm_select_posts_follow_up_with_recipient_mention(snapshot):
    ctx, bot = _ctx(), _bot()
    _select(ctx, bot)
    bot.rest.create_message.assert_not_awaited()
    assert bot.rest.fetch_member.await_args.args == (644963518025826315, 222)
    sent = ctx.respond.await_args.kwargs
    assert sent["ephemeral"] is False and sent["user_mentions"] == [111] and sent["role_mentions"] is False
    text = str(built(sent["components"]))
    assert "<@111>" in text and "Requested by <@222>" in text and "Non-merged instructions" in text


def test_dm_select_refuses_non_member(snapshot):
    from extensions.commands.fwa.bases import NOT_MEMBER
    ctx, bot = _ctx(), _bot(member=False)
    _select(ctx, bot)
    ctx.respond.assert_awaited_once_with(NOT_MEMBER, ephemeral=True)
    bot.rest.create_message.assert_not_awaited()
