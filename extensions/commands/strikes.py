"""Private Components V2 strike views and automatic ended-war monitor."""
from __future__ import annotations
from utils.clan_directory import active_clan_query
import pymongo

import asyncio
from datetime import datetime, timedelta, timezone
import math
import logging
import re
from urllib.parse import urlencode
import traceback
import uuid
import os
import sqlite3
import time

import coc
import hikari
import lightbulb
from hikari.impl import ContainerComponentBuilder as Container, TextDisplayComponentBuilder as Text

from extensions.components import register_action
from utils import recruit_links
from utils.component_state import get_state, insert_state, update_state
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD, WU_RED
from utils.mongo import MongoClient
from utils.strike_store import STRIKE_DAYS, StrikeService, tag, utc
from utils.strike_tracking import StrikeTracking, deferred_log
from utils.strike_links import StrikeMemberRoles
from utils.strike_retention_policy import RECORD_DAYS
from utils.strike_official import normalize as normalize_official_war
from utils.replacement_filters import parse_weight, compact_weight
from utils.replacement_view import find_slots, member_slot_tags, priority_key, slot_pool
from utils.dashboard_urls import STRIKES_URL
from utils.town_halls import town_hall_emoji
from cwl_web.providers import LiveProviders, ProviderUnavailable
from extensions.autocomplete import clans as clan_choices

loader = lightbulb.Loader()
strikes = lightbulb.Group('strikes', 'View account strikes and find replacements',
    contexts=[hikari.ApplicationContextType.GUILD],
    integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL])
NO_MENTIONS = {'user_mentions': False, 'role_mentions': False, 'mentions_everyone': False}
PAGE_SIZE = 8
POLL_SECONDS = 10 * 60
_task = None
_weight_provider = LiveProviders(coc_token="", mongo_uri="")
_weight_cache = {}
_weight_cache_at = 0.0
_weight_retry_at = 0.0
_weight_refresh_task = None
_weight_warm_task = None
_weight_cached_tags = set()
_WEIGHT_TTL_SECONDS = 10 * 60
_WEIGHT_RETRY_SECONDS = 60


async def authorized(ctx, mongo, scope='strikes_read') -> bool:
    # Read shared dashboard grants on every command and component action.
    if int(ctx.interaction.guild_id or 0) != WARRIORS_UNITED_GUILD_ID:
        return False
    member = getattr(ctx.interaction, 'member', None)
    if member is None:
        return False
    if member.permissions & hikari.Permissions.ADMINISTRATOR:
        return True
    from utils.dashboard_access import dashboard_allowed
    return await dashboard_allowed({'user_id': str(ctx.user.id), 'role_ids': getattr(member, 'role_ids', ())}, scope, mongo)


def panel(title: str, *lines: str, buttons=None, accent=WU_GOLD):
    children = [Text(content=f'## {title}')]
    children.extend(Text(content=line) for line in lines if line)
    if buttons:
        row = hikari.impl.MessageActionRowBuilder()
        for custom_id, label, enabled in buttons:
            row.add_interactive_button(hikari.ButtonStyle.SECONDARY, custom_id,
                                       label=label, is_disabled=not enabled)
        children.append(row)
    return [Container(accent_color=accent, components=children)]


def text_units(text):
    # Discord counts UTF-16 code units.
    return len(text.encode('utf-16-le')) // 2


def safe(value, length=90):
    return str(value or '').replace('@', '＠').replace('<', '‹').replace('>', '›').replace('`', 'ˋ')[:length]


async def roles(guild_id: int, member_id: int, bot: hikari.GatewayBot):
    try:
        member = await bot.rest.fetch_member(guild_id, member_id)
    except hikari.NotFoundError:
        # A confirmed absent member has no roles in this server.
        return StrikeMemberRoles(in_server=False)
    except hikari.HTTPError:
        return None
    display_name = (getattr(member, 'display_name', None) or getattr(member, 'nickname', None)
                    or getattr(member, 'global_name', None) or getattr(member, 'username', None) or '')
    return StrikeMemberRoles((int(item) for item in member.role_ids),
                             in_server=True, display_name=display_name)


class MonitorRoles:
    """Cache confirmed membership within one running monitor."""
    def __init__(self, bot):
        self.bot = bot
        self.cache = {}
        self.lock = asyncio.Lock()

    async def __call__(self, guild_id, member_id):
        key = int(guild_id), int(member_id)
        async with self.lock:
            now = time.monotonic()
            self.cache = {key: value for key, value in self.cache.items() if value[0] > now}
            cached = self.cache.get(key)
            if cached is not None:
                return cached[1]
            result = await roles(*key, self.bot)
            if result is not None:
                self.cache[key] = time.monotonic() + 600, result
            return result


def service(mongo, bot):
    return StrikeService(mongo, role_resolver=lambda guild, member: roles(guild, member, bot))


def dm_service(mongo, bot=None):
    from utils.strike_dm_store import StrikeDMStore
    from utils.strike_dm_service import StrikeDMService
    from extensions.strike_dm_delivery import BotStrikeDMRest
    return StrikeDMService(StrikeDMStore(mongo), BotStrikeDMRest())


async def manual_dm(mongo, row):
    try:
        async with asyncio.timeout(2):
            await dm_service(mongo).enqueue_manual(row)
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.getLogger(__name__).warning('Strike DM delivery unavailable')


async def history_panel(store, state, page=0):
    result = await store.history(state['guild_id'], member_id=state.get('member_id'),
        player_tag=state.get('player_tag'), clan_tag=state.get('clan_tag'), status=state.get('status', 'strikes'),
        limit=PAGE_SIZE, skip=page*PAGE_SIZE)
    pages = max(1, math.ceil(result['total']/PAGE_SIZE))
    page = min(max(page, 0), pages-1)
    if page*PAGE_SIZE >= result['total'] and result['total']:
        result = await store.history(state['guild_id'], member_id=state.get('member_id'),
            player_tag=state.get('player_tag'), clan_tag=state.get('clan_tag'), status=state.get('status', 'strikes'),
            limit=PAGE_SIZE, skip=page*PAGE_SIZE)
    tags = list({row['player_tag'] for row in result['items']})
    profiles = await store.mongo.strike_profiles.find(
        {'guild_id': state['guild_id'], 'player_tag': {'$in': tags}}).to_list(length=None)
    current_clans = {row['player_tag']: row.get('current_clan_tag') for row in profiles}
    lines = []
    for row in result['items']:
        when = int(row['occurred_at'].replace(tzinfo=timezone.utc).timestamp()) if row['occurred_at'].tzinfo is None else int(row['occurred_at'].timestamp())
        status = 'CWL · No strikes' if row.get('kind') == 'cwl' else row['status'].title()
        name = safe(row.get('player_name') or row['player_tag'], 36)
        clan = safe(row.get('clan_tag') or 'Clan unknown', 18)
        current = safe(current_clans.get(row['player_tag']) or 'Unknown', 18)
        linked = (f"Discord {row['member_id']}" if row.get('member_id') else
                  'Link needs review' if row.get('link_status') in ('unknown', 'conflict', 'pending') else 'Not linked')
        lines.append(f"**{name}** `{row['player_tag']}` · {status} · {linked}\n"
                     f"War: {clan} · Now: {current} · <t:{when}:d>\n"
                     f"{safe(row.get('reason'), 100)}\n"
                     f"ID: `{row['_id']}`")
    return panel('Strike history', '\n\n'.join(lines) or 'No records found.',
                 f'Page {page+1} of {pages} · {result["total"]} records',
                 buttons=[(f'strike_page:{state["_id"]}|{page-1}', 'Previous', page>0),
                          (f'strike_page:{state["_id"]}|{page+1}', 'Next', page+1<pages)])


async def _state(ctx, mongo, token):
    state = await get_state(mongo, token)
    if (state is None or state.get('user_id') != int(ctx.user.id)
            or state.get('guild_id') != int(ctx.interaction.guild_id or 0)):
        return None
    return state


