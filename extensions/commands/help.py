"""Trustworthy, navigable Components V2 command guide."""

import hikari
import lightbulb

from hikari.impl import (
    ContainerComponentBuilder as Container,
    InteractiveButtonBuilder as Button,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    MessageActionRowBuilder as ActionRow,
    SelectOptionBuilder as SelectOption,
    SeparatorComponentBuilder as Separator,
    TextDisplayComponentBuilder as Text,
    TextSelectMenuBuilder as TextSelectMenu,
)

from extensions.commands.help_catalog import HELP_CATEGORIES
from extensions.components import register_action
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD
from utils.startup import tickets_guild_id


loader = lightbulb.Loader()


def _visible_categories(guild_id: int | None) -> dict:
    """Filter the global command guide to commands registered in this guild."""
    categories = HELP_CATEGORIES.copy()
    if guild_id != tickets_guild_id():
        categories.pop("tickets_v2")
    if guild_id != WARRIORS_UNITED_GUILD_ID:
        management = categories["manage"]
        categories["manage"] = {
            **management,
            "commands": [
                entry for entry in management["commands"] if entry[0] != "/members"
            ],
        }
    return categories


def _category_select(
        categories: dict, selected_category: str | None = None
) -> ActionRow:
    options = [
        SelectOption(
            label=f"{category['name']} ({len(category['commands'])})",
            value=category_id,
            description=category["description"],
            emoji=category["emoji"],
            is_default=category_id == selected_category,
        )
        for category_id, category in categories.items()
    ]
    return ActionRow(
        components=[
            TextSelectMenu(
                custom_id="help_category_select:menu",
                placeholder="Select a command category...",
                max_values=1,
                options=options,
            )
        ]
    )


async def create_help_view(guild_id: int | None = None) -> list:
    categories = _visible_categories(guild_id)
    total_commands = sum(
        len(category["commands"])
        for category in categories.values()
    )
    category_lines = "\n".join(
        f"{category['emoji']} **{category['name']}** — {category['description']}"
        for category in categories.values()
    )

    return [
        Container(
            accent_color=WU_GOLD,
            components=[
                Text(content="# 🧭 Warriors United Command Guide"),
                Text(content=(
                    f"Find **{total_commands} slash commands** by task. Select a category below. "
                    "Discord shows the options of each command when you select it."
                )),
                Separator(divider=True),
                Text(content=category_lines),
                Separator(divider=True),
                _category_select(categories),
                Text(content=(
                    "-# Fast starts: `/manage section:Roles` for member roles • `/recruit` for onboarding "
                    "• `/tickets` for tickets • `/fwa` for FWA tools "
                    "• `/profile` for linked players • `/todo` for outstanding work"
                )),
                Media(items=[MediaItem(media="assets/Gold_Footer.png")]),
            ],
        )
    ]


async def create_category_view(category_id: str, guild_id: int | None = None) -> list:
    categories = _visible_categories(guild_id)
    category = categories.get(category_id)
    if category is None:
        return await create_help_view(guild_id)

    command_text = "\n\n".join(
        f"**{command}**\n{description}"
        for command, description in category["commands"]
    )
    components = [
        Text(content=f"# {category['emoji']} {category['name']}"),
        Text(content=category["description"]),
        Separator(divider=True),
        Text(content=command_text),
    ]

    notes = category.get("notes", [])
    if notes:
        components.extend([
            Separator(divider=True),
            Text(content="\n".join(f"• {note}" for note in notes)),
        ])

    components.extend([
        Separator(divider=True),
        _category_select(categories, category_id),
        ActionRow(
            components=[
                Button(
                    style=hikari.ButtonStyle.SECONDARY,
                    custom_id="help_back:main",
                    label="All Categories",
                    emoji="⬅️",
                )
            ]
        ),
        Media(items=[MediaItem(media="assets/Gold_Footer.png")]),
    ])
    return [Container(accent_color=WU_GOLD, components=components)]


@loader.command
class HelpCommand(
    lightbulb.SlashCommand,
    name="help",
    description="Browse every bot command by category",
):
    @lightbulb.invoke
    async def invoke(self, ctx: lightbulb.Context) -> None:
        await ctx.respond(components=await create_help_view(ctx.guild_id), ephemeral=True)


@register_action("help_category_select", ephemeral=True)
async def on_category_select(
        ctx: lightbulb.components.MenuContext,
        action_id: str,
        **kwargs,
):
    """Switch directly to the selected help category."""
    return await create_category_view(ctx.interaction.values[0], ctx.interaction.guild_id)


@register_action("help_back", ephemeral=True)
async def on_help_back(
        ctx: lightbulb.components.MenuContext,
        action_id: str,
        **kwargs,
):
    """Return to the category overview."""
    return await create_help_view(ctx.interaction.guild_id)


@register_action("help_refresh", ephemeral=True)
async def on_legacy_help_refresh(
        ctx: lightbulb.components.MenuContext,
        action_id: str,
        **kwargs,
):
    """Keep Refresh buttons on already-rendered help panels working."""
    return await create_help_view(ctx.interaction.guild_id)
