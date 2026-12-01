"""Town Hall alert claims, game-data calculation and registry base selection.

The built-in unique ``_id`` index is the permanent duplicate guard. Claims have
no expiry and are never reclaimed, including after an uncertain Discord result.
"""
from datetime import datetime, timezone
import hashlib

import coc
from hikari.impl import (
    ContainerComponentBuilder as Container,
    TextDisplayComponentBuilder as Text,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
)
from pymongo.errors import DuplicateKeyError

from utils import town_halls
from utils.constants import WU_GOLD
from utils.fwa_war_plan_service import safe
from utils.strike_store import tag
from utils.town_hall_base_views import base_by_variant, upgrade_components


def upgrade_base(town_hall):
    """A newly upgraded village can only use its unmerged registry base."""
    variant = 'non_merged' if town_hall >= town_halls.MERGED_DEFENSES_FROM else 'merged'
    return base_by_variant(town_hall, variant)


def _levels(player, field):
    if isinstance(player, dict):
        # The official API carries pets in troops; coc.Player exposes pets.
        units = player.get(field, player.get('troops', []) if field == 'pets' else [])
    else:
        units = getattr(player, field, None)
    if not isinstance(units, list):
        raise ValueError('Invalid player unit collection')
    result = {}
    for unit in units:
        value = unit if isinstance(unit, dict) else _unit_values(unit)
        if value.get('village', 'home') != 'home':
            continue
        level = value.get('level')
        if type(level) is not int or level < 0:
            raise ValueError('Invalid player unit level')
        result[value.get('name')] = level
    return result


def _unit_values(unit):
    return {'name': unit.name, 'level': unit.level,
            'village': getattr(unit, 'village', 'home')}


def remaining_upgrades(player, client, town_hall):
    """Return the percentage of unlocked home unit levels still available.

    Public coc.py orders enumerate normal units, excluding seasonal units,
    supers and equipment. Missing unlocked units contribute zero player levels.
    A Barbarian lookup verifies the requested TH is covered by this metadata.
    """
    if type(town_hall) is not int or town_hall < 1:
        return None
    if isinstance(player, dict):
        if not all(isinstance(player.get(field), list) for field in ('troops', 'spells', 'heroes')):
            return None
    elif getattr(player, 'upgrade_units_complete', False) is not True:
        return None
    try:
        sentinel = client.get_troop('Barbarian', townhall=town_hall)
        if sentinel is None:
            return None
        sentinel.get_max_level_for_townhall(town_hall)
        groups = (
            ('troops', coc.HOME_TROOP_ORDER, client.get_troop),
            ('spells', coc.SPELL_ORDER, client.get_spell),
            ('heroes', [name for name in coc.HERO_ORDER
                        if name not in ('Battle Machine', 'Battle Copter')], client.get_hero),
            ('pets', coc.PETS_ORDER, client.get_pet),
        )
        current = total = 0
        for field, names, lookup in groups:
            levels = _levels(player, field)
            for name in names:
                unit = lookup(name, townhall=town_hall)
                if unit is None:
                    return None
                try:
                    maximum = unit.get_max_level_for_townhall(town_hall)
                except ValueError:
                    # Heroes and pets raise when none of their levels unlock yet.
                    maximum = 0
                if maximum:
                    total += maximum
                    current += min(levels.get(name, 0), maximum)
        return round(max(0.0, min(100.0, 100 - current * 100 / total)), 2) if total else None
    except (AttributeError, TypeError, ValueError, RuntimeError):
        # Incomplete metadata/payload must not manufacture a precise percentage.
        return None


def build_alert(event, *, ping, remaining_percent, base):
    """Build Components V2 using the command's shared base block."""
    level = event.town_hall
    emoji = town_halls.town_hall_emoji(level)
    title = f"## {safe(event.player_name)} ({tag(event.player_tag)})"
    if emoji:
        title = f'{title} {emoji}'
    sentence = f'Town Hall upgraded to {level}'
    if remaining_percent is not None:
        sentence += f' with {remaining_percent:.2f}% remaining troop upgrades'
    header = Container(accent_color=WU_GOLD, components=[Text(content=title), Text(content=sentence + '.')])
    if base is None:
        blocks = [Text(content=ping), header,
                  Container(accent_color=WU_GOLD, components=[Text(content=f'No FWA base is set for TH{level} yet.')])]
    else:
        blocks = upgrade_components(base, user_mention=ping)
        blocks.insert(1, header)
    blocks.append(Container(accent_color=WU_GOLD, components=[
        Text(content=f'-# {safe(event.clan_name)}'),
        Media(items=[MediaItem(media='assets/Gold_Footer.png')]),
    ]))
    return blocks


class ThUpgradeAlertStore:
    """One permanent insert claim per player and new Town Hall level."""
    def __init__(self, mongo):
        self.collection = mongo.th_upgrade_alerts

    @staticmethod
    def key(event):
        if type(event.town_hall) is not int or event.town_hall < 1:
            raise ValueError('Invalid Town Hall level')
        return f'{tag(event.player_tag)}:{event.town_hall}'

    @staticmethod
    def nonce(event):
        return 't' + hashlib.sha256(ThUpgradeAlertStore.key(event).encode()).hexdigest()[:23]

    async def claim(self, event, channel_id, ping_kind):
        if type(channel_id) is not int or channel_id <= 0 or ping_kind not in ('user', 'rep_role'):
            raise ValueError('Invalid alert destination')
        now = datetime.now(timezone.utc)
        row = {'_id': self.key(event), 'state': 'claimed',
               'player_tag': tag(event.player_tag), 'town_hall': event.town_hall,
               'clan_tag': tag(event.clan_tag), 'channel_id': channel_id,
               'message_id': None, 'ping_kind': ping_kind,
               'claimed_at': now, 'updated_at': now}
        try:
            await self.collection.insert_one(row)
            return True
        except DuplicateKeyError:
            return False

    async def mark_sent(self, event, message_id):
        if not isinstance(message_id, int) or isinstance(message_id, bool) or message_id <= 0:
            raise ValueError('Invalid alert message receipt')
        return await self._finish(event, 'sent', message_id=int(message_id))

    async def mark_failed(self, event):
        """Call only for a confirmed rejection before Discord accepted a post."""
        return await self._finish(event, 'failed')

    async def _finish(self, event, state, **fields):
        now = datetime.now(timezone.utc)
        result = await self.collection.update_one(
            {'_id': self.key(event), 'state': 'claimed'},
            {'$set': {'state': state, 'updated_at': now, f'{state}_at': now, **fields}},
        )
        return result.matched_count == 1
