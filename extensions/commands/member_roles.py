"""Private, read-only member roles card and restart-safe component handlers."""

from __future__ import annotations

import logging
from collections.abc import Mapping

import coc
import hikari
import lightbulb
from hikari.impl import (
    ContainerComponentBuilder as Container,
    InteractiveButtonBuilder as Button,
    LinkButtonBuilder as Link,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    MessageActionRowBuilder as ActionRow,
    SeparatorComponentBuilder as Separator,
    TextDisplayComponentBuilder as Text,
)

from extensions.commands import profile
from extensions.commands.family_links import message_components
from extensions.components import register_action
from extensions.tasks.cwl_pool_roles import configured_roles
from utils.constants import NO_MENTIONS, WARRIORS_UNITED_GUILD_ID, WU_GOLD
from utils.dashboard_access import dashboard_allowed
from utils.dashboard_urls import member_history_url, member_panel_url
from utils.info_channel_content import active_clan_role_ids
from utils.member_role_reads import role_choices, role_snapshot
from utils.mongo import MongoClient
from utils.role_permissions import member_role_ids

loader = lightbulb.Loader()
log = logging.getLogger(__name__)
GROUPS = ("Clans", "CWL", "Town Hall levels", "Server roles", "Other")
DIVIDERS = "━─═▬-"
GROUPING_NOTE = "-# Some roles could not be grouped. Select Refresh."


def _value(role, key, default=None):
    return role.get(key, default) if isinstance(role, Mapping) else getattr(role, key, default)


def grouped_roles(roles, role_ids, sources, *, guild_id=WARRIORS_UNITED_GUILD_ID):
    """Group a plain snapshot once, using the configured source precedence."""
    held = set(member_role_ids(role_ids, guild_id))
    by_id = {str(_value(role, "id")): role for role in roles}
    available = held & by_id.keys()
    groups = {}
    for name in GROUPS[:-1]:
        ids = list(dict.fromkeys(str(value) for value in sources.get(name, ())))
        groups[name] = [value for value in ids if value in available]
        available.difference_update(groups[name])
    other = sorted((by_id[value] for value in available),
                   key=lambda role: (int(_value(role, "position", 0)), int(_value(role, "id"))),
                   reverse=True)
    groups["Other"] = []
    for role in other:
        name = str(_value(role, "name", "")).strip()
        divider = (bool(name) and not int(_value(role, "permissions", 0))
                   and name[0] in DIVIDERS and name[-1] in DIVIDERS)
        if not divider:
            groups["Other"].append(str(_value(role, "id")))
    return groups


def card_buttons(user_id, viewer_is_staff=False):
    buttons = [
        Button(style=hikari.ButtonStyle.SECONDARY, custom_id=f"roles_accounts:{user_id}", label="Accounts"),
        Button(style=hikari.ButtonStyle.SECONDARY, custom_id=f"roles_card:{user_id}", label="Refresh"),
    ]
    if viewer_is_staff:
        for label, url in (("Open in dashboard", member_panel_url(user_id)),
                           ("Member history ↗", member_history_url(user_id))):
            if url:
                buttons.append(Link(label=label, url=url))
    return ActionRow(components=buttons)


def render_roles(identity, roles, groups, viewer_is_staff=False, *, in_server=True, grouping_unavailable=False):
    """Build a card from plain role and identity data, with one message text budget."""
    identity_text = profile.header_text(identity)
    count = sum(len(values) for values in groups.values()) if in_server else 0
    heading = "## Roles"
    if not in_server:
        heading += "\nNot in the server"
    elif not count:
        heading += "\nNo server roles"
    else:
        heading += f"\n{count} role{'s' if count != 1 else ''}"
    note = GROUPING_NOTE if grouping_unavailable else ""
    budget = profile.MESSAGE_TEXT_LIMIT - profile.TEXT_SAFETY_MARGIN - sum(
        profile.linked_accounts.text_units(value) for value in (identity_text, heading, note)
    )
    body = [profile.header(identity, identity_text), Separator(divider=True), Text(content=heading)]
    visible_groups = [(name, list(groups.get(name, ()))) for name in GROUPS if groups.get(name)] if in_server else []
    for index, (name, identifiers) in enumerate(visible_groups):
        title = f"### {name}"
        # Keep space for every later group heading and its explicit omission line.
        reserve = sum(profile.linked_accounts.text_units(f"### {later}\n+{len(ids)} more")
                      for later, ids in visible_groups[index + 1:])
        remaining = budget - reserve - profile.linked_accounts.text_units(title + "\n")
        mentions = [f"<@&{identifier}>" for identifier in identifiers]
        kept = []
        for offset, mention in enumerate(mentions):
            omitted = len(mentions) - offset - 1
            proposed = " ".join([*kept, mention])
            suffix = f"\n+{omitted} more" if omitted else ""
            if profile.linked_accounts.text_units(proposed + suffix) > remaining:
                break
            kept.append(mention)
        line = " ".join(kept)
        omitted = len(mentions) - len(kept)
        if omitted:
            line += ("\n" if line else "") + f"+{omitted} more"
        text = title + "\n" + line
        body.append(Text(content=text))
        budget -= profile.linked_accounts.text_units(text)
    if note:
        body.append(Text(content=note))
    body += [card_buttons(identity.user_id, viewer_is_staff),
             Media(items=[MediaItem(media="assets/Gold_Footer.png")])]
    return [Container(accent_color=WU_GOLD, components=body)]


