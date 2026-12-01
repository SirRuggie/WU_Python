"""Storage-free Discord adapters for the server's Town Hall base snapshot."""
import hikari
from hikari.impl import (
    TextSelectMenuBuilder, SelectOptionBuilder,
    MessageActionRowBuilder as ActionRow, ContainerComponentBuilder as Container,
    TextDisplayComponentBuilder as Text, MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem, LinkButtonBuilder as LinkButton,
)
from utils import town_halls
from utils.media_urls import DETAIL, optimized
from utils.constants import WARRIORS_UNITED_GUILD_ID as GUILD_ID, WU_GOLD



def base_menu(custom_id, *, empty=False):
    doc = town_halls.snapshot(GUILD_ID)
    choices = town_halls.menu_options(doc) if doc else []
    if not choices:
        if not empty:
            return None
        return TextSelectMenuBuilder(custom_id=custom_id, max_values=1,
            placeholder='No base links are set.', is_disabled=True,
            options=[SelectOptionBuilder(label='No base links are set.', value='unavailable')])
    return TextSelectMenuBuilder(
        custom_id=custom_id, max_values=1, placeholder="Select a Base...",
        options=[SelectOptionBuilder(
            label=choice['label'], value=choice['value'],
            emoji=hikari.Emoji.parse(choice['emoji']) if choice.get('emoji') else hikari.UNDEFINED,
        ) for choice in choices],
    )


def base_choice(value):
    """Recheck old menu values against linked, currently visible variants."""
    try:
        level, variant = town_halls.parse_variant_value(value)
    except ValueError:
        return None
    return base_by_variant(level, variant)


def base_by_variant(level, variant):
    """Resolve one linked, currently visible base without guessing a fallback."""
    doc = town_halls.snapshot(GUILD_ID)
    if doc is None:
        return None
    item = next((row for row in town_halls.base_variants(doc)
                 if row['level'] == level and row['variant'] == variant), None)
    if item is None:
        return None
    label = town_halls.variant_label(level, variant)
    return {
        **item, 'display_name': f'TH{level} {label}'.rstrip(),
        'friendly_name': f'Town Hall {level} {label}'.rstrip(),
        'war_image': optimized(item['war_image'], width=DETAIL) if item['war_image'] else '',
        'active_image': optimized(item['active_image'], width=DETAIL) if item['active_image'] else '',
    }


def upgrade_components(base, *, user_mention, requester_mention=None):
    first = [Text(content=f"## {base['friendly_name']}")]
    if base['war_image']:
        first.append(Media(items=[MediaItem(media=base['war_image'])]))
    first.append(ActionRow(components=[LinkButton(url=base['link'], label="Open base link")]))
    notes = base['upgrade_notes'] or "There are no upgrade notes for this Town Hall level yet.\n\nCheck again later or ask leadership."
    second = [Text(content=f"### TH{base['level']} Upgrade Notes"), Text(content=notes)]
    if base['active_image']:
        second.append(Media(items=[MediaItem(media=base['active_image'])]))
    if requester_mention is not None:
        second.append(Text(content=f"-# Requested by {requester_mention}"))
    return [Text(content=user_mention), Container(accent_color=WU_GOLD, components=first), Container(accent_color=WU_GOLD, components=second)]