@register_action('strike_page')
@lightbulb.di.with_di
async def page(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    token, page_text = action_id.split('|', 1)
    state = await _state(ctx, mongo, token)
    if state is None or not await authorized(ctx, mongo):
        return panel('Strike history', 'This view expired. Run /strikes view again.', accent=WU_RED)
    try:
        number = int(page_text)
    except ValueError:
        number = 0
    return await history_panel(StrikeService(mongo), state, number)


@strikes.register()
class View(lightbulb.SlashCommand, name='view', description='View strike history by member, player, or clan'):
    member = lightbulb.user('member', 'Discord member', default=None)
    player = lightbulb.string('player', 'Clash player tag', default=None)
    clan = lightbulb.string('clan', 'Clan tag where strikes happened', default=None)
    status = lightbulb.string('status', 'Records to show', default='strikes', choices=[
        lightbulb.Choice('Strikes', 'strikes'), lightbulb.Choice('All records', 'all'),
        lightbulb.Choice('One missed', 'missed'), lightbulb.Choice('CWL · No strikes', 'cwl')])

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        if not await authorized(ctx, mongo):
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        if sum(value is not None for value in (self.member, self.player, self.clan)) > 1:
            await ctx.respond('Select one filter: member, player, or clan.', ephemeral=True)
            return
        state = {'_id': uuid.uuid4().hex, 'user_id': int(ctx.user.id),
                 'guild_id': int(ctx.guild_id), 'member_id': int(self.member.id) if self.member else None,
                 'player_tag': tag(self.player) if self.player else None,
                 'clan_tag': tag(self.clan) if self.clan else None, 'status': self.status}
        await insert_state(mongo, state)
        try:
            components = await history_panel(StrikeService(mongo), state)
        except (RuntimeError, ValueError) as error:
            components = panel('Strike history', safe(error, 250), accent=WU_RED)
        await ctx.respond(components=components, ephemeral=True, **NO_MENTIONS)


@strikes.register()
class Add(lightbulb.SlashCommand, name='add', description='Give one player account a strike'):
    reason = lightbulb.string('reason', 'Why this account gets a strike', max_length=500)
    member = lightbulb.user('member', 'Select from this member’s linked accounts', default=None)
    player = lightbulb.string('player', 'Or enter a Clash player tag', default=None)

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        if not await authorized(ctx, mongo, 'strikes_add'):
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        if bool(self.member) == bool(self.player):
            await ctx.respond('Select a Discord member or player tag.', ephemeral=True)
            return
        store = StrikeService(mongo)
        if self.player:
            try:
                player = tag(self.player)
                owners = await recruit_links.resolve_players([player])
                if owners.unavailable or owners.conflicts:
                    raise ValueError('Account links could not be checked. Try again.')
                account = await coc_client.get_player(player)
                clan_tag = getattr(getattr(account, 'clan', None), 'tag', None)
                row = await store.add_manual(int(ctx.guild_id), player, self.reason,
                    int(ctx.user.id), member_id=owners.owners.get(player),
                    clan_tag=clan_tag, player_name=account.name,
                    request_id=str(ctx.interaction.id))
            except ValueError as error:
                await ctx.respond(safe(error, 250), ephemeral=True)
                return
            except Exception:
                await ctx.respond('Player lookup is unavailable. Try again later.', ephemeral=True)
                return
            await manual_dm(mongo, row)
            await ctx.respond(components=panel('Strike added',
                f"`{row['player_tag']}` · Expires in {STRIKE_DAYS} days\n{safe(row['reason'], 500)}"),
                ephemeral=True, **NO_MENTIONS)
            return
        links = await recruit_links.resolve(int(self.member.id))
        if links.unavailable or links.conflicts:
            await ctx.respond('Account links are unavailable or disputed. Try again later.', ephemeral=True)
            return
        tags = list(links.sources)
        if not tags:
            await ctx.respond('This member has no linked player accounts.', ephemeral=True)
            return
        state = {'_id': uuid.uuid4().hex, 'guild_id': int(ctx.guild_id),
                 'user_id': int(ctx.user.id), 'member_id': int(self.member.id),
                 'reason': self.reason, 'tags': tags[:25], 'request_id': str(ctx.interaction.id)}
        await insert_state(mongo, state)
        menu_row = hikari.impl.MessageActionRowBuilder()
        menu = menu_row.add_text_menu(f'strike_pick:{state["_id"]}',
            placeholder='Select the account to strike', min_values=1, max_values=1)
        for player in state['tags']:
            menu.add_option(player, player)
        await ctx.respond(components=[Container(accent_color=WU_GOLD, components=[
            Text(content='## Select an account'),
            Text(content=f'{len(tags)} linked account(s). Select the account that gets this strike.'),
            menu_row])], ephemeral=True, **NO_MENTIONS)


@register_action('strike_pick')
@lightbulb.di.with_di
async def pick(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
               coc_client: coc.Client = lightbulb.di.INJECTED, **kwargs):
    state = await _state(ctx, mongo, action_id)
    if state is None or not await authorized(ctx, mongo, 'strikes_add'):
        return panel('Strike', 'This selection expired or staff access changed.', accent=WU_RED)
    selected = ctx.interaction.values[0]
    if selected not in state['tags']:
        return panel('Strike', 'Select an account from this menu.', accent=WU_RED)
    links = await recruit_links.resolve(state['member_id'])
    if links.unavailable or selected not in links.sources or selected in links.conflicts:
        return panel('Strike', 'Account links changed. Run /strikes add again.', accent=WU_RED)
    try:
        account = await coc_client.get_player(selected)
        clan_tag = getattr(getattr(account, 'clan', None), 'tag', None)
        row = await StrikeService(mongo).add_manual(state['guild_id'], selected,
            state['reason'], state['user_id'], member_id=state['member_id'],
            clan_tag=clan_tag, player_name=account.name,
            request_id=state['request_id'])
    except ValueError as error:
        return panel('Strike', safe(error, 250), accent=WU_RED)
    except Exception:
        return panel('Strike', 'Player lookup is unavailable. Try again later.', accent=WU_RED)
    await manual_dm(mongo, row)
    return panel('Strike added', f"`{row['player_tag']}` · Expires in {STRIKE_DAYS} days\n{safe(row['reason'], 500)}")


@strikes.register()
class Remove(lightbulb.SlashCommand, name='remove', description='Remove one strike, keeping an audit record'):
    strike_id = lightbulb.string('strike-id', 'Strike ID shown in history')
    reason = lightbulb.string('reason', 'Why this strike is removed', max_length=500)

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        if not await authorized(ctx, mongo, 'strikes_remove'):
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        try:
            row = await StrikeService(mongo).revoke(ctx.guild_id, self.strike_id, ctx.user.id, self.reason)
        except ValueError as error:
            await ctx.respond(safe(error, 250), ephemeral=True)
            return
        await ctx.respond(components=panel('Strike removed',
            f"`{row['player_tag']}` · {safe(row['revoke_reason'], 500)}"), ephemeral=True, **NO_MENTIONS)


REPLACEMENT_PAGE_SIZE = 5
CLAN_MENU_LIMIT = 25
PRIORITY_LABELS = {'replace_first': 'Chopping Block', 'high': 'High', 'normal': 'Normal'}
NOTE_LIMIT = 60
# Discord allows 4,000 characters of text in one Components V2 message; keep a margin.
PANEL_TEXT_LIMIT = 3900


def replacement_slot_line(row, clan_names, *, index=None, disputed=(), note_limit=NOTE_LIMIT, name_limit=24):
    player = safe(row.get('player_name') or row['player_tag'], name_limit)
    clan = safe(clan_names.get(row.get('last_seen_clan_tag'), row.get('last_seen_clan_tag') or 'Unknown clan'), name_limit)
    th = row.get('town_hall')
    mention = f" · <@{row['member_id']}>" if row.get('member_id') else ''
    weight = compact_weight(row.get('weight')) if row.get('weight') else 'Weight unknown'
    gap = row.get('weight_difference')
    gap_text = f' · Gap {compact_weight(gap)}' if isinstance(gap, int) else ''
    strikes = int(row.get('active_strikes') or 0)
    flags = (' · ' + (row.get('left_label') or 'Left clan') if row.get('departed') else '') + (
        ' · ' + (row.get('last_seen_label') or 'Last known') if row.get('clan_is_current') is False and not row.get('departed') else '') + (
        ' · Linked to two Discord users' if row['player_tag'] in disputed else '')
    note = safe(row.get('replacement_note'), NOTE_LIMIT)
    if len(note) > note_limit:
        note = note[:note_limit - 1] + '…' if note_limit > 0 else ''
    prefix = f'{index}. ' if index else ''
    return (f"{town_hall_emoji(th) or (f'TH{th}' if th else '')} **{prefix}{player}** `{row['player_tag']}`{mention}\n"
            f"{clan}{flags} · {weight}{gap_text} · "
            f"{PRIORITY_LABELS.get(row.get('replacement_priority'), 'Normal')} · "
            f"{strikes} active {'strike' if strikes == 1 else 'strikes'}"
            + (f"\n{note}" if note else ''))


LINK_BUTTON_URL_LIMIT = 512


def replacement_dashboard_link(state):
    """Return (url, clans_left_out). Discord rejects link buttons over 512 characters."""
    query = [('view', 'replacements')]
    query += [('slot_weight', str(value)) for value in state.get('weights') or []]
    if state.get('member_id'):
        query.append(('slot_member', str(state['member_id'])))
    query += [('slot_expanded', f'{key}:13') for key in state.get('expanded', [])]
    clans = state.get('clan_tags') or []
    kept = []
    for value in clans:
        trial = query + [('slot_clan', item) for item in kept + [value]]
        if len(f'{STRIKES_URL}?{urlencode(trial)}') > LINK_BUTTON_URL_LIMIT:
            break
        kept.append(value)
    # Keep the documented parameter order: weights, clans, member.
    ordered = [pair for pair in query if pair[0] != 'slot_member'] + [
        ('slot_clan', item) for item in kept] + [pair for pair in query if pair[0] == 'slot_member']
    return f'{STRIKES_URL}?{urlencode(ordered)}', len(kept) < len(clans)


def replacement_dashboard_url(state):
    return replacement_dashboard_link(state)[0]


def parse_weights(text):
    values = [part for part in re.split(r'[,;\s]+', str(text or '').strip()) if part]
    if not values:
        raise ValueError('Enter 1 to 5 weights, such as 143, 173, 150.')
    if len(values) > 5:
        raise ValueError('Enter up to 5 weights.')
    result = []
    for value in values:
        try:
            result.append(parse_weight(value))
        except ValueError as error:
            raise ValueError(f'"{safe(value, 12)}": {error}') from error
    return result


async def replacement_panel(store, state, *, notice=''):
    guild = state['guild_id']
    clans = await store.mongo.clans.find(active_clan_query({'tag': {'$type': 'string'}}),
                                         {'tag': 1, 'name': 1, 'type': 1}).to_list(length=None)
    clan_names = {tag(row['tag']): row.get('name') or row['tag'] for row in clans}
    fwa_tags = {tag(row['tag']) for row in clans if row.get('type') == 'FWA'}
    weights_chosen = list(state.get('weights') or [])
    member_id = state.get('member_id')
    chosen_clans = [value for value in state.get('clan_tags') or [] if value in fwa_tags]
    profiles = await store.replacement_profiles(guild, clans)
    tags = [row['player_tag'] for row in profiles]
    feed = cached_weights(tags)
    member_tags = set()
    disputed = set()
    links_notice = ''
    if member_id:
        if state.get('links_member_id') != member_id:
            links = await recruit_links.resolve(int(member_id))
            linked, conflicts, partial = member_slot_tags(links)
            changes = {'links_member_id': member_id, 'linked_tags': sorted(linked or []),
                       'link_disputed': sorted(conflicts), 'member_partial': partial,
                       'links_unavailable': linked is None}
            await update_state(store.mongo, state['_id'], {'$set': changes})
            state.update(changes)
        member_tags = set(state.get('linked_tags') or [])
        disputed = set(state.get('link_disputed') or [])
        if state.get('links_unavailable'):
            links_notice = 'Account links are unavailable. Try again.'
        elif state.get('member_partial'):
            links_notice = 'Some linked accounts were left out.'
    from utils.clan_weights import replacement_saved_weights, replacement_weights, recruit_weight_groups
    saved = await asyncio.to_thread(replacement_saved_weights,
                                   os.getenv('CWL_WEB_DB_PATH', '').strip(), tags + sorted(member_tags))
    recruit = recruit_weight_groups(member_tags, saved,
                                   weights=weights_chosen if weights_chosen else None,
                                   disputed=disputed, profiles=profiles)
    if not weights_chosen and member_id:
        weights_chosen = [group['weight'] for group in recruit['groups']]
    rows = await store.replacement(guild, None, browse_all=True, family_scope='all',
                                   limit=None, weights=replacement_weights(profiles, saved, feed),
                                   profiles=profiles, clans=clans)
    if member_id and state.get('links_unavailable'):
        rows = []
    pool = slot_pool(rows, fwa_tags=fwa_tags)
    counts = {}
    for row in pool:
        counts[row['last_seen_clan_tag']] = counts.get(row['last_seen_clan_tag'], 0) + 1
    ranked = sorted(counts, key=lambda value: (value not in chosen_clans, -counts[value],
                                               str(clan_names.get(value, value)).casefold(), value))
    menu_tags = ranked[:CLAN_MENU_LIMIT]
    weights_text = ('Weights ' + ', '.join(safe(group['label'], 45) for group in recruit['groups'])
                    if recruit['groups'] else 'No weights')
    clan_labels = [safe(clan_names.get(value, value), 30) for value in chosen_clans]

    def summary_text(count_only=False):
        if not clan_labels:
            clan_text = 'All FWA clans'
        elif count_only:
            clan_text = f"{len(clan_labels)} FWA {'clan' if len(clan_labels) == 1 else 'clans'}"
        else:
            clan_text = ', '.join(clan_labels)
        return ' · '.join([weights_text, clan_text] + ([f'<@{member_id}>'] if member_id else []))

    messages = []
    if state.get('refresh_warning'):
        messages.append('Could not update some clans. The data shown is old.')
    expanded = [('a' + group['account_tag'] if group['source'] == 'saved' else
                 'w' + str(group['weight'])) for group in recruit['groups']]
    link, clans_left_out = replacement_dashboard_link({**state, 'clan_tags': chosen_clans,
                                                      'expanded': expanded})
    if len(ranked) > CLAN_MENU_LIMIT:
        messages.append('Some clans hidden; use the dashboard.')
    if clans_left_out:
        messages.append('Some clans not in link')
    if links_notice:
        messages.append(links_notice)
    if member_id and recruit['member_notice']:
        messages.append(recruit['member_notice'])
    missing = [account for account in recruit['member_accounts']
               if not (type(account['saved_weight']) is int and account['saved_weight'] > 0)]
    missing_lines = [(
        f"{safe(account['name'], len(account['name']))} {account['tag']}"
        if account['name'] != account['tag'] else account['tag']) for account in missing]
    missing_summary = (f'No saved weight: {len(missing)} accounts. '
                       f'[View all on the dashboard]({link}).')
    if tags and (time.monotonic() - _weight_cache_at >= _WEIGHT_TTL_SECONDS or set(tags) - _weight_cached_tags):
        messages.append('Some weights may be old')
    if notice:
        messages.append(safe(notice, 180))
    pages = 1
    page = 0
    footer = []
    if weights_chosen:
        groups = find_slots(rows, weights_chosen, fwa_tags=fwa_tags,
                            clan_tags=chosen_clans or None)
        for group, metadata in zip(groups, recruit['groups']):
            group.update(metadata)

        def slot_texts(note_limit, keep, name_limit):
            return [f"### {safe(group['label'], 45)}" +
                    (' · Linked to two Discord users' if group.get('link_disputed') else '') + '\n' + ('\n\n'.join(
                replacement_slot_line(row, clan_names, disputed=disputed, note_limit=note_limit,
                                      name_limit=name_limit)
                for row in group['slots'][:keep]) or 'No slot in these clans.') for group in groups]

        rows_dropped = lambda keep: any(group['total'] > keep for group in groups)
    else:
        listed = ([] if member_id else sorted(
            slot_pool(rows, fwa_tags=fwa_tags, clan_tags=chosen_clans or None), key=priority_key))
        pages = max(1, math.ceil(len(listed) / REPLACEMENT_PAGE_SIZE))
        page = min(max(0, int(state.get('page', 0))), pages - 1)
        start = page * REPLACEMENT_PAGE_SIZE
        showing = listed[start:start + REPLACEMENT_PAGE_SIZE]
        footer.append(f'Page {page+1}/{pages} · {len(listed)} accounts')

        def slot_texts(note_limit, keep, name_limit):
            return ['\n\n'.join(
                replacement_slot_line(row, clan_names, index=start + number, disputed=disputed,
                                      note_limit=note_limit, name_limit=name_limit)
                for number, row in enumerate(showing, 1)) or 'No accounts match these filters.']
        rows_dropped = lambda keep: False

    # Full missing-account lines never pass through generic notice truncation.
    # At each fitting stage, try the whole list before its exact count/link.
    # Preserve the existing notes/clan labels/notices/rows/names priority.
    # Mentions and weight labels are never cut; the best row per weight stays.
    def compose(note_limit=NOTE_LIMIT, count_only=False, line_cap=None, keep=3,
                name_limit=24, compact_missing=False):
        lines = messages if line_cap is None else [
            line if len(line) <= line_cap else line[:line_cap - 1] + '…' for line in messages]
        texts = [Text(content='## Replacements'), Text(content=summary_text(count_only))]
        if lines:
            texts.append(Text(content='\n'.join(lines)))
        if missing:
            texts.append(Text(content=missing_summary if compact_missing else
                              'No saved weight:\n' + '\n'.join(missing_lines)))
        texts += [Text(content=value) for value in slot_texts(note_limit, keep, name_limit)]
        if rows_dropped(keep):
            texts.append(Text(content='More slots on the dashboard.'))
        texts += [Text(content=value) for value in footer]
        return texts

    stages = [{'note_limit': value} for value in range(NOTE_LIMIT, -1, -1)]
    stages += [{'note_limit': 0, 'count_only': True}]
    stages += [{'note_limit': 0, 'count_only': True, 'line_cap': 120}]
    stages += [{'note_limit': 0, 'count_only': True, 'line_cap': 120, 'keep': 2}]
    stages += [{'note_limit': 0, 'count_only': True, 'line_cap': 120, 'keep': 1, 'name_limit': value}
               for value in range(24, -1, -1)]
    for stage in stages:
        texts = compose(**stage)
        if sum(text_units(item.content) for item in texts) <= PANEL_TEXT_LIMIT:
            break
        if missing:
            texts = compose(**stage, compact_missing=True)
            if sum(text_units(item.content) for item in texts) <= PANEL_TEXT_LIMIT:
                break
    children = texts
    token = state['_id']
    if menu_tags:
        row = hikari.impl.MessageActionRowBuilder()
        menu = row.add_text_menu(f'strike_replace_clan:{token}', placeholder='All FWA clans',
                                 min_values=0, max_values=len(menu_tags))
        for value in menu_tags:
            menu.add_option(f'{safe(clan_names.get(value, value), 75)} ({counts[value]})', value,
                            is_default=value in chosen_clans)
        children.append(row)
    member_row = hikari.impl.MessageActionRowBuilder()
    member_row.add_select_menu(hikari.ComponentType.USER_SELECT_MENU, f'strike_replace_member:{token}',
                               placeholder='Member', min_values=0, max_values=1)
    children.append(member_row)
    buttons = hikari.impl.MessageActionRowBuilder()
    for custom_id, label, enabled in (
            (f'strike_replace_weight:{token}', 'Set weights', True),
            (f'strike_replace_page:{token}|{page-1}', 'Previous', page > 0),
            (f'strike_replace_page:{token}|{page+1}', 'Next', page + 1 < pages),
            (f'strike_replace_clear:{token}', 'Clear',
             bool(weights_chosen or chosen_clans or member_id))):
        buttons.add_interactive_button(hikari.ButtonStyle.SECONDARY, custom_id,
                                       label=label, is_disabled=not enabled)
    buttons.add_link_button(link, label='Open on dashboard')
    children.append(buttons)
    return [Container(accent_color=WU_GOLD, components=children)]


async def _replacement_action_state(ctx, mongo, token):
    state = await _state(ctx, mongo, token)
    if state is None or not await authorized(ctx, mongo):
        return None
    return state


async def _replacement_denied(ctx):
    # Another member's click must not change the opener's private view.
    await ctx.respond('Run /strikes replacements to open your own view.', ephemeral=True)
    return None


async def _replacement_update(ctx, mongo, token, changes, *, notice=''):
    state = await _replacement_action_state(ctx, mongo, token)
    if state is None:
        return await _replacement_denied(ctx)
    await update_state(mongo, token, {'$set': changes})
    state.update(changes)
    return await replacement_panel(StrikeService(mongo), state, notice=notice)


@register_action('strike_replace_clan', preload_state=False)
@lightbulb.di.with_di
async def replacement_clan(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    if await _replacement_action_state(ctx, mongo, action_id) is None:
        return await _replacement_denied(ctx)
    selected = []
    for value in ctx.interaction.values:
        try:
            selected.append(tag(value))
        except ValueError:
            return panel('Replacements', 'Select a clan from the menu.', accent=WU_RED)
    if selected and await mongo.clans.count_documents({'tag': {'$in': selected}, 'type': 'FWA'}) != len(set(selected)):
        return panel('Replacements', 'Select FWA clans only.', accent=WU_RED)
    return await _replacement_update(ctx, mongo, action_id, {'clan_tags': selected[:CLAN_MENU_LIMIT], 'page': 0})


@register_action('strike_replace_member', preload_state=False)
@lightbulb.di.with_di
async def replacement_member(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    if await _replacement_action_state(ctx, mongo, action_id) is None:
        return await _replacement_denied(ctx)
    values = list(ctx.interaction.values)
    if values and not str(values[0]).isdigit():
        return panel('Replacements', 'Select a member from the menu.', accent=WU_RED)
    return await _replacement_update(ctx, mongo, action_id,
                                     {'member_id': int(values[0]) if values else None, 'links_member_id': None, 'page': 0})


@register_action('strike_replace_page', preload_state=False)
@lightbulb.di.with_di
async def replacement_page(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    token, raw = action_id.split('|', 1)
    try:
        page = max(0, int(raw))
    except ValueError:
        page = 0
    return await _replacement_update(ctx, mongo, token, {'page': page})


@register_action('strike_replace_clear', preload_state=False)
@lightbulb.di.with_di
async def replacement_clear(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    return await _replacement_update(ctx, mongo, action_id,
        {'clan_tags': [], 'member_id': None, 'links_member_id': None, 'weights': [], 'page': 0})


@register_action('strike_replace_weight', opens_modal=True, no_return=True, preload_state=False)
@lightbulb.di.with_di
async def replacement_weight(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    if await _replacement_action_state(ctx, mongo, action_id) is None:
        await ctx.respond('This view expired or access changed. Run /strikes replacements again.', ephemeral=True)
        return
    await ctx.respond_with_modal(title='Recruit war weights',
        custom_id=f'strike_replace_weight_submit:{action_id}',
        components=[hikari.impl.ModalActionRowBuilder().add_text_input(
            'weight', 'War weights (up to 5)', placeholder='143, 173, 150',
            required=True, min_length=1, max_length=60)])


def _replacement_modal_value(ctx):
    return next((str(item.value or '') for row in getattr(ctx.interaction, 'components', ())
                 for item in row if getattr(item, 'custom_id', None) == 'weight'), '')


@register_action('strike_replace_weight_submit', is_modal=True, no_return=True, preload_state=False)
@lightbulb.di.with_di
async def replacement_weight_submit(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **kwargs):
    if getattr(ctx.interaction, 'message', None) is not None:
        await ctx.interaction.create_initial_response(hikari.ResponseType.DEFERRED_MESSAGE_UPDATE)
    else:
        await ctx.defer(ephemeral=True)
    state = await _replacement_action_state(ctx, mongo, action_id)
    if state is None:
        return await _replacement_denied(ctx)
    else:
        try:
            changes = {'weights': parse_weights(_replacement_modal_value(ctx)), 'page': 0}
            await update_state(mongo, action_id, {'$set': changes})
            state.update(changes)
            components = await replacement_panel(StrikeService(mongo), state)
        except ValueError as error:
            components = await replacement_panel(StrikeService(mongo), state, notice=str(error))
    await ctx.interaction.edit_initial_response(components=components, **NO_MENTIONS)




@strikes.register()
class Replacements(lightbulb.SlashCommand, name='replacements',
                   description='Find the closest replacement slots for recruit weights'):
    member = lightbulb.user('member', 'Recruit whose saved account weights are matched', default=None)

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        if not await authorized(ctx, mongo):
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        state = {'_id': uuid.uuid4().hex, 'user_id': int(ctx.user.id),
                 'guild_id': int(ctx.guild_id), 'clan_tags': [], 'weights': [],
                 'member_id': int(self.member.id) if self.member else None, 'page': 0}
        await insert_state(mongo, state)
        try:
            components = await replacement_panel(StrikeService(mongo), state)
        except (RuntimeError, ValueError) as error:
            components = panel('Replacements', safe(error, 250), accent=WU_RED)
        await ctx.respond(components=components, ephemeral=True, **NO_MENTIONS)



@strikes.register()
class Lineup(lightbulb.SlashCommand, name='lineup',
             description='War lineup in map order, with linked Discord members'):
    clan = lightbulb.string('clan', 'Clan', autocomplete=clan_choices)
    war = lightbulb.integer('war', 'War to show', default=0, choices=[
        lightbulb.Choice('Current war', 0), lightbulb.Choice('Previous war', 1),
        lightbulb.Choice('Two wars ago', 2)])
    kind = lightbulb.string('type', 'War type', default='any', choices=[
        lightbulb.Choice('CWL and regular', 'any'), lightbulb.Choice('CWL only', 'cwl'),
        lightbulb.Choice('Regular only', 'regular')])

    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        if not await authorized(ctx, mongo):
            await ctx.respond('Staff access required.', ephemeral=True)
            return
        from utils import war_lineup
        clan_tag = tag(str(self.clan).rsplit('|', 1)[-1].strip())
        lineups = await war_lineup.load_lineups(
            mongo.strike_war_snapshots, WARRIORS_UNITED_GUILD_ID, self.kind,
            clan_tag=clan_tag, index=self.war)
        if not lineups:
            await ctx.respond(components=panel('War lineup', 'No stored war found for this clan.'),
                              ephemeral=True, **NO_MENTIONS)
            return
        owners, complete = await war_lineup.owners_for(war_lineup.player_tags(lineups))
        messages = war_lineup.chunk(war_lineup.lineup_blocks(lineups, owners))
        if not complete:
            messages[0] = 'Some link sources are unavailable. Links may be missing.\n\n' + messages[0]
        for text in messages:
            await ctx.respond(components=[Container(accent_color=WU_GOLD, components=[Text(content=text)])],
                              ephemeral=True, **NO_MENTIONS)


def replacement_line(index, row):
    label = {'replace_first': 'Chopping Block', 'high': 'High priority'}.get(row.get('priority', row.get('replacement_priority')), '')
    priority = f' · {label}' if label else ''
    weight, difference = row.get('weight'), row.get('weight_difference')
    weight_text = f'{weight:,} weight' if isinstance(weight, int) else 'Weight unknown'
    if isinstance(difference, int):
        weight_text += f' (difference {difference:,})'
    saved_note = row.get('note', row.get('replacement_note', ''))
    note = f'\n{safe(saved_note, 100)}' if saved_note else ''
    return (f"**{index}. {safe(row.get('player_name') or row['player_tag'], 32)}** "
            f"`{row['player_tag']}`{priority}\n"
            f"{row['current_clan_tag']} · {weight_text} · {row['active_strikes']} active strikes{note}")


def _manual_weights():
    path = os.getenv('CWL_WEB_DB_PATH', '').strip()
    if not path:
        return {}
    try:
        with sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=0.2) as db:
            from utils.clan_weight_store import effective_weights
            db.row_factory = sqlite3.Row
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            legacy = ({row['tag']: row['weight'] for row in db.execute(
                'SELECT tag,weight FROM player_weights')} if 'player_weights' in tables else {})
            if 'clan_player_weights' not in tables:
                return ({row['tag']: row['weight'] for row in db.execute(
                    'SELECT tag,weight FROM player_weights WHERE weight IS NOT NULL')}
                    if 'player_weights' in tables else {})
            tags = set(legacy) | {row[0] for row in db.execute('SELECT tag FROM clan_player_weights')}
            try:
                resolved = effective_weights(db, tags)
            except ValueError:
                # Isolate corrupt timestamps without losing unrelated saved weights.
                resolved = {}
                for tag in sorted(tags):
                    try:
                        resolved.update(effective_weights(db, [tag]))
                    except ValueError:
                        logging.getLogger(__name__).warning(
                            'Skipping saved weight with invalid timestamp for %s', tag)
            return {tag: row['weight'] for tag, row in resolved.items()}
    except (sqlite3.Error, OSError, ValueError):
        return {}


async def _provider_weights(tags):
    feed = await _weight_provider.weights(tags)
    return {player: item['weight'] for player, item in feed.items()}


async def live_weights(tags):
    """Compatibility helper for callers that explicitly want a fresh feed."""
    try:
        result = await _provider_weights(tags)
    except ProviderUnavailable:
        result = {}
    return {**result, **await asyncio.to_thread(_manual_weights)}


async def _refresh_weight_cache(tags):
    global _weight_cache, _weight_cache_at, _weight_retry_at, _weight_cached_tags
    try:
        fresh = await _provider_weights(tags)
    except asyncio.CancelledError:
        raise
    except Exception:
        _weight_retry_at = time.monotonic() + _WEIGHT_RETRY_SECONDS
    else:
        _weight_cache = fresh
        _weight_cached_tags = set(tags)
        _weight_cache_at = time.monotonic()
        _weight_retry_at = 0.0


def cached_weights(tags):
    """Return available weights immediately; one background request refreshes stale data."""
    global _weight_refresh_task
    now = time.monotonic()
    if tags and now >= _weight_retry_at and (now - _weight_cache_at >= _WEIGHT_TTL_SECONDS or set(tags) - _weight_cached_tags):
        if _weight_refresh_task is None or _weight_refresh_task.done():
            _weight_refresh_task = asyncio.create_task(_refresh_weight_cache(list(dict.fromkeys(tags))),
                                                        name='strike-weight-refresh')
    return dict(_weight_cache)


async def _warm_weight_cache(mongo):
    try:
        with pymongo.timeout(30):
            profiles = await mongo.strike_profiles.find(
                {'guild_id': WARRIORS_UNITED_GUILD_ID}, {'player_tag': 1}).to_list(length=None)
        cached_weights([row['player_tag'] for row in profiles])
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


async def _finish_official_war(tracking, store, guild_id, war, *, notices=None, dms=None, deferred_details=None,
                               resolved_conflicts=None, already_observed=False):
    """Only a previously observed, complete official final may write records."""
    if war.get('state') != 'warEnded':
        return 0, 0, 0, 0
    prior = await tracking.snapshot(guild_id, war)
    if prior is None:
        # The current endpoint may still show a war that ended before this
        # monitor was deployed. Do not report or backfill that historical gap.
        return 0, 0, 0, 0
    snapshot = prior if already_observed else await tracking.observe(guild_id, war)
    if snapshot.get('status') in ('finalized', 'incomplete', 'abandoned', 'resolved'):
        return 0, 0, 0, 0
    if not snapshot.get('seen_active'):
        # An already-ended war first seen at startup belongs to the old gap.
        # It cannot be established that we captured its active state.
        return 0, 0, 0, 0
    if not war['complete']:
        # A final response can briefly lack a full roster; the persisted final
        # remains due for another official fetch before the next war replaces it.
        return 0, 0, 0, 1
    if war['type'] in ('regular', 'cwl') and utc(war['end_time']) < datetime.now(timezone.utc) - timedelta(days=RECORD_DAYS):
        await tracking.quarantine_old(guild_id, war)
        return 0, 0, 0, 1
    if war['type'] == 'regular' and war['attacks_per_member'] == 2:
        result = await store.process_war(guild_id, war, official_capture=True)
        deferred = result.get('deferred_count', 0)
        if deferred_details is not None:
            deferred_details.extend(result.get('deferred_accounts') or [])
        if resolved_conflicts is not None:
            resolved_conflicts.extend(result.get('resolved_conflicts') or [])
        if deferred:
            return 0, 0, deferred, 0
        if notices is not None:
            try:
                async with asyncio.timeout(10):
                    await notices.prepare(tracking, store, guild_id, war)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice preparation unavailable')
        if dms is not None:
            try:
                async with asyncio.timeout(5):
                    await dms.prepare_official(tracking, store, guild_id, war)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike DM enrollment unavailable')
        won_finalization = await tracking.finalized(guild_id, war, notice_enrolled=True)
        if notices is not None and won_finalization is not False:
            try:
                await notices.after_finalized(tracking, guild_id, war, strikes=store)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice delivery unavailable')
        return 1, 0, 0, 0
    if war['type'] == 'cwl' and war['attacks_per_member'] == 1:
        await store.process_cwl_war(guild_id, war)
        await tracking.finalized(guild_id, war)
        return 0, 1, 0, 0
    # Friendly and other non-two-attack wars are retained as observations only.
    await tracking.finalized(guild_id, war)
    return 0, 0, 0, 0


async def _league_observations(client, clan_tag, cache, ended_cache=None):
    """Read the bounded current league group; only previously active wars can post."""
    try:
        group = await client.get_league_group(clan_tag)
    except coc.NotFound:
        return []
    rounds = getattr(group, 'rounds', None) or []
    # Later rounds are often placeholders even while a middle round is live.
    tags = list(dict.fromkeys(value for round_tags in rounds
                              for value in round_tags if value and value != '#0'))[:64]
    observations = []
    for war_tag in tags:
        if war_tag not in cache:
            if ended_cache is not None and war_tag in ended_cache:
                cache[war_tag] = ended_cache[war_tag]
            else:
                cache[war_tag] = await client.get_league_war(war_tag)
        war = cache[war_tag]
        if war is None:
            raise ValueError('Official CWL war response is unavailable.')
        state = str(getattr(getattr(war, 'state', None), 'value', getattr(war, 'state', None)))
        if ended_cache is not None and state == 'warEnded' and war_tag not in ended_cache:
            # Cache complete ended wars even when this pair is unrelated to the
            # selected clan; every group member otherwise refetches those tags.
            owner_tag = getattr(getattr(war, 'clan', None), 'tag', None)
            try:
                complete = normalize_official_war(war, owner_tag)
            except (TypeError, ValueError, AttributeError):
                complete = None
            if complete and complete['complete']:
                ended_cache[war_tag] = war
                while len(ended_cache) > 1024:
                    oldest = next(key for key in ended_cache if key != '__client__')
                    ended_cache.pop(oldest)
        sides = (getattr(war, 'clan', None), getattr(war, 'opponent', None))
        if not any(side is not None and getattr(side, 'tag', None) == clan_tag
                   for side in sides):
            continue  # A different pair in the same league round.
        item = normalize_official_war(war, clan_tag)
        if item and item['type'] == 'cwl':
            observations.append(item)
    return observations

def _log_scan_failure(error, *, clan_tag=None):
    """Keep diagnostic locations, never upstream exception text or credentials."""
    frames = traceback.extract_tb(error.__traceback__)
    locations = ' -> '.join(
        f'{os.path.basename(frame.filename)}:{frame.lineno} ({frame.name})'
        for frame in frames
    )
    logging.getLogger(__name__).error(
        '[strikes] scan deferred%s: %s at %s',
        f' for {clan_tag}' if clan_tag else '', type(error).__name__, locations,
    )


def _log_due_failure(error, started):
    logging.getLogger(__name__).warning(
        '[strikes] due check failed: %s seconds=%.2f',
        type(error).__name__, time.monotonic() - started,
    )


async def _due_selection(tracking, clan_tags=None):
    started = time.monotonic()
    try:
        async with asyncio.timeout(30):
            return await tracking.due_selection(WARRIORS_UNITED_GUILD_ID, clan_tags)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        _log_due_failure(error, started)
        return None


async def scan_once(mongo: MongoClient, bot: hikari.GatewayBot, coc_client: coc.Client,
                    *, clan_tags: set[str] | None = None, ended_cache=None,
                    monitor_state=None, due_only=False, due_selection=None):
    if ended_cache is not None and ended_cache.get('__client__') is not coc_client:
        ended_cache.clear()
        ended_cache['__client__'] = coc_client
    if monitor_state is None:
        monitor_state = {'roles': MonitorRoles(bot), 'backlog_attempted': set()}
    monitor_state.setdefault('due_checked_clans', set())
    store = service(mongo, bot)
    store.role_resolver = monitor_state['roles']
    tracking = StrikeTracking(mongo)
    notices = None
    dms = None
    try:
        dms = dm_service(mongo, bot)
    except Exception:
        logging.getLogger(__name__).warning('Strike DM storage unavailable')
    try:
        from utils.strike_notice_store import StrikeNoticeStore
        from utils.strike_notice_service import StrikeNoticeService
        from extensions.strike_notice_delivery import send_notice, BotNoticeRest
        async def send(notice_store, event, rows):
            return await send_notice(notice_store, BotNoticeRest(), event, rows)
        notices = StrikeNoticeService(StrikeNoticeStore(mongo), send)
    except Exception:
        logging.getLogger(__name__).warning('Strike notice storage unavailable')
    await store.ensure_indexes()
    await tracking.ensure_indexes()
    with pymongo.timeout(30):
        clans = await mongo.clans.find(active_clan_query({'tag': {'$type': 'string'}}), {'tag': 1}).to_list(length=None)
    tracked_tags = {tag(clan['tag']) for clan in clans}
    league_cache = {}
    checked = finalized_total = 0
    successful = set()
    forbidden_results = []
    if due_only and due_selection is None:
        due_selection = await _due_selection(
            tracking, tracked_tags if clan_tags is None else tracked_tags & clan_tags)
        if due_selection is None:
            return set()

    async def check_due():
        due_started = time.monotonic()
        try:
            selection = await _due_selection(tracking)
            if selection is None:
                return
            monitor_state['last_due_selection'] = selection
            due = {clan: item for clan, item in selection.items() if item['due']}
            if due:
                due_success = await scan_once(
                    mongo, bot, coc_client, clan_tags=set(due), ended_cache=ended_cache,
                    monitor_state=monitor_state, due_only=True, due_selection=due)
                successful.difference_update(due)
                successful.update(due_success or set())
        except asyncio.CancelledError:
            raise
        except Exception as error:
            _log_due_failure(error, due_started)

    if not due_only:
        monitor_state['last_due_selection'] = {}
        await check_due()
        # Awaiting allowlist: persisted clan membership preserves existing observing
        # war snapshots while the active scanner is paused. Only document removal
        # authorizes abandonment; Awaiting/archived/removed flags do not erase history.
        with pymongo.timeout(30):
            stored_clans = await mongo.clans.find({'tag': {'$type': 'string'}}, {'tag': 1}).to_list(length=None)
        stored_tags = {tag(clan['tag']) for clan in stored_clans}
        for removed in await tracking.abandon_untracked(WARRIORS_UNITED_GUILD_ID, stored_tags):
            print(f'[strikes] stopped tracking removed clan {removed}')
    for clan in clans:
        if not due_only:
            await check_due()
        clan_tag = tag(clan['tag'])
        if clan_tags is not None and clan_tag not in clan_tags:
            continue
        if not due_only and clan_tag in monitor_state['due_checked_clans']:
            continue
        selected = (due_selection or {}).get(clan_tag, {
            'pending': [], 'newest': None, 'blocked': False})
        if due_only and selected['blocked']:
            continue
        if notices is not None:
            try:
                await notices.recover(tracking, WARRIORS_UNITED_GUILD_ID, clan_tag, strikes=store)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice recovery unavailable')
        started = None
        attempted_at = datetime.now(timezone.utc)
        attempt_token = uuid.uuid4().hex
        regular_count = cwl_count = deferred_count = skipped_count = 0
        deferred_details = []
        resolved_conflicts = []
        problem = None
        current_state = 'unknown'
        private = False
        clan_started = time.monotonic()
        backlog_finalized = backlog_remaining = new_finalized = 0
        catchup_budget_exhausted = False
        selection_budget_exhausted = False
        backlog_hold = False
        try:
            started = await tracking.begin(WARRIORS_UNITED_GUILD_ID, clan_tag, token=attempt_token)
            try:
                roster_observed_at = datetime.now(timezone.utc)
                current = await coc_client.get_clan(clan_tag)
                roster = [{'tag': member.tag, 'name': member.name,
                           'town_hall': getattr(member, 'town_hall', None)}
                          for member in current.members]
                await store.sync_roster(WARRIORS_UNITED_GUILD_ID, clan_tag, roster,
                                        observed_at=roster_observed_at)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                _log_scan_failure(error, clan_tag=clan_tag)
                problem = 'Clan roster unavailable'
                print(f'[strikes] roster refresh deferred for {clan_tag}')
            current_keys = set()
            final_wars = {}
            observed_finals = set()
            failed_final_observations = set()
            regular_ok = league_ok = False
            try:
                current = await coc_client.get_clan_war(clan_tag)
                observed = normalize_official_war(current, clan_tag) if current is not None else None
                if current is None:
                    raise ValueError('Current war response is unavailable.')
                current_state = observed['state'] if observed else 'notInWar'
                regular_ok = True
                if observed:
                    current_keys.add(tracking.snapshot_key(WARRIORS_UNITED_GUILD_ID, observed))
                    if observed['state'] == 'warEnded':
                        key = tracking.snapshot_key(WARRIORS_UNITED_GUILD_ID, observed)
                        final_wars[key] = observed
                        failed_final_observations.add(key)
                        if await tracking.snapshot(WARRIORS_UNITED_GUILD_ID, observed):
                            await tracking.observe(WARRIORS_UNITED_GUILD_ID, observed)
                            observed_finals.add(key)
                        failed_final_observations.discard(key)
                    else:
                        await tracking.observe(WARRIORS_UNITED_GUILD_ID, observed)
            except coc.PrivateWarLog as error:
                forbidden_results.append((clan_tag, started))
                reason = str(getattr(error, 'reason', '') or '').lower()
                if ('invalid' in reason and ('ip' in reason or 'key' in reason)):
                    problem = 'Clash API key/IP rejected'
                else:
                    private = True
                    current_state = 'private'
            except asyncio.CancelledError:
                raise
            except Exception as error:
                _log_scan_failure(error, clan_tag=clan_tag)
                problem = 'War processing failed' if regular_ok else 'War source unavailable'
                print(f'[strikes] official war check deferred for {clan_tag}')
            try:
                league_wars = await _league_observations(coc_client, clan_tag,
                                                         league_cache, ended_cache)
                league_ok = True
                for observed in league_wars:
                    current_keys.add(tracking.snapshot_key(WARRIORS_UNITED_GUILD_ID, observed))
                    if observed['state'] == 'warEnded':
                        key = tracking.snapshot_key(WARRIORS_UNITED_GUILD_ID, observed)
                        final_wars[key] = observed
                        failed_final_observations.add(key)
                        if await tracking.snapshot(WARRIORS_UNITED_GUILD_ID, observed):
                            await tracking.observe(WARRIORS_UNITED_GUILD_ID, observed)
                            observed_finals.add(key)
                        failed_final_observations.discard(key)
                    else:
                        await tracking.observe(WARRIORS_UNITED_GUILD_ID, observed)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                _log_scan_failure(error, clan_tag=clan_tag)
                problem = problem or ('War processing failed' if league_ok else 'War source unavailable')
                print(f'[strikes] official CWL check deferred for {clan_tag}')
            if regular_ok and league_ok:
                skipped_count += await tracking.abandon_older(
                    WARRIORS_UNITED_GUILD_ID, clan_tag, current_keys)
            # Persist current finals first, then process the oldest held final
            # before the newest one so account streak ordering stays durable.
            current_final_keys = set(final_wars)
            catchup_deadline = asyncio.get_running_loop().time() + 90
            if due_only:
                pending, newest = selected['pending'], selected['newest']
            else:
                selection_budget = asyncio.timeout_at(catchup_deadline)
                try:
                    async with selection_budget:
                        pending = await tracking.pending_finals(WARRIORS_UNITED_GUILD_ID, clan_tag)
                        newest = await tracking.newest_ended(WARRIORS_UNITED_GUILD_ID, clan_tag)
                except TimeoutError:
                    if not selection_budget.expired():
                        raise
                    catchup_budget_exhausted = True
                    selection_budget_exhausted = True
                    # Use the pass's last selection for status only. Retrying a
                    # stalled read here would delay all later clans again.
                    status_selection = monitor_state.get('last_due_selection', {}).get(clan_tag, {})
                    pending = status_selection.get('pending', [])
                    newest = status_selection.get('newest')
                    backlog_hold = True
                    if not status_selection:
                        problem = problem or 'War source unavailable'
            final_wars = {key: war for key, war in {
                **{row['_id']: row['war'] for row in pending}, **final_wars
            }.items() if key not in failed_final_observations}
            ended_times = [utc(war['end_time']) for war in final_wars.values()]
            if newest is not None:
                ended_times.append(utc(newest['end_time']))
            newest_end = max(ended_times, default=None)
            held = {row['_id']: row for row in pending}
            oldest_held = next((row['_id'] for row in pending
                                if newest_end is not None and utc(row['war']['end_time']) < newest_end), None)
            if oldest_held is None:
                oldest_held = next((key for key, war in sorted(
                    final_wars.items(), key=lambda item: (utc(item[1]['end_time']), item[0]))
                    if newest_end is not None and utc(war['end_time']) < newest_end), None)
            attempted_backlog = None
            for key, war in sorted(final_wars.items(), key=lambda item: (utc(item[1]['end_time']), item[0])):
                if catchup_budget_exhausted:
                    break
                saved = held.get(key)
                due_at = saved.get('next_check_at') if saved else None
                if key not in current_final_keys and due_at is not None and utc(due_at) > datetime.now(timezone.utc):
                    continue
                backlog = newest_end is not None and utc(war['end_time']) < newest_end
                if backlog:
                    if due_only or key != oldest_held or clan_tag in monitor_state['backlog_attempted']:
                        continue
                    monitor_state['backlog_attempted'].add(clan_tag)
                    if key in held:
                        attempted_backlog = war
                else:
                    ordering_budget = None
                    try:
                        if due_only:
                            still_held = pending
                        else:
                            ordering_budget = asyncio.timeout_at(catchup_deadline)
                            async with ordering_budget:
                                still_held = await tracking.pending_finals(WARRIORS_UNITED_GUILD_ID, clan_tag)
                    except TimeoutError:
                        if ordering_budget is not None and ordering_budget.expired():
                            catchup_budget_exhausted = True
                            break
                        problem = problem or 'War processing failed'
                        backlog_hold = True
                        continue
                    if any(utc(row['war']['end_time']) < utc(war['end_time']) for row in still_held):
                        backlog_hold = True
                        continue
                budget = None
                try:
                    if backlog:
                        budget = asyncio.timeout_at(catchup_deadline)
                        async with budget:
                            r, c, d, s = await _finish_official_war(
                                tracking, store, WARRIORS_UNITED_GUILD_ID, war, notices=notices, dms=dms,
                                deferred_details=deferred_details, resolved_conflicts=resolved_conflicts,
                                already_observed=key in observed_finals)
                    else:
                        r, c, d, s = await _finish_official_war(
                            tracking, store, WARRIORS_UNITED_GUILD_ID, war, notices=notices, dms=dms,
                            deferred_details=deferred_details, resolved_conflicts=resolved_conflicts,
                            already_observed=key in observed_finals)
                    regular_count += r
                    cwl_count += c
                    deferred_count += d
                    skipped_count += s
                    if backlog:
                        backlog_finalized += r + c
                    else:
                        new_finalized += r + c
                except TimeoutError:
                    # Any durable rows remain committed. The existing idempotent
                    # finalization can resume on a later pass.
                    if budget is not None and budget.expired():
                        catchup_budget_exhausted = True
                        break
                    else:
                        problem = problem or 'War processing failed'
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    _log_scan_failure(error, clan_tag=clan_tag)
                    problem = 'War processing failed'
            remaining = (pending if selection_budget_exhausted else
                         await tracking.pending_finals(WARRIORS_UNITED_GUILD_ID, clan_tag))
            if attempted_backlog is not None:
                completed = await tracking.snapshot(WARRIORS_UNITED_GUILD_ID, attempted_backlog)
                if completed and completed.get('status') == 'finalized':
                    backlog_finalized = max(1, backlog_finalized)
            backlog_remaining = sum(newest_end is not None and utc(row['war']['end_time']) < newest_end
                                    for row in remaining)
            earlier_only = bool(deferred_details) and all(
                row.get('reason') == 'Earlier captured war pending' for row in deferred_details)
            if problem or (deferred_count and not earlier_only) or not regular_ok or not league_ok:
                await tracking.defer_due(WARRIORS_UNITED_GUILD_ID, clan_tag)
            await tracking.finish(WARRIORS_UNITED_GUILD_ID, clan_tag, started_at=started,
                                  regular_wars=regular_count, cwl_wars=cwl_count,
                                  deferred_accounts=deferred_count, skipped_wars=skipped_count,
                                  error=problem, current_war_state=current_state,
                                  private=private, deferred_details=deferred_details, resolved_conflicts=resolved_conflicts,
                                  backlog_remaining=backlog_remaining,
                                  backlog_finalized=backlog_finalized, backlog_hold=backlog_hold,
                                  count_pass=not due_only,
                                  catchup_budget_exhausted=catchup_budget_exhausted)
            if deferred_details:
                print(f'[strikes] deferred: {deferred_log(deferred_details)}')
            if notices is not None:
                try:
                    catchup = await tracking.catching_up(WARRIORS_UNITED_GUILD_ID, clan_tag)
                    await notices.store.record_check(
                        clan_tag, catching_up=catchup,
                        error=(problem or ('Unresolved accounts' if deferred_count and not catchup
                                           else 'War log private' if private
                                           else 'Earlier captured war pending' if backlog_remaining and not catchup
                                           else None)))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logging.getLogger(__name__).warning('Strike notice status unavailable')
            if not problem and not deferred_count and not private and not backlog_hold and not backlog_remaining:
                successful.add(clan_tag)
            print(f'[strikes] clan {clan_tag}: finalized new={new_finalized} '
                  f'finalized backlog={backlog_finalized} backlog remaining={backlog_remaining} '
                  f'seconds={time.monotonic() - clan_started:.2f}')
            if due_only:
                monitor_state['due_checked_clans'].add(clan_tag)
            checked += 1
            finalized_total += regular_count + cwl_count
        except asyncio.CancelledError:
            # A cancelled attempt must never mark this clan healthy.
            raise
        except Exception as error:
            _log_scan_failure(error, clan_tag=clan_tag)
            if started is not None:
                try:
                    await tracking.finish(
                        WARRIORS_UNITED_GUILD_ID, clan_tag, started_at=started,
                        error='War processing failed', current_war_state=current_state,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as tracking_error:
                    _log_scan_failure(tracking_error, clan_tag=clan_tag)
            try:
                if started is None:
                    await tracking.failed_begin(WARRIORS_UNITED_GUILD_ID, clan_tag, attempted_at, token=attempt_token)
                await tracking.defer_due(WARRIORS_UNITED_GUILD_ID, clan_tag)
            except asyncio.CancelledError:
                raise
            except Exception as tracking_error:
                _log_scan_failure(tracking_error, clan_tag=clan_tag)
            print(f'[strikes] clan {clan_tag}: finalized new={new_finalized} '
                  f'finalized backlog={backlog_finalized} backlog remaining={backlog_remaining} '
                  f'seconds={time.monotonic() - clan_started:.2f}')
            if due_only:
                monitor_state['due_checked_clans'].add(clan_tag)
            # A bad payload or failed clan must not starve the remaining clans.
            continue
    full_coverage = clan_tags is None or tracked_tags <= clan_tags
    if full_coverage and tracked_tags and len(forbidden_results) == len(tracked_tags):
        for clan_tag, started in forbidden_results:
            await tracking.finish(WARRIORS_UNITED_GUILD_ID, clan_tag, started_at=started,
                                  error='Clash API key/IP rejected', current_war_state='private')
    successful.difference_update(clan for clan, _ in forbidden_results)
    if clan_tags is None and not due_only:
        await _warm_weight_cache(mongo)
    if checked:
        rows = await tracking.rows(WARRIORS_UNITED_GUILD_ID,
                                   [clan for clan in clans if clan_tags is None or
                                    tag(clan['tag']) in clan_tags])
        behind = sum(row['status'] == 'behind' for row in rows)
        print(f'[strikes] pass: {checked} clans, {finalized_total} wars finalized, {behind} behind')
    if dms is not None:
        try:
            async with asyncio.timeout(30):
                await dms.recover(tracking, WARRIORS_UNITED_GUILD_ID)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).warning('Strike DM recovery unavailable')
    return successful


async def loop(mongo, bot, coc_client):
    tracking = StrikeTracking(mongo)
    ended_cache = {}
    monitor_state = {'roles': MonitorRoles(bot), 'backlog_attempted': set()}
    next_full = 0.0
    while True:
        due_started = None
        try:
            if time.monotonic() >= next_full:
                pending = await tracking.pending(WARRIORS_UNITED_GUILD_ID)
                monitor_state['backlog_attempted'].clear()
                monitor_state.setdefault('due_checked_clans', set()).clear()
                successful = await scan_once(mongo, bot, coc_client, ended_cache=ended_cache,
                                             monitor_state=monitor_state)
                for row in pending:
                    if row['clan_tag'] not in (successful or set()):
                        continue
                    await tracking.consume_retry(WARRIORS_UNITED_GUILD_ID,
                                                 row['clan_tag'], row['retry_requested_at'])
                next_full = time.monotonic() + POLL_SECONDS
            else:
                due_started = time.monotonic()
                pending = await tracking.pending(WARRIORS_UNITED_GUILD_ID)
                selection = await _due_selection(tracking)
                if selection is None:
                    await asyncio.sleep(15)
                    continue
                due = {clan for clan, item in selection.items() if item['due']}
                if pending or due:
                    wanted = {row['clan_tag'] for row in pending} | due
                    successful = await scan_once(mongo, bot, coc_client, clan_tags=wanted,
                                    ended_cache=ended_cache, monitor_state=monitor_state,
                                    due_only=True, due_selection=selection)
                    for row in pending:
                        if row['clan_tag'] not in (successful or set()):
                            continue
                        await tracking.consume_retry(WARRIORS_UNITED_GUILD_ID,
                                                     row['clan_tag'], row['retry_requested_at'])
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if due_started is not None:
                _log_due_failure(error, due_started)
            else:
                _log_scan_failure(error)
        await asyncio.sleep(15)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def started(event, mongo: MongoClient = lightbulb.di.INJECTED,
                  bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                  coc_client: coc.Client = lightbulb.di.INJECTED):
    global _task, _weight_warm_task
    _task = asyncio.create_task(loop(mongo, bot, coc_client), name='strike-war-monitor')
    _weight_warm_task = asyncio.create_task(_warm_weight_cache(mongo), name='strike-weight-warm')


@loader.listener(hikari.StoppingEvent)
async def stopped(event):
    global _task, _weight_warm_task, _weight_refresh_task
    tasks = [task for task in (_task, _weight_warm_task, _weight_refresh_task)
             if task is not None and not task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _task = None
    _weight_warm_task = None
    _weight_refresh_task = None


loader.command(strikes, guilds=[WARRIORS_UNITED_GUILD_ID])
