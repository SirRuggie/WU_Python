"""Discord transport and restart-safe controls for the shared FWA plan service."""
import asyncio
import hashlib
from datetime import datetime, timezone
from types import SimpleNamespace

import coc
import hikari
import lightbulb
from urllib.parse import quote

from extensions.components import register_action
from utils.constants import WU_GOLD
from utils.emoji import Emojis
from utils.fwa_war_plan_auto import WarPlanAutomationStore, binding_key, cycle_key, war_token
from utils.fwa_war_plan_service import (GUILD, REP_CHANNEL, REP_ROLE, UNKNOWN,
    WarPlanPostingService, safe, same_war)
from utils.fwa_war_plan_store import WarPlanStore, capture_binding, clan_tag, instant
from utils.mongo import MongoClient

NO_MENTIONS = {'user_mentions': False, 'role_mentions': False, 'mentions_everyone': False}
_publish_locks = {}


def text(value):
    return hikari.impl.TextDisplayComponentBuilder(content=value)


def container(*parts):
    return [hikari.impl.ContainerComponentBuilder(accent_color=WU_GOLD, components=list(parts))]


def buttons(action, payload, *, cancel=False):
    row = hikari.impl.MessageActionRowBuilder()
    for outcome in ('win', 'lose', 'blacklisted', 'mismatch'):
        row.add_interactive_button(hikari.ButtonStyle.SECONDARY,
            f'{action}:{payload}|{outcome}', label=outcome.title())
    if cancel:
        row.add_interactive_button(hikari.ButtonStyle.SECONDARY, 'fwa_plan_cancel:', label='Cancel')
    return row


def picker(payload):
    return container(text('## Post plan\nSelect the war outcome.'), buttons('fwa_plan_pick', payload))


def repeat_guard(receipt, payload):
    name = 'Auto' if receipt.get('automatic') else safe(receipt.get('actor_name') or 'a clan rep', 40)
    stamp = int(instant(receipt['posted_at']).timestamp())
    row = hikari.impl.MessageActionRowBuilder()
    row.add_interactive_button(hikari.ButtonStyle.PRIMARY, f'fwa_plan_again:{payload}', label='Post again')
    row.add_interactive_button(hikari.ButtonStyle.SECONDARY, 'fwa_plan_cancel:', label='Cancel')
    return container(text(f"{receipt['outcome'].title()} plan already posted <t:{stamp}:R> by {name}."), row)


async def receipt_display(rest, guild, receipt):
    """Old immutable receipts have an actor ID but no saved display name."""
    if receipt.get('automatic') or receipt.get('actor_name'):
        return receipt
    try:
        member = await rest.fetch_member(int(guild), int(receipt['actor_id']))
        name = member.display_name
    except Exception:
        name = 'Unknown rep'
    return {**receipt, 'actor_name': name}


def decorate(components, binding):
    # Native templates always end in the My tasks / Wars action row.
    row = hikari.impl.MessageActionRowBuilder()
    payload = f"{clan_tag(binding['clan_tag']).lstrip('#')}|{war_token(binding)}"
    row.add_interactive_button(hikari.ButtonStyle.SECONDARY, f'fwa_plan_missed:{payload}',
        label='Missed last war', emoji=Emojis().star_empty.partial_emoji)
    for button in components[0].components[-1].components:
        row.add_component(button)
    parts = list(components[0].components)
    parts[-1] = row
    return [hikari.impl.ContainerComponentBuilder(accent_color=components[0].accent_color, components=parts)]


async def private(ctx, *, content=None, components=None):
    """Dispatcher acknowledges the source; only an EPHEMERAL follow-up gets data.

    Expired tokens raise; there is deliberately no public REST-edit fallback.
    """
    kwargs = {'flags': hikari.MessageFlag.EPHEMERAL, **NO_MENTIONS}
    if content is not None and len(content) > 1900:
        chunks, chunk = [], ''
        for line in content.splitlines(keepends=True):
            while len(line) > 1900:
                if chunk:
                    chunks.append(text(chunk))
                    chunk = ''
                chunks.append(text(line[:1900]))
                line = line[1900:]
            if len(chunk) + len(line) > 1900:
                chunks.append(text(chunk))
                chunk = ''
            chunk += line
        if chunk:
            chunks.append(text(chunk))
        # Components V2 also has a 4,000-character message-wide text budget.
        # Split unusually long lists into private follow-ups, never public edits.
        for index in range(0, len(chunks), 2):
            await ctx.interaction.execute(components=container(*chunks[index:index + 2]), **kwargs)
        return
    if content is not None:
        kwargs['content'] = content
    if components is not None:
        kwargs['components'] = components
    await ctx.interaction.execute(**kwargs)


