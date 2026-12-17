"""/lineup: one clan's war lineup in map order, with linked Discord members."""
from __future__ import annotations

import asyncio

import hikari
import lightbulb
from hikari.impl import ContainerComponentBuilder as Container, TextDisplayComponentBuilder as Text

from extensions.autocomplete import clans as clan_choices
from extensions.commands.strikes import authorized
from utils import war_lineup
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD
from utils.mongo import MongoClient
from utils.strike_store import tag

loader = lightbulb.Loader()
NO_MENTIONS = {'user_mentions': False, 'role_mentions': False, 'mentions_everyone': False}
FETCH_LIMIT = 25


async def discord_names(bot, guild_id: int, ids) -> dict[str, str]:
    """Name text for each Discord ID: server name, else account name marked as left."""
    names, missing = {}, []
    for uid in ids:
        member = bot.cache.get_member(guild_id, int(uid))
        if member is not None and member.display_name:
            names[uid] = member.display_name
            continue
        user = bot.cache.get_user(int(uid))
        if user is not None:
            names[uid] = f'{user.global_name or user.username} (not in server)'
        else:
            missing.append(uid)

    async def fetch(uid):
        try:
            user = await bot.rest.fetch_user(int(uid))
        except hikari.HTTPError:
            return
        names[uid] = f'{user.global_name or user.username} (not in server)'

    await asyncio.gather(*(fetch(uid) for uid in missing[:FETCH_LIMIT]))
    return names


@loader.command(guilds=[WARRIORS_UNITED_GUILD_ID])
class Lineup(lightbulb.SlashCommand, name='lineup',
             description='War lineup in map order, with linked Discord members',
             contexts=[hikari.ApplicationContextType.GUILD],
             integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL]):
    clan = lightbulb.string('clan', 'Clan', autocomplete=clan_choices)
    war = lightbulb.integer('war', 'War to show', default=0, choices=[
        lightbulb.Choice('Current war', 0), lightbulb.Choice('Previous war', 1),
        lightbulb.Choice('Two wars ago', 2)])
    kind = lightbulb.string('type', 'War type', default='any', choices=[
        lightbulb.Choice('CWL and regular', 'any'), lightbulb.Choice('CWL only', 'cwl'),
        lightbulb.Choice('Regular only', 'regular')])

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     bot: hikari.GatewayBot = lightbulb.di.INJECTED):
        await ctx.defer()
        if not await authorized(ctx, mongo):
            await ctx.interaction.delete_initial_response()
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        clan_tag = tag(str(self.clan).rsplit('|', 1)[-1].strip())
        lineups = await war_lineup.load_lineups(
            mongo.strike_war_snapshots, WARRIORS_UNITED_GUILD_ID, self.kind,
            clan_tag=clan_tag, index=self.war)
        if not lineups:
            await ctx.respond('No stored war found for this clan.', **NO_MENTIONS)
            return
        owners, complete = await war_lineup.owners_for(war_lineup.player_tags(lineups))
        names = await discord_names(bot, WARRIORS_UNITED_GUILD_ID, war_lineup.discord_ids(owners))
        messages = war_lineup.chunk(war_lineup.lineup_blocks(lineups, owners, names))
        if not complete:
            messages[0] = 'Some link sources are unavailable. Links may be missing.\n\n' + messages[0]
        for text in messages:
            await ctx.respond(components=[Container(accent_color=WU_GOLD, components=[Text(content=text)])],
                              **NO_MENTIONS)
