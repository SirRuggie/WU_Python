"""/fwa-base sends a base inside a DM as an interaction follow-up."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import hikari

from test_town_halls_discord_bases_245 import built, snapshot  # noqa: F401  (pytest fixture)


def _ctx(user_id=222):
    return NS(user=NS(id=user_id, mention=f"<@{user_id}>"), respond=AsyncMock(),
              interaction=NS(values=["th19_new"]), channel_id=333, guild_id=None)


def _bot(member=True):
    side = None if member else hikari.NotFoundError("u", {}, b"")
    return NS(rest=NS(fetch_member=AsyncMock(side_effect=side), create_message=AsyncMock()))


def test_command_is_user_install_dm_only():
    from extensions.commands.dm_base import DmBase
    command = DmBase._command_data
    assert list(command.integration_types) == [hikari.ApplicationIntegrationType.USER_INSTALL]
    assert set(command.contexts) == {hikari.ApplicationContextType.PRIVATE_CHANNEL,
                                     hikari.ApplicationContextType.BOT_DM}


def test_select_sends_follow_up_in_dm_without_channel_post_or_mentions(snapshot):
    from extensions.commands.dm_base import fwa_dm_base_select
    ctx, bot = _ctx(), _bot()
    asyncio.run(fwa_dm_base_select.__wrapped__._func(user_id=222, base_only=False, bot=bot, ctx=ctx))
    bot.rest.create_message.assert_not_awaited()
    sent = ctx.respond.await_args_list[0].kwargs
    assert sent["ephemeral"] is False and sent["user_mentions"] is False and sent["role_mentions"] is False
    text = str(built(sent["components"]))
    assert "Town Hall 19 Non-merged" in text and "Non-merged instructions" in text
    assert "Requested by <@222>" in text
    assert ctx.respond.await_args_list[1].kwargs["edit"] is True


def test_select_refuses_other_user_and_non_member(snapshot):
    from extensions.commands.dm_base import fwa_dm_base_select, NOT_MEMBER
    for user_id, bot in ((999, _bot()), (222, _bot(member=False))):
        ctx = _ctx()
        asyncio.run(fwa_dm_base_select.__wrapped__._func(user_id=user_id, base_only=False, bot=bot, ctx=ctx))
        assert ctx.respond.await_args.args[0] == NOT_MEMBER
        assert ctx.respond.await_count == 1
