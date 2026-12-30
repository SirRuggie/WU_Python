"""Read-only current clan members, with bound, owned multipart sort controls."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import coc
import hikari
import lightbulb
from hikari.impl import ContainerComponentBuilder as Container
from hikari.impl import MessageActionRowBuilder as ActionRow
from hikari.impl import TextDisplayComponentBuilder as Text
from hikari.impl import SeparatorComponentBuilder as Separator

from extensions.autocomplete import clans as clan_choices
from extensions.commands.strikes import authorized, feed_weights
from extensions.components import register_action
from utils import clan_members, cwl_dashboard_state, war_lineup
from utils.clan_weights import replacement_weights
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD
from utils.mongo import MongoClient
from utils.strike_store import StrikeService, stamp, tag
from utils.player_activity_store import PlayerActivityStore
from utils.player_activity_signals import activity_membership, activity_signals
from utils.ints import strict_int

loader = lightbulb.Loader()
NO_MENTIONS = {'user_mentions': False, 'role_mentions': False, 'mentions_everyone': False}
UNAVAILABLE = 'Clan members are unavailable. Try again.'
STAFF_ONLY = 'Staff access required.'
RERUN = 'Run /members again.'
LINK_WARNING = 'Some link sources are unavailable. Links may be missing.'
WEIGHT_WARNING = 'Weights are unavailable. Weight sort may be incomplete.'
ACTIVITY_WARNING = 'Activity is unavailable. Try again later.'
READ_TIMEOUT = 8
MAX_PANELS = 256
PANEL_SECONDS = 60 * 60
SNAPSHOT_TIMEOUT = 20
SAVED_WEIGHT_SECONDS = 5 * 60
MAX_WEIGHT_SOURCES = 32


@dataclass
class SavedWeights:
    source: object
    rows: dict
    expires_at: float


_saved_weights: OrderedDict[tuple[int, int], SavedWeights] = OrderedDict()
_saved_reads: dict[tuple[int, int], tuple[object, asyncio.Task]] = {}


async def saved_weights(mongo, guild_id):
    """Coalesce one bounded snapshot read per source/guild; retain rows only."""
    key = (id(mongo), int(guild_id))
    now = time.monotonic()
    for cached_key, entry in list(_saved_weights.items()):
        if entry.expires_at <= now:
            _saved_weights.pop(cached_key, None)
    cached = _saved_weights.get(key)
    if cached is not None and cached.source is mongo:
        _saved_weights.move_to_end(key)
        return cached.rows
    pending = _saved_reads.get(key)
    if pending is None:
        if len(_saved_reads) >= MAX_WEIGHT_SOURCES:
            raise RuntimeError('Saved weight reads are busy')

        async def read():
            try:
                rows = await asyncio.wait_for(
                    cwl_dashboard_state.read_saved_weights(mongo, guild_id), SNAPSHOT_TIMEOUT,
                )
                # Retain only decoded weight values, never the checkpoint image
                # or in-memory SQLite connection. Saved blanks remain present.
                weights = {player: {'saved_weight': row['saved_weight']}
                           for player, row in rows.items()}
                _saved_weights[key] = SavedWeights(
                    mongo, weights, time.monotonic() + SAVED_WEIGHT_SECONDS,
                )
                _saved_weights.move_to_end(key)
                while len(_saved_weights) > MAX_WEIGHT_SOURCES:
                    _saved_weights.popitem(last=False)
                return weights
            finally:
                current = _saved_reads.get(key)
                if current is not None and current[1] is asyncio.current_task():
                    _saved_reads.pop(key, None)

        task = asyncio.create_task(read(), name='members-saved-weights')
        _saved_reads[key] = (mongo, task)

        def consume_failure(done):
            # A canceled command can leave the shared read with no waiters.
            # Consume its terminal failure without changing cache semantics.
            if not done.cancelled():
                done.exception()

        task.add_done_callback(consume_failure)
    else:
        task = pending[1]
    # One canceled caller must not cancel another command's snapshot read.
    return await asyncio.shield(task)


@dataclass
class Panel:
    guild_id: int
    channel_id: int
    clan_tag: str
    message_ids: list[int]
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    updated_at: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sort: str = 'th'
    first_part: str | clan_members.RolePart | None = None
    valid: bool = True


# Ownership receipts, displayed first-part text and locks expire together.
# Every editable message ID comes from this process's successful sends.
_panels: OrderedDict[int, Panel] = OrderedDict()


def _controls(panel: Panel, sort: str) -> ActionRow:
    row = ActionRow()
    menu = row.add_text_menu('members_sort:' + panel.token, min_values=1, max_values=1)
    for key, label in clan_members.SORT_LABELS.items():
        menu.add_option('Sort by ' + label, key, is_default=key == sort)
    return row


def components(text: str | clan_members.RolePart, *, panel: Panel | None = None, sort='th'):
    if isinstance(text, clan_members.RolePart):
        children = [Text(content=text.header)] if text.header else []
        if panel is not None:
            children.append(_controls(panel, sort))
        for index, group in enumerate(text.groups):
            if index:
                children.append(Separator(divider=True))
            children.append(Text(content=group))
        return [Container(accent_color=WU_GOLD, components=children)]
    head, body = text, ''
    if panel is not None and text.startswith('## '):
        lines = text.split('\n')
        boundary = 3
        while boundary < len(lines) and lines[boundary] in (LINK_WARNING, WEIGHT_WARNING, ACTIVITY_WARNING):
            boundary += 1
        head, body = '\n'.join(lines[:boundary]), '\n'.join(lines[boundary:])
    children = [Text(content=head)]
    if panel is not None:
        children.append(_controls(panel, sort))
        if body:
            children.append(Text(content=body))
    return [Container(accent_color=WU_GOLD, components=children)]


def _first_payload(text: str | clan_members.RolePart, panel: Panel, sort):
    return {'components': components(text, panel=panel, sort=sort), **NO_MENTIONS}


async def discord_names(bot, guild_id, ids):
    """Resolve guild membership before reporting a linked account as departed."""
    names, missing = {}, []
    for uid in ids:
        member = bot.cache.get_member(guild_id, int(uid))
        if member is not None:
            names[uid] = clan_members.DiscordProfile(member.display_name)
        else:
            missing.append(uid)
    slots = asyncio.Semaphore(4)

    async def fetch(uid):
        async with slots:
            try:
                member = await bot.rest.fetch_member(guild_id, int(uid))
            except hikari.NotFoundError as error:
                if error.code == 10007:
                    names[uid] = clan_members.DiscordProfile(None, in_server=False)
            except hikari.HTTPError:
                return
            else:
                names[uid] = clan_members.DiscordProfile(member.display_name)

    await asyncio.gather(*(fetch(uid) for uid in missing[:25]))
    return names


async def member_activity(mongo, tags, sort, *, now=None, clan_tag=None):
    """Use the Strikes signal rules with narrow fresh owner reads."""
    if sort not in ('last_seen', 'missed_wars'):
        return {}, False
    now = now or datetime.now(timezone.utc)
    activity_store = PlayerActivityStore(mongo)
    try:
        rows = await asyncio.wait_for(
            activity_store.for_clan_members(tags, wars=sort == 'missed_wars'), READ_TIMEOUT,
        )
        by_tag = {row['tag']: row for row in rows
                  if isinstance(row, dict) and row.get('tag') in tags}
        records = []
        memberships = {}
        active_clans = {clan_tag} if clan_tag else set()
        tracking_fresh = True
        if sort == 'last_seen':
            updated = await asyncio.wait_for(activity_store.latest_tracking_update(), READ_TIMEOUT)
            tracking_fresh = bool(updated and now - timedelta(hours=36) <= stamp(updated)
                                  <= now + timedelta(minutes=5))
            candidates = []
            for player, row in by_tag.items():
                if not row.get('last_seen_at'):
                    continue
                try:
                    stamp(row['last_seen_at'])
                except (ValueError, TypeError, AttributeError, OverflowError):
                    continue
                candidates.append(player)
            if tracking_fresh and clan_tag and candidates:
                active_clans = set()
                ledger = StrikeService(mongo)
                receipts = await asyncio.wait_for(
                    ledger.activity_memberships_for(WARRIORS_UNITED_GUILD_ID, candidates), READ_TIMEOUT,
                )
                memberships = {row['player_tag']: row for row in receipts
                               if isinstance(row, dict) and row.get('player_tag') in candidates}
                clan_tags = {value for player in candidates for value in (
                    by_tag.get(player, {}).get('current_clan_tag'),
                    memberships.get(player, {}).get('current_clan_tag'),
                ) if isinstance(value, str) and value}
                if clan_tags:
                    active_clans.update(await asyncio.wait_for(
                        ledger.activity_clans_for(clan_tags), READ_TIMEOUT,
                    ))
        else:
            records = await asyncio.wait_for(
                StrikeService(mongo).activity_observations_for(
                    WARRIORS_UNITED_GUILD_ID, tags, now=now), READ_TIMEOUT,
            )
        grouped = defaultdict(list)
        for row in records:
            grouped[row['player_tag']].append(row)
        result = {}
        for player in tags:
            row = by_tag.get(player, {})
            fields = ('last_seen_at', 'last_seen_source') if sort == 'last_seen' else ('recent_wars',)
            relevant = {key: row[key] for key in fields if key in row}
            try:
                _, left, _ = activity_membership(row, memberships.get(player, {}), active_clans)
                signals = activity_signals(
                    relevant, grouped[player], now=now,
                    tracking_fresh=tracking_fresh and not left,
                )
            except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                result[player] = {}
                continue
            if sort == 'last_seen':
                days = signals['quiet_days']
                known = strict_int(days) and days >= 0 and signals['last_seen_at']
                result[player] = {key: signals[key] for key in
                                  ('last_seen_at', 'last_seen_source', 'quiet_days')} if known else {}
            else:
                observed, missed = signals['observed_wars'], signals['no_attack_wars']
                known = (not signals['war_chain_unavailable'] and strict_int(observed) and observed > 0
                         and strict_int(missed) and 0 <= missed <= observed)
                result[player] = {'no_attack_wars': missed} if known else {}
        return result, not tracking_fresh
    except Exception:
        return {}, True


def _remember(panel: Panel):
    now = time.monotonic()
    for mid, entry in list(_panels.items()):
        if not entry.lock.locked() and now - entry.updated_at >= PANEL_SECONDS:
            _panels.pop(mid, None)
    _panels[panel.message_ids[0]] = panel
    _panels.move_to_end(panel.message_ids[0])
    while len(_panels) > MAX_PANELS:
        candidate = next((mid for mid, item in _panels.items() if not item.lock.locked()), None)
        if candidate is None:
            break
        _panels.pop(candidate, None)


async def _weights(tags, mongo, guild_id=WARRIORS_UNITED_GUILD_ID):
    saved, feed = {}, {}
    unavailable = False
    try:
        saved = await saved_weights(mongo, guild_id)
    except Exception:
        unavailable = True
    # Saved blanks are deliberate too: ask the existing public feed only for
    # unsaved tags. A successful empty response means no known feed weight,
    # whereas timeout/provider failure is explicitly disclosed as unavailable.
    unsaved = [player for player in tags if player not in saved]
    if unsaved:
        try:
            feed = await asyncio.wait_for(feed_weights(unsaved), READ_TIMEOUT)
        except Exception:
            unavailable = True
    profiles = [{'player_tag': player, 'weight': None} for player in tags]
    return replacement_weights(profiles, saved, feed), unavailable


async def load_parts(coc_client, bot, clan_tag, sort, *, mongo):
    # Official roster must succeed before any output or secondary lookup.
    clan = await asyncio.wait_for(coc_client.get_clan(clan_tag), READ_TIMEOUT)
    players = [{
        'tag': tag(player.tag), 'name': player.name, 'town_hall': player.town_hall,
        'role': getattr(player.role, 'value', player.role), 'weight': None,
    } for player in clan.members]
    if len(players) > 50:
        raise ValueError('Invalid clan member count')
    tags = [player['tag'] for player in players]

    async def links():
        try:
            return await asyncio.wait_for(war_lineup.owners_for(tags), READ_TIMEOUT)
        except Exception:
            return {}, False

    async def displayed_weights():
        if sort in ('last_seen', 'missed_wars'):
            return {}, False
        return await _weights(tags, mongo)

    (owners, complete), (weights, weights_unavailable), (activity, activity_unavailable) = await asyncio.gather(
        links(), displayed_weights(), member_activity(
            mongo, tags, sort, clan_tag=tag(getattr(clan, 'tag', clan_tag))),
    )
    try:
        names = await asyncio.wait_for(discord_names(
            bot, WARRIORS_UNITED_GUILD_ID, war_lineup.discord_ids(owners),
        ), READ_TIMEOUT)
    except Exception:
        names = {}
        complete = False
    for player in players:
        player['weight'] = weights.get(player['tag'])
        player.update(activity.get(player['tag'], {}))
    warnings = [notice for condition, notice in (
        (not complete, LINK_WARNING), (weights_unavailable, WEIGHT_WARNING),
        (activity_unavailable, ACTIVITY_WARNING),
    ) if condition]
    parts = clan_members.render_parts(clan.name, players, sort, owners, names, warnings=warnings)
    if not parts:
        raise ValueError('Clan member list is empty')
    return parts


async def show_members(ctx, mongo, bot, coc_client, clan, sort='th'):
    await ctx.defer()
    if not await authorized(ctx, mongo):
        await ctx.interaction.delete_initial_response()
        await ctx.respond(STAFF_ONLY, ephemeral=True, **NO_MENTIONS)
        return
    try:
        clan_tag = tag(str(clan).rsplit('|', 1)[-1].strip())
        if sort not in clan_members.SORT_LABELS:
            raise ValueError('Invalid sort')
        parts = await load_parts(coc_client, bot, clan_tag, sort, mongo=mongo)
    except Exception:
        await ctx.respond(UNAVAILABLE, **NO_MENTIONS)
        return
    panel = Panel(int(ctx.interaction.guild_id), int(ctx.interaction.channel_id), clan_tag, [],
                  sort=sort, first_part=parts[0])
    try:
        # Controls appear only after every part ID is known. If a send fails,
        # no sort can operate on a partially delivered list; never retry sends.
        first = await ctx.interaction.edit_initial_response(
            components=components(parts[0]), **NO_MENTIONS,
        )
        panel.message_ids.append(int(first.id))
        for part in parts[1:]:
            extra = await bot.rest.create_message(
                panel.channel_id, components=components(part),
                flags=hikari.MessageFlag.IS_COMPONENTS_V2, **NO_MENTIONS,
            )
            panel.message_ids.append(int(extra.id))
        await ctx.interaction.edit_initial_response(
            **_first_payload(parts[0], panel, sort),
        )
    except asyncio.CancelledError:
        if panel.message_ids:
            panel.valid = False
            _remember(panel)
        raise
    except (hikari.HTTPError, TimeoutError, OSError):
        if panel.message_ids:
            panel.valid = False
            _remember(panel)
        await ctx.respond(RERUN, ephemeral=True, **NO_MENTIONS)
        return
    _remember(panel)


async def sort_members(ctx, action_id, mongo, bot, coc_client):
    # Dispatcher acknowledges with DEFERRED_MESSAGE_UPDATE before this await.
    if not await authorized(ctx, mongo):
        await ctx.respond(STAFF_ONLY, ephemeral=True, **NO_MENTIONS)
        return
    message = getattr(ctx.interaction, 'message', None)
    panel = _panels.get(int(message.id)) if message is not None else None
    if (panel is None or not panel.valid or panel.guild_id != int(ctx.interaction.guild_id or 0)
            or panel.channel_id != int(ctx.interaction.channel_id)
            or time.monotonic() - panel.updated_at >= PANEL_SECONDS):
        await ctx.respond(RERUN, ephemeral=True, **NO_MENTIONS)
        return
    async with panel.lock:
        values = getattr(ctx.interaction, 'values', ())
        sort = values[0] if isinstance(values, (list, tuple)) and len(values) == 1 else None
        if (_panels.get(panel.message_ids[0]) is not panel or not panel.valid
                or time.monotonic() - panel.updated_at >= PANEL_SECONDS
                or action_id != panel.token or not isinstance(sort, str)
                or sort not in clan_members.SORT_LABELS):
            await ctx.respond(RERUN, ephemeral=True, **NO_MENTIONS)
            return
        try:
            parts = await load_parts(coc_client, bot, panel.clan_tag, sort, mongo=mongo)
        except Exception:
            # A client may display the attempted selection locally. Restore the
            # known displayed first part only after checking its owned message.
            try:
                current = await bot.rest.fetch_message(panel.channel_id, panel.message_ids[0])
                if int(current.author.id) != int(message.author.id) or panel.first_part is None:
                    raise ValueError('Message ownership changed')
                await bot.rest.edit_message(panel.channel_id, panel.message_ids[0],
                                            **_first_payload(panel.first_part, panel, panel.sort))
            except (hikari.HTTPError, TimeoutError, OSError, ValueError):
                panel.valid = False
                await ctx.respond(RERUN, ephemeral=True, **NO_MENTIONS)
                return
            await ctx.respond(UNAVAILABLE, ephemeral=True, **NO_MENTIONS)
            return
        try:
            # Preflight every owned part before touching any part. IDs are
            # trusted only from this process's send receipts, never the input.
            for mid in panel.message_ids:
                current = await bot.rest.fetch_message(panel.channel_id, mid)
                if int(current.author.id) != int(message.author.id):
                    raise ValueError('Message ownership changed')
            old_ids = list(panel.message_ids)
            for index, part in enumerate(parts):
                if index < len(old_ids):
                    if index:  # First message commits after all extras.
                        await bot.rest.edit_message(panel.channel_id, old_ids[index],
                                                    components=components(part), **NO_MENTIONS)
                else:
                    extra = await bot.rest.create_message(panel.channel_id, components=components(part),
                                                          flags=hikari.MessageFlag.IS_COMPONENTS_V2,
                                                          **NO_MENTIONS)
                    panel.message_ids.append(int(extra.id))
            for mid in old_ids[len(parts):]:
                await bot.rest.delete_message(panel.channel_id, mid)
                panel.message_ids.remove(mid)
            first_payload = _first_payload(parts[0], panel, sort)
            try:
                await ctx.interaction.edit_initial_response(**first_payload)
            except hikari.NotFoundError as exc:
                if exc.code not in (10015, 10062):
                    raise
                # Known-owned channel fallback after the interaction token dies.
                await bot.rest.edit_message(panel.channel_id, panel.message_ids[0],
                                            **first_payload)
        except asyncio.CancelledError:
            panel.valid = False
            raise
        except (hikari.HTTPError, TimeoutError, OSError, ValueError):
            # Partial Discord mutations cannot be made transactional. Disable
            # future use of this receipt and ask for a fresh command, no retry.
            panel.valid = False
            await ctx.respond(RERUN, ephemeral=True, **NO_MENTIONS)
            return
        panel.sort = sort
        panel.first_part = parts[0]
        panel.updated_at = time.monotonic()


@register_action('members_sort', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def members_sort(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                       bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                       coc_client: coc.Client = lightbulb.di.INJECTED, **_kwargs):
    await sort_members(ctx, action_id, mongo, bot, coc_client)


@loader.command(guilds=[WARRIORS_UNITED_GUILD_ID])
class Members(lightbulb.SlashCommand, name='members',
              description='Current clan members, roles, weights and linked Discord names',
              contexts=[hikari.ApplicationContextType.GUILD],
              integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL]):
    clan = lightbulb.string('clan', 'Clan', autocomplete=clan_choices)
    sort = lightbulb.string('sort', 'Sort members by', default='th', choices=[
        lightbulb.Choice('Town Hall', 'th'), lightbulb.Choice('Weight', 'weight'),
        lightbulb.Choice('Role', 'role'), lightbulb.Choice('Last seen', 'last_seen'),
        lightbulb.Choice('Missed wars', 'missed_wars'),
    ])

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED):
        await show_members(ctx, mongo, bot, coc_client, self.clan, self.sort)