def _guild_id(ctx):
    return getattr(ctx.interaction, "guild_id", None)


async def _reply(ctx, *, components=None, text=None, edit=False):
    try:
        kwargs = {"edit": True} if edit else {"ephemeral": True}
        if components is not None:
            await ctx.respond(components=components, **kwargs, **NO_MENTIONS)
        else:
            await ctx.respond(text, **kwargs, **NO_MENTIONS)
    except hikari.NotFoundError:
        log.warning("Member roles interaction expired")


async def show_roles(ctx, user_id, mongo, bot, *, edit=False, user=None):
    if _guild_id(ctx) != WARRIORS_UNITED_GUILD_ID:
        await _reply(ctx, text="Use this in Warriors United.")
        return
    try:
        by_id, target = await role_snapshot(bot.rest, WARRIORS_UNITED_GUILD_ID, user_id)
    except Exception:
        log.warning("Member roles Discord snapshot unavailable")
        cards = message_components("Discord did not answer. Select Refresh.", error=True,
                                   title="Roles", buttons=card_buttons(user_id))
        await _reply(ctx, components=cards, edit=edit)
        return
    identity = (profile.identity_from(target) if target is not None
                else await profile.resolve_identity(bot, user_id, WARRIORS_UNITED_GUILD_ID, user))
    viewer = getattr(ctx.interaction, "member", None)
    staff = False
    if viewer is not None:
        try:
            staff = await dashboard_allowed(
                {"user_id": str(ctx.user.id), "role_ids": viewer.role_ids}, "roles", mongo)
        except Exception:
            log.warning("Member roles dashboard permission unavailable")
    sources, failed = {}, False
    if target is not None:
        for kind, name in (("th", "Town Hall levels"), ("server", "Server roles")):
            try:
                rows = await role_choices(mongo, WARRIORS_UNITED_GUILD_ID, kind)
                if kind == "th":
                    rows = sorted(rows, key=lambda row: int(row["level"]), reverse=True)
                sources[name] = [str(row["role_id"]) for row in rows]
            except Exception:
                failed = True
        try:
            sources["Clans"] = await active_clan_role_ids(mongo)
        except Exception:
            failed = True
        try:
            pool = await configured_roles()
            sources["CWL"] = [pool[name] for name in ("main", "lazy") if pool[name]]
        except Exception:
            failed = True
    groups = grouped_roles(list(by_id.values()), target.role_ids if target is not None else (), sources)
    cards = render_roles(identity, list(by_id.values()), groups, staff,
                         in_server=target is not None, grouping_unavailable=failed)
    await _reply(ctx, components=cards, edit=edit)


async def show_accounts(ctx, user_id, coc_client, *, user=None):
    if _guild_id(ctx) != WARRIORS_UNITED_GUILD_ID:
        await _reply(ctx, text="Use this in Warriors United.")
        return
    identity = await profile.resolve_identity(ctx.interaction.app, user_id, WARRIORS_UNITED_GUILD_ID, user)
    data = await profile.load_profile_accounts(coc_client, user_id)
    await _reply(ctx, components=profile.render_profile(identity, data))


@register_action("roles_card", no_return=True, preload_state=False)
@lightbulb.di.with_di
async def refresh_roles(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                        bot: hikari.GatewayBot = lightbulb.di.INJECTED, **_kwargs):
    user_id = profile.parse_user_id(action_id)
    if user_id is None:
        await _reply(ctx, text="Run /roles again.")
        return
    await show_roles(ctx, user_id, mongo, bot, edit=True)


@register_action("roles_accounts", no_return=True, preload_state=False)
@lightbulb.di.with_di
async def roles_accounts(ctx, action_id, coc_client: coc.Client = lightbulb.di.INJECTED, **_kwargs):
    user_id = profile.parse_user_id(action_id)
    if user_id is None:
        await _reply(ctx, text="Run /roles again.")
        return
    await show_accounts(ctx, user_id, coc_client)


@loader.command
class Roles(lightbulb.SlashCommand, name="roles", description="Show a member's server roles",
            contexts=[hikari.ApplicationContextType.GUILD],
            integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL]):
    member = lightbulb.user("member", "Member to show. Leave empty for yourself", default=None)

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     bot: hikari.GatewayBot = lightbulb.di.INJECTED):
        target = self.member or ctx.user
        if _guild_id(ctx) == WARRIORS_UNITED_GUILD_ID:
            await ctx.defer(ephemeral=True)
        await show_roles(ctx, int(target.id), mongo, bot, user=target)
