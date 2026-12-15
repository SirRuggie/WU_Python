"""Private user Apps cards, sharing the slash and profile renderers."""

import coc
import hikari
import lightbulb

from extensions.commands.member_roles import show_accounts, show_roles
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.mongo import MongoClient

loader = lightbulb.Loader()


@loader.command
class ViewRoles(lightbulb.UserCommand, name="View roles",
                contexts=[hikari.ApplicationContextType.GUILD],
                integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL]):
    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     bot: hikari.GatewayBot = lightbulb.di.INJECTED):
        if ctx.interaction.guild_id == WARRIORS_UNITED_GUILD_ID:
            await ctx.defer(ephemeral=True)
        await show_roles(ctx, int(self.target.id), mongo, bot, user=self.target)


@loader.command
class ViewAccounts(lightbulb.UserCommand, name="View accounts",
                   contexts=[hikari.ApplicationContextType.GUILD],
                   integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL]):
    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, coc_client: coc.Client = lightbulb.di.INJECTED):
        if ctx.interaction.guild_id == WARRIORS_UNITED_GUILD_ID:
            await ctx.defer(ephemeral=True)
        await show_accounts(ctx, int(self.target.id), coc_client, user=self.target)
