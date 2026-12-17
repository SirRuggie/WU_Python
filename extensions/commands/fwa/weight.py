import lightbulb
import hikari

from extensions.commands.fwa import loader, fwa
from utils.constants import WU_GOLD, WU_GREEN, WU_RED

from hikari.impl import (
    ContainerComponentBuilder as Container,
    TextDisplayComponentBuilder as Text,
    SeparatorComponentBuilder as Separator,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
)

from utils import town_halls
from utils.mongo import MongoClient
from utils.command_scope import refuse_outside_server

def current_ranges():
    snapshot = town_halls.snapshot()
    return town_halls.weight_ranges(snapshot) if snapshot is not None else {}


def determine_town_hall(total_weight: int, ranges=None) -> tuple[int | None, str, int]:
    """
    Determine town hall level from total war weight.
    Returns: (th_level, status, color)
    Status can be: 'exact', 'below', 'above', 'between'
    """
    ranges = current_ranges() if ranges is None else ranges
    if not ranges:
        return None, "unknown", WU_RED
    levels = sorted(ranges)
    # Check configured bounds
    if total_weight < ranges[levels[0]]["min"]:
        return None, "below", WU_RED

    # Check configured maximum
    if total_weight > ranges[levels[-1]]["max"]:
        return None, "above", WU_RED

    # Find exact match
    for th_level, range_data in ranges.items():
        if range_data["min"] <= total_weight <= range_data["max"]:
            return th_level, "exact", WU_GREEN

    # Find between ranges
    for th_level in levels:
        if total_weight < ranges[th_level]["min"]:
            return levels[levels.index(th_level) - 1], "between", WU_GOLD

    return None, "unknown", WU_RED


def get_th_emoji(th_level, config=None, available=()):
    return (town_halls.emoji_markup(config, th_level) if config is not None
            else town_halls.town_hall_emoji(th_level))


def calculate_position_in_range(weight: int, th_level: int, ranges=None) -> int:
    """Calculate percentage position within TH range."""
    ranges = current_ranges() if ranges is None else ranges
    if th_level not in ranges:
        return 0

    range_data = ranges[th_level]
    range_size = range_data["max"] - range_data["min"]
    position = weight - range_data["min"]
    return int((position / range_size) * 100)


def format_weight_reference_guide(current_weight: int, current_th: int | None, config=None, available=()) -> str:
    """Format the complete weight reference guide."""
    config = config if config is not None else town_halls.snapshot()
    lines = []
    if config is None:
        return ""

    for th_level, range_data in sorted(town_halls.weight_ranges(config).items(), reverse=True):
        emoji = get_th_emoji(th_level, config, available)
        display = range_data["display"]

        # Highlight current TH level
        if th_level == current_th:
            lines.append(f"{emoji} **{display} (TH{th_level})** ← You are here")
        else:
            lines.append(f"{emoji} {display} (TH{th_level})")

    return "\n".join(lines)


def get_upgrade_info(weight: int, th_level: int | None, ranges=None) -> str:
    """Get information about upgrading to next TH level."""
    ranges = current_ranges() if ranges is None else ranges
    if not ranges or th_level is None or th_level >= max(ranges):
        return ""

    next_th = min(th for th in ranges if th > th_level)
    if next_th in ranges:
        next_min = ranges[next_th]["min"]
        weight_needed = next_min - weight
        if weight_needed > 0:
            return f"• {weight_needed:,} weight away from TH{next_th} range"

    return ""


async def load_weight_config(mongo, guild_id):
    config = await town_halls.load(mongo, guild_id)
    if config is None:
        raise town_halls.TownHallsMissing(town_halls.MISSING_MESSAGE)
    return config


def assess_weight(loot: int, ranges) -> tuple[int, int | None, str, int]:
    """Return (total weight, Town Hall, status, accent colour) for one storage value."""
    total_weight = loot * 5
    th_level, status, color = determine_town_hall(total_weight, ranges)
    return total_weight, th_level, status, color


