"""Private entry point for Warriors United management workspaces."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
import uuid

import hikari
import lightbulb

from extensions.components import register_action
from utils.component_state import get_state, insert_state
from utils.constants import WU_GOLD, WU_RED, FWA_REP_ROLE_ID as FWA_CLAN_REP_ROLE_ID
from utils.mongo import MongoClient
from utils.manage_ui import breadcrumb, button_emoji


loader = lightbulb.Loader()
TTL = timedelta(minutes=30)
NO_MENTIONS = {"user_mentions": False, "role_mentions": False, "mentions_everyone": False}
FWA_REP_ROLE_ID = 993015846442127420
DESTINATIONS = (
    ("Roles", "roles", "Add or remove roles and see who has each role"),
    ("Recruit Gauntlet", "recruit", "Edit onboarding messages and choose where to post them"),
    ("Recruitment Staff Thread", "recruitment_staff_thread", "Edit Main and FWA staff-thread notices and talking points"),
    ("Recruitment Questions", "recruitment_questions", "Edit reusable questions, explanations, and quick prompts"),
    ("Ticket Settings", "ticket_settings", "Configure Main/FWA channels, staff roles, panels, and inactivity timing"),
    ("Ticket Testing", "ticket_testing", "Open an isolated test window or use your tester access"),
    ("FWA", "fwa", "Bases, war messages, blacklist, points, and sync reminders"),
    ("CWL", "cwl", "Edit announcements and manage scheduled delivery"),
    ("CWL Return Pings", "cwl_rosters", "Save clan members and send return pings after CWL"),
)
SECTION_CHOICES = (
    lightbulb.Choice("Server", "server"),
    lightbulb.Choice("Roles", "roles"),
    lightbulb.Choice("Recruit Gauntlet", "recruit-gauntlet"),
    lightbulb.Choice("Recruitment Staff Thread", "recruitment-staff-thread"),
    lightbulb.Choice("Recruitment Questions", "recruitment-questions"),
    lightbulb.Choice("Ticket Settings", "ticket-settings"),
    lightbulb.Choice("Ticket Testing", "ticket-testing"),
    lightbulb.Choice("FWA", "fwa"),
    lightbulb.Choice("CWL", "cwl"),
    lightbulb.Choice("CWL Return Pings", "cwl-rosters"),
)
SECTION_DESTINATION = {
    "roles": "roles",
    "recruit-gauntlet": "recruit",
    "recruitment-questions": "recruitment_questions",
    "recruitment-staff-thread": "recruitment_staff_thread",
    "ticket-settings": "ticket_settings",
    "ticket-testing": "ticket_testing",
    "fwa": "fwa",
    "fwa-war-messages": "fwa_war_messages",
    "cwl": "cwl",
    "cwl-rosters": "cwl_rosters",
}


def _user_id(ctx: Any) -> int | None:
    user = getattr(ctx, "user", None)
    return int(user.id) if user is not None else None


def _guild_id(ctx: Any) -> int | None:
    guild = getattr(getattr(ctx, "interaction", None), "guild_id", None)
    return int(guild) if guild is not None else None


def _member(ctx: Any) -> Any:
    return getattr(getattr(ctx, "interaction", None), "member", None) or getattr(ctx, "member", None)


def _allowed(ctx: Any, destination: str) -> bool:
    member = _member(ctx)
    permissions = getattr(member, "permissions", hikari.Permissions.NONE)
    admin = bool(permissions & hikari.Permissions.ADMINISTRATOR)
    if destination in {"recruitment_questions", "recruitment_staff_thread"}:
        return admin or bool(permissions & hikari.Permissions.MANAGE_GUILD)
    if destination == "recruit":
        return admin or bool(permissions & hikari.Permissions.MANAGE_GUILD)
    if destination == "fwa_war_messages":
        roles = member.get_roles() if member and hasattr(member, "get_roles") else ()
        role_ids = {int(role.id) for role in roles} | {int(role) for role in getattr(member, "role_ids", ())}
        return FWA_CLAN_REP_ROLE_ID in role_ids
    if destination == "fwa":
        return any(_allowed(ctx, section) for section in ("fwa_bases", "fwa_war_messages", "fwa_points", "fwa_sync", "fwa_blacklist"))
    if destination == "fwa_blacklist":
        return member is not None and _guild_id(ctx) is not None
    if destination in {"fwa_points", "fwa_sync", "fwa_weight"}:
        return admin
    if destination == "fwa_bases":
        roles = member.get_roles() if member and hasattr(member, "get_roles") else ()
        role_ids = {int(role.id) for role in roles} | {int(role) for role in getattr(member, "role_ids", ())}
        return FWA_REP_ROLE_ID in role_ids
    if destination in {"cwl", "cwl_rosters"}:
        return admin
    raise ValueError(f"Unknown management destination: {destination}")


async def _can_access(ctx: Any, mongo: MongoClient, destination: str) -> bool:
    if destination in {"ticket_settings", "ticket_testing"}:
        from extensions.commands.tickets import perms as ticket_perms, testing_service
        if await ticket_perms.is_target_admin(_member(ctx), mongo):
            return True
        if destination == "ticket_settings":
            return False
        window = await testing_service.active_window(testing_service.test_mongo(mongo))
        return bool(window and window.get("guild_id") == _guild_id(ctx)
            and testing_service.user_allowed(window, _user_id(ctx), getattr(_member(ctx), "role_ids", ()) or (), is_admin=False))
    if destination != "roles":
        return _allowed(ctx, destination)
    from extensions.commands.recruit import perms
    member = _member(ctx)
    if member is None:
        return False
    # Recruiter roles are configured in MongoDB; evaluate them at each entry.
    if getattr(member, "permissions", hikari.Permissions.NONE) & hikari.Permissions.ADMINISTRATOR:
        return True
    return await perms.is_recruiter(member, mongo)


async def _new_state(ctx: Any, mongo: MongoClient) -> dict:
    guild_id, user_id = _guild_id(ctx), _user_id(ctx)
    if guild_id is None or user_id is None:
        raise ValueError("Open `/manage` inside a server.")
    state = {"_id": uuid.uuid4().hex, "user_id": user_id, "guild_id": guild_id, "view": "home"}
    await insert_state(mongo, state, ttl=TTL)
    return state


async def _state(ctx: Any, mongo: MongoClient, token: str) -> tuple[dict | None, str | None]:
    state = await get_state(mongo, token)
    if not state:
        return None, "This management panel expired. Run `/manage` again."
    if state.get("view") != "home" or state.get("guild_id") != _guild_id(ctx) or state.get("user_id") != _user_id(ctx):
        return None, "Open your own `/manage` panel in this server."
    return state, None


def error(message: str) -> list:
    return [hikari.impl.ContainerComponentBuilder(
        accent_color=WU_RED,
        components=[hikari.impl.TextDisplayComponentBuilder(content=f"## Server Management\n{message}")],
    )]


async def destinations(ctx: Any, mongo: MongoClient) -> list[tuple[str, str, str]]:
    return [entry for entry in DESTINATIONS if await _can_access(ctx, mongo, entry[1])]


def _destination_section(label: str, key: str, description: str, token: str, allowed: bool) -> hikari.impl.SectionComponentBuilder:
    action = f"manage_server_roles:{token}" if key == "roles" else f"manage_{key}:{token}"
    requirements = {
        "roles": "Recruiter or Administrator access",
        "ticket_settings": "Administrator access in the ticket server",
        "ticket_testing": "An active tester invitation or ticket administrator access",
        "recruit": "Manage Server permission",
        "recruitment_questions": "Manage Server permission",
        "recruitment_staff_thread": "Manage Server permission",
        "fwa": "Access to an FWA section",
        "fwa_bases": "FWA Clan Rep role",
        "fwa_blacklist": "Server membership to view; FWA Clan Rep role to edit",
        "fwa_weight": "Administrator permission",
        "fwa_points": "Administrator permission",
        "fwa_sync": "Administrator permission",
        "fwa_war_messages": "FWA Clan Rep role",
        "cwl": "Administrator permission",
        "cwl_rosters": "Administrator permission",
    }
    button = hikari.impl.InteractiveButtonBuilder(
        style=hikari.ButtonStyle.SECONDARY,
        custom_id=action,
        label="Open" if allowed else "Locked",
        emoji=button_emoji("Open") if allowed else hikari.UNDEFINED,
        is_disabled=not allowed,
    )
    detail = description if allowed else f"{description} · Requires {requirements[key]}"
    return hikari.impl.SectionComponentBuilder(
        components=[hikari.impl.TextDisplayComponentBuilder(content=f"**{label}**\n{detail}")],
        accessory=button,
    )


async def manage_home_components(ctx: Any, mongo: MongoClient, *, token: str | None = None,
                                 notice: str | None = None) -> list:
    if token is None:
        token = (await _new_state(ctx, mongo))["_id"]
    children: list = [
        hikari.impl.TextDisplayComponentBuilder(content="## Server Management"),
        hikari.impl.TextDisplayComponentBuilder(content="Choose a workspace below. Each opens its tools and settings."),
        hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL),
    ]
    if notice:
        children.append(hikari.impl.TextDisplayComponentBuilder(content=f"-# {notice}"))
    entries = {key: (label, description) for label, key, description in DESTINATIONS}
    for index, (heading, keys) in enumerate((
        ("Recruitment", ("recruit", "recruitment_questions", "recruitment_staff_thread", "ticket_settings", "ticket_testing")),
        ("War Operations", ("fwa", "cwl", "cwl_rosters")),
        ("Server", ("roles",)),
    )):
        if index:
            children.append(hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL))
        children.append(hikari.impl.TextDisplayComponentBuilder(content=f"### {heading}"))
        for key in keys:
            label, description = entries[key]
            children.append(_destination_section(label, key, description, token, await _can_access(ctx, mongo, key)))
    children += [
        hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL),
        hikari.impl.TextDisplayComponentBuilder(content="-# Private to you · expires after 30 minutes"),
    ]
    return [hikari.impl.ContainerComponentBuilder(accent_color=WU_GOLD, components=children)]


FWA_SECTIONS = (
    ("Town Halls", "fwa_weight", "Open the dashboard page for Town Hall emojis and weights."),
    ("Town Hall bases", "fwa_bases", "Open the dashboard pages for FWA base links, images and instructions"),
    ("War Message Templates", "fwa_war_messages", "Edit win, lose, mismatch, and blacklist announcements"),
    ("Blacklist", "fwa_blacklist", "Browse blacklisted clans; FWA Clan Reps can add or remove entries"),
    ("Points Monitor", "fwa_points", "Monitor status, watched clans, and latest points results"),
    ("Sync & Reminders", "fwa_sync", "BAND sync schedules, signup channel, and reminder settings"),
)


def fwa_home_components(ctx: Any, token: str) -> list:
    children = [
        hikari.impl.TextDisplayComponentBuilder(content=breadcrumb("FWA") + "\n## FWA"),
        hikari.impl.TextDisplayComponentBuilder(content="Choose the FWA tools you want to manage."),
    ]
    for label, key, description in FWA_SECTIONS:
        children.append(hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL))
        children.append(_destination_section(label, key, description, token, _allowed(ctx, key)))
    children.extend([
        hikari.impl.SeparatorComponentBuilder(divider=True, spacing=hikari.SpacingType.SMALL),
        hikari.impl.MessageActionRowBuilder().add_interactive_button(
            hikari.ButtonStyle.SECONDARY, f"manage_home:{token}", label="Management Home", emoji=button_emoji("Management Home"),
        ),
    ])
    return [hikari.impl.ContainerComponentBuilder(accent_color=WU_GOLD, components=children)]


async def _open(ctx: Any, mongo: MongoClient, destination: str, token: str, *,
                deferred: bool) -> None:
    if destination == "roles":
        from extensions.commands import role_management
        await role_management.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "ticket_settings":
        from extensions.commands.tickets import settings
        await settings.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "ticket_testing":
        from extensions.commands.tickets import testing
        await testing.open_dashboard(ctx, mongo, deferred=deferred, return_action=f"manage_home:{token}")
    elif destination == "recruitment_staff_thread":
        from extensions.commands import recruitment_staff_thread
        await recruitment_staff_thread.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "recruitment_questions":
        from extensions.commands import recruitment_questions
        await recruitment_questions.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "recruit":
        from extensions.commands import content
        await content.open_dashboard(
            ctx, mongo, bot=getattr(ctx.interaction, "app", None),
            manage_token=token, deferred=deferred,
        )
    elif destination == "fwa":
        if not deferred:
            await ctx.defer(ephemeral=True)
        await ctx.interaction.edit_initial_response(components=fwa_home_components(ctx, token), **NO_MENTIONS)
    elif destination == "fwa_weight":
        from extensions.commands import fwa_weight_dashboard
        await fwa_weight_dashboard.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "fwa_sync":
        from extensions.commands import fwa_sync_dashboard
        await fwa_sync_dashboard.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "fwa_blacklist":
        from extensions.commands import fwa_blacklist_dashboard
        await fwa_blacklist_dashboard.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "fwa_points":
        from extensions.commands import fwa_points_dashboard
        await fwa_points_dashboard.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "fwa_bases":
        from extensions.commands.clan.dashboard import fwa_data
        if not deferred:
            await ctx.defer(ephemeral=True)
        await ctx.interaction.edit_initial_response(
            components=await fwa_data.build_fwa_management_screen(ctx, mongo, manage_token=token),
            **NO_MENTIONS,
        )
    elif destination == "fwa_war_messages":
        from extensions.commands import fwa_war_messages
        await fwa_war_messages.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    elif destination == "cwl":
        from extensions.commands import cwl_dashboard
        if not deferred:
            await ctx.defer(ephemeral=True)
        await cwl_dashboard.open_dashboard(ctx, mongo, manage_token=token)
    elif destination == "cwl_rosters":
        from extensions.commands import lazycwl_dashboard
        await lazycwl_dashboard.open_dashboard(ctx, mongo, manage_token=token, deferred=deferred)
    else:
        raise ValueError(f"Unknown management destination: {destination}")


class Manage(lightbulb.SlashCommand, name="manage", description="Open Warriors United management tools"):
    section = lightbulb.string("section", "Optional management workspace", default=None, choices=SECTION_CHOICES)
    message_link = lightbulb.string("message-link", "Existing post link", default=None)
    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: Any, mongo: MongoClient = lightbulb.di.INJECTED) -> None:
        if self.section not in {None, "server", *SECTION_DESTINATION}:
            await ctx.respond("Choose one of the available management sections.", ephemeral=True)
            return
        await ctx.defer(ephemeral=True)
        destination = "recruit" if self.message_link is not None else SECTION_DESTINATION.get(self.section)
        if destination and not await _can_access(ctx, mongo, destination):
            await ctx.interaction.edit_initial_response(content="You do not have access to that workspace.")
            return

        try:
            state = await _new_state(ctx, mongo)
        except ValueError as exc:
            await ctx.interaction.edit_initial_response(content=str(exc))
            return
        token = state["_id"]
        if self.message_link is not None:
            from extensions.commands import content
            await content.open_dashboard(
                ctx, mongo, bot=getattr(ctx.interaction, "app", None),
                message_link=self.message_link, manage_token=token, deferred=True,
            )
        elif destination is None:
            components = await manage_home_components(ctx, mongo, token=token)
            await ctx.interaction.edit_initial_response(components=components, **NO_MENTIONS)
        else:
            await _open(ctx, mongo, destination, token, deferred=True)


@register_action("manage_home", preload_state=False)
@lightbulb.di.with_di
async def home(ctx: Any, action_id: str, mongo: MongoClient = lightbulb.di.INJECTED, **_: Any) -> list:
    state, problem = await _state(ctx, mongo, action_id)
    return error(problem) if problem else await manage_home_components(ctx, mongo, token=action_id)


async def _destination_action(ctx: Any, action_id: str, mongo: MongoClient, destination: str) -> None:
    state, problem = await _state(ctx, mongo, action_id)
    if problem:
        await ctx.interaction.edit_initial_response(components=error(problem), **NO_MENTIONS)
        return
    if not await _can_access(ctx, mongo, destination):
        await ctx.interaction.edit_initial_response(
            components=error("Your access to this workspace changed. Run `/manage` to see the sections available to you."),
            **NO_MENTIONS,
        )
        return
    await _open(ctx, mongo, destination, action_id, deferred=True)


def _register_destination(name: str, destination: str):
    @register_action(name, preload_state=False, no_return=True)
    @lightbulb.di.with_di
    async def handler(ctx: Any, action_id: str, mongo: MongoClient = lightbulb.di.INJECTED, **_: Any) -> None:
        await _destination_action(ctx, action_id, mongo, destination)
    return handler


ticket_settings_destination = _register_destination("manage_ticket_settings", "ticket_settings")
ticket_testing_destination = _register_destination("manage_ticket_testing", "ticket_testing")
roles_destination = _register_destination("manage_server_roles", "roles")
recruit_destination = _register_destination("manage_recruit", "recruit")
recruitment_staff_thread_destination = _register_destination("manage_recruitment_staff_thread", "recruitment_staff_thread")
recruitment_questions_destination = _register_destination("manage_recruitment_questions", "recruitment_questions")
fwa_destination = _register_destination("manage_fwa", "fwa")
fwa_bases_destination = _register_destination("manage_fwa_bases", "fwa_bases")
fwa_blacklist_destination = _register_destination("manage_fwa_blacklist", "fwa_blacklist")
fwa_points_destination = _register_destination("manage_fwa_points", "fwa_points")
fwa_weight_destination = _register_destination("manage_fwa_weight", "fwa_weight")
fwa_sync_destination = _register_destination("manage_fwa_sync", "fwa_sync")
fwa_war_messages_destination = _register_destination("manage_fwa_war_messages", "fwa_war_messages")
cwl_destination = _register_destination("manage_cwl", "cwl")
cwl_rosters_destination = _register_destination("manage_cwl_rosters", "cwl_rosters")

loader.command(Manage)
