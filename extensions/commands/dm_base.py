"""/fwa-base: send an FWA base inside a direct message.

Works only as a user-installed command, so staff can run it in a DM or group
DM with a recruit. The bot is not a member of that DM, so the base goes out as
an interaction follow-up, never through bot.rest.create_message.
"""
import uuid

import hikari
import lightbulb
from hikari.impl import (
    ContainerComponentBuilder as Container, MessageActionRowBuilder as ActionRow,
    TextDisplayComponentBuilder as Text,
)

from extensions.commands.fwa.bases import base_components
from extensions.components import register_action
from utils.component_state import insert_state
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD
from utils.mongo import MongoClient
from utils.town_hall_base_views import base_choice, base_menu

loader = lightbulb.Loader()

NOT_MEMBER = "Only Warriors United members can send bases."


async def is_family_member(bot: hikari.RESTAware, user_id: int) -> bool:
    try:
        await bot.rest.fetch_member(WARRIORS_UNITED_GUILD_ID, user_id)
    except hikari.NotFoundError:
        return False
    return True


@loader.command
class DmBase(
    lightbulb.SlashCommand,
    name="fwa-base",
    description="Send an FWA base in this DM",
    contexts=[hikari.ApplicationContextType.PRIVATE_CHANNEL, hikari.ApplicationContextType.BOT_DM],
    integration_types=[hikari.ApplicationIntegrationType.USER_INSTALL],
):
    base_only = lightbulb.boolean("base-only", "Send only the base link button without description", default=False)

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                     mongo: MongoClient = lightbulb.di.INJECTED) -> None:
        await ctx.defer(ephemeral=True)
        if not await is_family_member(bot, ctx.user.id):
            await ctx.respond(NOT_MEMBER, ephemeral=True)
            return
        action_id = str(uuid.uuid4())
        menu = base_menu(f"fwa_dm_base_select:{action_id}")
        if menu is None:
            await ctx.respond("No base links are set.", ephemeral=True)
            return
        await insert_state(mongo, {"_id": action_id, "user_id": ctx.user.id, "base_only": self.base_only})
        await ctx.respond(components=[Container(accent_color=WU_GOLD, components=[
            Text(content="## Select FWA Base Town Hall Level"),
            Text(content="Select the Town Hall level of the recruit in the menu below."),
            ActionRow(components=[menu]),
        ])], ephemeral=True)


@register_action("fwa_dm_base_select", no_return=True, requires_state=True)
@lightbulb.di.with_di
async def fwa_dm_base_select(user_id: int, base_only: bool, bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                             **kwargs):
    ctx = kwargs["ctx"]
    if int(ctx.user.id) != int(user_id) or not await is_family_member(bot, ctx.user.id):
        await ctx.respond(NOT_MEMBER, ephemeral=True)
        return
    choice = ctx.interaction.values[0]
    base = base_choice(choice)
    if base is None:
        await ctx.respond(f"No base link is set for {choice}.", ephemeral=True)
        return
    # No recipient mention: everyone in the DM already sees the message.
    components = base_components(base, base_only=base_only, user_mention="", requester_mention=ctx.user.mention)
    if not base_only:
        components = components[1:]
    await ctx.respond(components=components, ephemeral=False, user_mentions=False, role_mentions=False)
    await ctx.respond(components=[Container(accent_color=WU_GOLD, components=[
        Text(content=f"Sent {base['friendly_name']}."),
    ])], edit=True)
