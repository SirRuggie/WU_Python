# extensions/commands/fwa/war_plans.py
"""
FWA War Plans command for generating war strategy messages.
Handles Win, Lose, Blacklisted, and Mismatch war scenarios.
"""

import hikari
import lightbulb
from utils.command_scope import refuse_outside_server
import coc

from extensions.commands.fwa import loader, fwa
from extensions import fwa_war_plan_delivery  # Register persistent actions at startup.
from extensions.autocomplete import fwa_clans, war_plan_opponents

from utils.mongo import MongoClient
from utils.constants import MAX_OPPONENT_NAME_LENGTH, FWA_REP_ROLE_ID
from utils.fwa_points_parser import sanitize_tag
from .message_templates import sanitize_opponent_name
from utils import fwa_war_content
from utils.fwa_war_plan_store import WarPlanStore, capture_binding



# Configuration
FWA_WAR_PLANS_CONFIG = {
    "fwa_clan_rep_role_id": FWA_REP_ROLE_ID,
    "max_opponent_name_length": MAX_OPPONENT_NAME_LENGTH,
}

# Compatibility import for existing callers; the posting service owns this path.
from utils.fwa_war_plan_service import (
    BLACKLIST_UNREADABLE_NOTE,
    add_war_opponent_to_blacklist as _add_war_opponent_to_blacklist,
)


@fwa.register()
class WarPlans(
    lightbulb.SlashCommand,
    name="war-plans",
    description="Generate war strategy messages for different war outcomes"
):
    clan_name = lightbulb.string(
        "clan",
        "Select the FWA clan",
        autocomplete=fwa_clans  # Use the imported function directly
    )

    war_result = lightbulb.string(
        "result",
        "Select the war outcome type",
        choices=[
            lightbulb.Choice(name="Win", value="win"),
            lightbulb.Choice(name="Lose", value="lose"),
            lightbulb.Choice(name="Blacklisted", value="blacklisted"),
            lightbulb.Choice(name="Mismatch", value="mismatch")
        ]
    )

    opponent = lightbulb.string(
        "opponent",
        "Enter the opponent clan name",
        max_length=FWA_WAR_PLANS_CONFIG["max_opponent_name_length"],
        autocomplete=war_plan_opponents  # Suggest current opponents; free text still allowed
    )

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(
            self,
            ctx: lightbulb.Context,
            mongo: MongoClient = lightbulb.di.INJECTED,
            coc_client: coc.Client = lightbulb.di.INJECTED,
    ) -> None:
        if await refuse_outside_server(ctx):
            return
        await ctx.defer(ephemeral=True)

        from extensions.fwa_war_plan_delivery import service, repeat_guard, receipt_display
        from utils.component_state import insert_state
        from datetime import timedelta
        import uuid

        if not ctx.member or FWA_WAR_PLANS_CONFIG["fwa_clan_rep_role_id"] not in ctx.member.role_ids:
            await ctx.respond("You need the FWA Clan Rep role.", ephemeral=True)
            return
        try:
            raw = await resolve_clan(mongo, self.clan_name)
            opponent = sanitize_opponent_name(self.opponent)
            binding = await capture_binding(coc_client, raw['tag'], opponent)
            latest = await WarPlanStore(mongo).latest(ctx.interaction.guild_id, binding)
            if latest:
                latest = await receipt_display(ctx.client.rest, ctx.interaction.guild_id, latest)
                token = uuid.uuid4().hex
                await insert_state(mongo, {'_id': token, 'guild_id': int(ctx.interaction.guild_id),
                    'user_id': int(ctx.user.id), 'clan': raw['tag'], 'opponent': opponent,
                    'outcome': self.war_result, 'binding': binding,
                    'receipt_id': int(latest['message_id'])}, ttl=timedelta(minutes=30))
                await ctx.respond(components=repeat_guard(latest, token), ephemeral=True,
                                  user_mentions=False, role_mentions=False, mentions_everyone=False)
                return
            result = await service(mongo, coc_client, ctx.client.rest, ctx.interaction.guild_id).post(
                guild=ctx.interaction.guild_id, clan=raw, opponent=opponent, outcome=self.war_result,
                actor=ctx.user.id, actor_name=ctx.member.display_name, expected=binding,
                operation_id=str(ctx.interaction.id))
            await ctx.respond(content=result.copy or 'A plan is already posted. Open the command again.',
                ephemeral=True, user_mentions=False, role_mentions=False, mentions_everyone=False)
        except Exception:
            await ctx.respond('Could not post this plan. Check the current war and channel access.',
                ephemeral=True, user_mentions=False, role_mentions=False, mentions_everyone=False)


async def resolve_clan(mongo, selection):
    parts = str(selection).split('|')
    query = {'tag': parts[1]} if len(parts) >= 3 else {'name': str(selection).strip(), 'type': 'FWA'}
    raw = await mongo.clans.find_one(query)
    if not raw or raw.get('type') != 'FWA':
        raise ValueError('Select an FWA clan.')
    return raw


@fwa.register()
class WarCopy(lightbulb.SlashCommand, name='war-copy', description='Get private war-plan copy text'):
    clan_name = lightbulb.string('clan', 'Select the FWA clan', autocomplete=fwa_clans)
    war_result = lightbulb.string('result', 'Select an outcome override', default=None,
        choices=[lightbulb.Choice(name=v.title(), value=v) for v in fwa_war_content.VARIANTS])

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED):
        if await refuse_outside_server(ctx):
            return
        from extensions.fwa_war_plan_delivery import buttons, container, current, text
        from utils.fwa_war_plan_auto import war_token
        await ctx.defer(ephemeral=True)
        if not ctx.member or FWA_WAR_PLANS_CONFIG['fwa_clan_rep_role_id'] not in ctx.member.role_ids:
            await ctx.respond('You need the FWA Clan Rep role.', ephemeral=True)
            return
        try:
            raw = await resolve_clan(mongo, self.clan_name)
            raw, binding, _ = await current(mongo, coc_client, raw['tag'])
            receipt = await WarPlanStore(mongo).latest(ctx.interaction.guild_id, binding)
            outcome = self.war_result or (receipt or {}).get('outcome')
            if not outcome:
                payload = f"{sanitize_tag(raw['tag'])}|{war_token(binding)}"
                await ctx.respond(components=container(text('No plan saved for this war yet.'),
                    buttons('fwa_plan_copy', payload)), ephemeral=True,
                    user_mentions=False, role_mentions=False, mentions_everyone=False)
                return
            template = await fwa_war_content.load_template(mongo, int(ctx.interaction.guild_id), outcome)
            _, copy = fwa_war_content.render_template(template, opponent=binding['opponent_name'],
                author=ctx.member.display_name, clan_role_id=raw.get('role_id', 0),
                fwa_rep_role_id=FWA_WAR_PLANS_CONFIG['fwa_clan_rep_role_id'])
            await ctx.respond(content=copy, ephemeral=True, user_mentions=False,
                              role_mentions=False, mentions_everyone=False)
        except Exception:
            await ctx.respond('Current war data not available.', ephemeral=True)


loader.command(fwa)