def rep(ctx):
    member = getattr(ctx.interaction, 'member', None) or getattr(ctx, 'member', None)
    return bool(member and REP_ROLE in member.role_ids)


async def require_rep(ctx):
    if not rep(ctx):
        await private(ctx, content='You need the FWA Clan Rep role.')
        return False
    return True


def service(mongo, coc_client, rest, guild):
    async def send(**kwargs):
        destination = await rest.fetch_channel(kwargs['channel'])
        if int(getattr(destination, 'guild_id', 0)) != int(guild):
            raise ValueError('The announcement channel belongs to another server.')
        return await rest.create_message(**kwargs)
    return WarPlanPostingService(mongo, coc_client, send, decorate)


def alert_components(doc, *, ping=False):
    rows = list(doc.get('rows', {}).values())
    title = 'All plans posted' if rows and all(r['state'] == 'handled' for r in rows) else 'FWA war plans'
    page = max(0, min(int(doc.get('page', 0)), max(0, (len(rows) - 1) // 9)))
    parts = [text(f'## {title}' + (f'\n<@&{REP_ROLE}>' if ping else ''))]
    for row in rows[page * 9:(page + 1) * 9]:
        heading = f"**{safe(row['name'], 55)}** vs {safe(row['opponent'], 55)}"
        if row['state'] == 'handled':
            stamp = int(instant(row['handled_at']).timestamp())
            note = '\n' + safe(row['review_note'], 140) if row.get('review_note') else ''
            parts.append(text(heading + f"\n✅ {row['outcome'].title()} posted by {safe(row['handled_name'], 35)} <t:{stamp}:R>" + note))
        elif row['state'] in ('claimed', 'unknown'):
            parts.append(text(heading + '\nPost status unknown. Check the clan channel.'))
        else:
            payload = f"{doc['cycle']}|{row['clan']}|{war_token(row['binding'])}"
            parts.append(hikari.impl.SectionComponentBuilder(components=[text(heading +
                f"\n{safe(row['reason'], 140)}\n[Points page](https://points.fwafarm.com/clan?tag={quote(row['clan'], safe='')})")],
                accessory=hikari.impl.InteractiveButtonBuilder(style=hikari.ButtonStyle.PRIMARY,
                    custom_id=f'fwa_plan_open:{payload}', label='Post plan')))
    if len(rows) > 9:
        parts.append(text(f'Page {page + 1}/{(len(rows) + 8) // 9}'))
        nav = hikari.impl.MessageActionRowBuilder()
        for label, target, disabled in [('Previous', page - 1, page == 0),
                                        ('Next', page + 1, (page + 1) * 9 >= len(rows))]:
            nav.add_interactive_button(hikari.ButtonStyle.SECONDARY,
                f"fwa_plan_alert_page:{doc['cycle']}|{target}", label=label, is_disabled=disabled)
        parts.append(nav)
    return container(*parts)


async def publish_alert(mongo, rest, guild, cycle):
    store = WarPlanAutomationStore(mongo)
    lock = _publish_locks.setdefault((int(guild), str(cycle)), asyncio.Lock())
    async with lock:
        owner = await store.claim_publication(guild, cycle)
        if not owner:
            # Another publisher owns it, or an earlier send/edit is uncertain.
            # Ownership never expires: a timed-out request could still land.
            return
        for _ in range(20):
            doc = await store.cycle(guild, cycle)
            components = alert_components(doc)
            mid = doc.get('message_id')
            if not mid:
                def claim(d):
                    if d.get('publication_claimed'):
                        return None
                    d.update(publication_claimed=True, channel_id=REP_CHANNEL)
                    return d
                doc, won = await store.change(guild, cycle, claim)
                if not won:
                    return
                kwargs = dict(channel=REP_CHANNEL, components=components,
                    nonce=('r' if doc.get('recreated') else 'a') + owner[:23], **NO_MENTIONS)
                if not doc.get('recreated'):
                    # Components V2 cannot be combined with plain content.
                    kwargs.update(components=alert_components(doc, ping=True), role_mentions=[REP_ROLE])
                posted = await rest.create_message(**kwargs)
                await store.change(guild, cycle, lambda d: {**d, 'message_id': int(posted.id)})
                continue
            try:
                await rest.edit_message(REP_CHANNEL, mid, components=components, **NO_MENTIONS)
            except hikari.NotFoundError:
                def recreate(d):
                    if d.get('message_id') != mid or d.get('recreated'):
                        return None
                    d.update(message_id=None, publication_claimed=False, recreated=True)
                    return d
                doc, won = await store.change(guild, cycle, recreate)
                if won:
                    continue
                await store.release_publication(guild, cycle, owner, doc['revision'])
                return
            # A concurrent row update forces another edit before ownership is
            # released. Cross-process publishers cannot submit out-of-order edits.
            if await store.release_publication(guild, cycle, owner, doc['revision']):
                return
        raise ValueError('Rep alert is busy. Publication needs review.')


async def current(mongo, coc_client, clan):
    raw = await mongo.clans.find_one({'tag': clan_tag(clan)})
    if not raw:
        # Existing clan documents can omit the leading hash.
        raw = await mongo.clans.find_one({'tag': clan_tag(clan).lstrip('#')})
    if not raw or raw.get('type') != 'FWA':
        raise ValueError('FWA clan not found.')
    war = await coc_client.get_clan_war(clan_tag(raw['tag']))
    opponent = str(getattr(getattr(war, 'opponent', None), 'name', '') or '')
    async def observed(_clan):
        return war
    binding = await capture_binding(SimpleNamespace(get_clan_war=observed), raw['tag'], opponent)
    if not binding.get('bound'):
        raise ValueError('Current war data not available.')
    return raw, binding, war


async def settle_receipt(mongo, rest, guild, binding, receipt, *, review_note=None):
    store = WarPlanAutomationStore(mongo)
    receipt = await receipt_display(rest, guild, receipt)
    for doc in await store.cycles_for_war(guild, binding):
        await store.handled(guild, doc['cycle'], binding['clan_tag'], receipt['actor_id'],
            'Auto' if receipt.get('automatic') else receipt['actor_name'], receipt['outcome'],
            confirmed=True, expected_war=war_token(binding), receipt_id=receipt['message_id'],
            review_note=review_note, receipt_at=receipt['posted_at'])
        await publish_alert(mongo, rest, guild, doc['cycle'])


async def observe(mongo, coc_client, rest, bot_id, clan, *, battle=False, failure=False,
                  expected_key=None, reconcile=False):
    """Monitor entry: current authoritative binding gates stale stored verdicts."""
    raw, binding, war = await current(mongo, coc_client, clan)
    rec = await mongo.fwa_points.find_one({'_id': clan_tag(raw['tag']).lstrip('#')}) or {}
    key = binding_key(binding)
    if expected_key is not None and expected_key != key:
        return
    record_key = rec.get('coc_war_key')
    current_key = rec.get('current_war_key')
    if current_key and current_key != key:
        return
    if failure and expected_key is None and rec.get('last_attempt_war_key') != key:
        return
    cycle = cycle_key(rec, binding)
    store = WarPlanAutomationStore(mongo)
    delivery = await store.delivery(GUILD, binding)
    receipt = await WarPlanStore(mongo).latest(GUILD, binding)
    if receipt:
        await settle_receipt(mongo, rest, GUILD, binding, receipt)
        return
    if reconcile and not battle and not failure and not (rec.get('status') == 'caught_up' and record_key == key):
        if not delivery or delivery.get('state') != 'claimed':
            return
    config = await mongo.fwa_points.find_one({'_id': 'config'}) or {}
    reason = 'Page not updated' if failure or record_key != key else 'Unknown'
    if delivery and delivery.get('state') == 'claimed':
        reason = UNKNOWN
    if not failure and record_key == key and rec.get('opponent_active_fwa') is False:
        reason = 'Mismatch'
    if delivery and delivery.get('state') == 'claimed':
        reason = UNKNOWN
    blacklist_known = (rec.get('opponent_blacklisted') is True or
        (rec.get('opponent_blacklisted') is False and rec.get('opponent_blacklist_known') is True))
    outcome = 'blacklisted' if rec.get('opponent_blacklisted') is True else rec.get('our_outcome')
    eligible = (blacklist_known and not battle and not failure and rec.get('status') == 'caught_up' and record_key == key
                and (not current_key or current_key == key)
                and war.state in ('preparation', 'inWar')
                and rec.get('opponent_active_fwa') is not False
                and outcome in ('win', 'lose', 'blacklisted'))
    if eligible and config.get('auto_post_enabled', False) is True:
        try:
            result = await service(mongo, coc_client, rest, GUILD).post(guild=GUILD, clan=raw,
                opponent=binding['opponent_name'], outcome=outcome, actor=bot_id,
                actor_name='Auto', expected=binding, automatic=True)
            if result.state in ('sent', 'existing'):
                receipt = await WarPlanStore(mongo).latest(GUILD, binding)
                if receipt:
                    await settle_receipt(mongo, rest, GUILD, binding, receipt)
                return
            if result.state == 'partial':
                await store.add_row(GUILD, cycle, binding, name=raw.get('name', 'Clan'),
                    opponent=binding['opponent_name'], reason=result.review_note or 'Plan delivery needs review.')
                receipt = await WarPlanStore(mongo).latest(GUILD, binding)
                await settle_receipt(mongo, rest, GUILD, binding, receipt,
                                     review_note=result.review_note)
                return
            reason = 'Auto-post is off' if result.copy == 'Auto-post is off.' else UNKNOWN
        except ValueError:
            reason = 'Plan not posted. Check the current war, template and clan channel.'
    elif eligible and not (delivery and delivery.get('state') == 'claimed'):
        reason = 'Auto-post is off'
    if battle and war.state == 'inWar':
        reason = 'Battle day started' + ('. ' + UNKNOWN if delivery and delivery.get('state') == 'claimed' else '')
    await store.add_row(GUILD, cycle, binding, name=raw.get('name', 'Clan'),
        opponent=binding['opponent_name'], reason=reason)
    publication_error = None
    try:
        await publish_alert(mongo, rest, GUILD, cycle)
    except Exception as exc:
        publication_error = exc
    if battle and war.state == 'inWar':
        won = await store.claim_battle_ping(GUILD, binding)
        if won and not await WarPlanStore(mongo).latest(GUILD, binding):
            await rest.create_message(channel=REP_CHANNEL,
                content=f"<@&{REP_ROLE}> No war plan posted for {safe(raw.get('name', 'Clan'))} vs {safe(binding['opponent_name'])}. Post it ASAP.",
                role_mentions=[REP_ROLE], user_mentions=False, mentions_everyone=False,
                nonce='b' + hashlib.sha256(store.key(GUILD, binding).encode()).hexdigest()[:23])
    if publication_error is not None:
        raise publication_error


@register_action('fwa_plan_open', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def open_picker(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **_):
    if not await require_rep(ctx):
        return
    cycle, clan, token = action_id.split('|')
    row = await WarPlanAutomationStore(mongo).row(ctx.interaction.guild_id, cycle, clan)
    if not row or row.get('state') != 'open' or war_token(row['binding']) != token:
        await private(ctx, content='This plan is already handled or its status needs review.')
        return
    await private(ctx, components=picker(action_id))


@register_action('fwa_plan_alert_page', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def alert_page(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED, **_):
    if not await require_rep(ctx):
        return
    cycle, page = action_id.split('|')
    store = WarPlanAutomationStore(mongo)
    if not await store.cycle(ctx.interaction.guild_id, cycle):
        await private(ctx, content='This alert is no longer available.')
        return
    await store.change(ctx.interaction.guild_id, cycle, lambda d: {**d, 'page': max(0, int(page))})
    await publish_alert(mongo, ctx.interaction.app.rest, ctx.interaction.guild_id, cycle)
    await private(ctx, content='Alert page updated.')


@register_action('fwa_plan_pick', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def choose_plan(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                      coc_client: coc.Client = lightbulb.di.INJECTED, **_):
    if not await require_rep(ctx):
        return
    cycle, clan, token, outcome = action_id.split('|')
    if outcome not in ('win', 'lose', 'blacklisted', 'mismatch'):
        await private(ctx, content='Select a war outcome.')
        return
    guild, actor = int(ctx.interaction.guild_id), int(ctx.user.id)
    store = WarPlanAutomationStore(mongo)
    row = await store.row(guild, cycle, clan)
    if not row or war_token(row['binding']) != token:
        await private(ctx, content='This war changed. Open a new plan.')
        return
    raw, binding, _ = await current(mongo, coc_client, clan)
    if not same_war(row['binding'], binding):
        await private(ctx, content='This war changed. Open a new plan.')
        return
    name = ctx.member.display_name
    claimed_doc, won = await store.claim_row(guild, cycle, clan, token, actor, name)
    if not won:
        latest = await store.row(guild, cycle, clan)
        await private(ctx, content=f"Already posted by {safe(latest.get('handled_name') or 'another clan rep')}.")
        return
    claim_token = claimed_doc['rows'][clan_tag(clan).lstrip('#')]['claim_token']
    try:
        result = await service(mongo, coc_client, ctx.interaction.app.rest, guild).post(
            guild=guild, clan=raw, opponent=binding['opponent_name'], outcome=outcome,
            actor=actor, actor_name=name, expected=binding)
    except ValueError:
        await store.release_unsent_row(guild, cycle, clan, token, claim_token)
        await private(ctx, content='Plan not posted. Check the current war, template and clan channel.')
        return
    if result.state == 'existing':
        receipt = result.receipt
        await store.handled(guild, cycle, clan, receipt['actor_id'],
            'Auto' if receipt.get('automatic') else receipt.get('actor_name', 'a clan rep'),
            receipt['outcome'], confirmed=True, expected_war=token,
            claim_token=claimed_doc['rows'][clan_tag(clan).lstrip('#')]['claim_token'])
    else:
        await store.handled(guild, cycle, clan, actor, name, outcome, confirmed=result.state in ('sent', 'partial'),
            expected_war=token, claim_token=claimed_doc['rows'][clan_tag(clan).lstrip('#')]['claim_token'])
    await publish_alert(mongo, ctx.interaction.app.rest, guild, cycle)
    await private(ctx, content=result.copy or 'A plan is already posted. Check the clan channel.')


@register_action('fwa_plan_cancel', no_return=True, preload_state=False)
async def cancel(ctx, **_):
    if await require_rep(ctx):
        await private(ctx, content='Cancelled. Nothing was posted.')


@register_action('fwa_plan_again', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def post_again(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED, **_):
    from utils.component_state import get_state
    if not await require_rep(ctx):
        return
    state = await get_state(mongo, action_id)
    if (not state or state.get('guild_id') != int(ctx.interaction.guild_id)
            or state.get('user_id') != int(ctx.user.id)):
        await private(ctx, content='Open your own war plan command again.')
        return
    raw = await mongo.clans.find_one({'tag': state['clan']})
    try:
        result = await service(mongo, coc_client, ctx.interaction.app.rest,
            ctx.interaction.guild_id).post(guild=ctx.interaction.guild_id,
            clan=raw, opponent=state['opponent'], outcome=state['outcome'],
            actor=ctx.user.id, actor_name=ctx.member.display_name, expected=state['binding'],
            correction=state['receipt_id'])
        await private(ctx, content=result.copy or 'The plan changed. Open the command again.')
    except ValueError as exc:
        await private(ctx, content=str(exc))


@register_action('fwa_plan_copy', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def copy_plan(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                    coc_client: coc.Client = lightbulb.di.INJECTED, **_):
    from utils import fwa_war_content
    if not await require_rep(ctx):
        return
    clan, token, outcome = action_id.split('|')
    raw, binding, _ = await current(mongo, coc_client, clan)
    if war_token(binding) != token:
        await private(ctx, content='The current war changed. Open the command again.')
        return
    template = await fwa_war_content.load_template(mongo, int(ctx.interaction.guild_id), outcome)
    _, copy = fwa_war_content.render_template(template, opponent=binding['opponent_name'],
        author=ctx.member.display_name, clan_role_id=raw.get('role_id', 0), fwa_rep_role_id=REP_ROLE)
    await private(ctx, content=copy)


@register_action('fwa_plan_missed', no_return=True, preload_state=False)
@lightbulb.di.with_di
async def missed(ctx, action_id, mongo: MongoClient = lightbulb.di.INJECTED,
                 coc_client: coc.Client = lightbulb.di.INJECTED, **_):
    from utils.fwa_missed_last_war import missed_last_war
    clan, token = action_id.split('|')
    value = await missed_last_war(mongo, coc_client, int(ctx.interaction.guild_id), clan, token)
    await private(ctx, content=value)