def build_weight_panel(loot: int, config, available=(), saved_for: str | None = None) -> list:
    """The public calculator panel. ``saved_for`` is pre-escaped "Name #TAG" text."""
    ranges = town_halls.weight_ranges(config)
    lowest, highest = min(ranges), max(ranges)

    # Calculate total weight (multiply by 5) and determine town hall and status
    total_weight, th_level, status, color = assess_weight(loot, ranges)

    # Build status message
    if status == "below":
        status_msg = f"⚠️ **Below TH{lowest} range**\nThis weight is lower than the configured minimum ({ranges[lowest]['min']:,})."
    elif status == "above":
        status_msg = f"⚠️ **Above TH{highest} range**\nThis weight exceeds the maximum configured range."
    elif status == "between":
        if th_level and th_level < highest:
            next_th = min(th for th in ranges if th > th_level)
            status_msg = f"📊 **Between TH{th_level} and TH{next_th}**"
        else:
            status_msg = "📊 **In transition range**"
    else:  # exact
        status_msg = f"✅ **Town Hall {th_level} Confirmed**"
        if th_level in ranges:
            range_data = ranges[th_level]
            status_msg += f"\nWeight Range: {range_data['min']:,} - {range_data['max']:,}"
    if saved_for:
        status_msg += f"\n💾 Saved for {saved_for}"

    # Build additional info_hub
    additional_info = []

    # Add upgrade info_hub if applicable
    if th_level and status == "exact":
        upgrade_info = get_upgrade_info(total_weight, th_level, ranges)
        if upgrade_info:
            additional_info.append(upgrade_info)

        # Add position in range
        position = calculate_position_in_range(total_weight, th_level, ranges)
        additional_info.append(f"• {position}% through TH{th_level} weight range")

    # Add FWA suitability with separator
    if total_weight >= 56000:  # Only show FWA info for TH9+
        additional_info.append("")  # Add empty line for separator
        if total_weight < 115000:
            additional_info.append("❌ **This war weight is too low for FWA wars.**")
            additional_info.append("**The minimum weight is 115,000.**")
            additional_info.append("**We recommend a Flexible Fun clan.**")
        else:
            additional_info.append("✅ **Suitable weight for FWA clan wars**")

    # Build the response components
    components = [
        Container(
            accent_color=color,
            components=[
                Text(content="## ⚖️ **FWA War Weight Calculator**"),
                Separator(divider=True),
                Text(content=(
                    f"**Storage Weight:** {loot:,}\n"
                    f"**Total War Weight:** {loot:,} × 5 = {get_th_emoji(th_level, config, available)} **{total_weight:,}**\n\n"
                    f"{status_msg}"
                )),
            ]
        ),
        Container(
            accent_color=WU_GOLD,
            components=[
                Text(content=f"### 📊 **War Weight Reference Guide (TH{config['lowest_fwa_town_hall']}–TH{highest})**"),
                Text(content=format_weight_reference_guide(total_weight, th_level, config, available)),
            ]
        )
    ]

    # Add additional info container if we have any
    if additional_info:
        # Build components for additional info
        additional_components = [Text(content="### 📈 **Additional Information**")]

        # Process additional info items
        for info in additional_info:
            if info == "":  # Empty string indicates separator
                additional_components.append(Separator(divider=True))
            else:
                additional_components.append(Text(content=info))

        additional_components.append(Media(items=[MediaItem(media="assets/Gold_Footer.png")]))

        components.append(
            Container(
                accent_color=WU_GOLD,
                components=additional_components
            )
        )
    else:
        # Add footer to last container
        components[-1].components.append(
            Media(items=[MediaItem(media="assets/Gold_Footer.png")])
        )
    return components


@fwa.register()
class WeightCommand(
    lightbulb.SlashCommand,
    name="weight",
    description="Calculate war weight from storage value (automatically multiplies by 5)",
):
    weight = lightbulb.integer(
        "storage-weight",
        "Single storage weight value (will be multiplied by 5)",
        min_value=1,
        max_value=100000
    )
    user = lightbulb.user(
        "user",
        "Discord user to save this weight for (optional)",
        default=None,
    )

    @lightbulb.invoke
    async def invoke(self, ctx: lightbulb.Context, bot: hikari.GatewayBot = lightbulb.di.INJECTED, mongo: MongoClient = lightbulb.di.INJECTED) -> None:
        if await refuse_outside_server(ctx):
            return
        await ctx.defer(ephemeral=True)

        try:
            config = await load_weight_config(mongo, ctx.guild_id)
        except town_halls.TownHallsMissing:
            await ctx.respond(town_halls.MISSING_MESSAGE, ephemeral=True)
            return
        available = ()

        if self.user is not None:
            from extensions.commands.fwa.weight_save import start_save_flow

            # The save question replaces the immediate post; the panel posts once, after the choice.
            await start_save_flow(ctx, bot, mongo, self.weight, self.user, config, available)
            return

        # Send to channel without replying
        await bot.rest.create_message(
            channel=ctx.channel_id,
            components=build_weight_panel(self.weight, config, available)
        )

        # Delete the ephemeral "thinking" message
        await ctx.interaction.delete_initial_response()


loader.command(fwa)