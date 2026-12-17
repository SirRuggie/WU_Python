"""Authorized HTTP adapters for opt-in per-clan strike notices."""

from utils.clan_directory import is_active_clan
from .clan_directory import overview_clan_tag
from datetime import datetime, timezone
from functools import partial
import json
from uuid import UUID

from aiohttp import web

from utils import strike_notices as notices
from utils.strike_warning import warning_context
from utils.strike_notice_store import StrikeNoticeStore, SettingsConflict, health, revision, settings, validate
from .server_management import API, GUILD_ID, require_manage, mongo, discord
from .manage_clans import tag, public as public_clan
from .war_reminders import channel, clan, json_value
from .war_feed import copy_body as war_feed_copy_body
from .th_upgrade_alerts import snowflake

DUMPS = partial(json.dumps, default=json_value)


def candidate(body):
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='Check the strike notice settings.')
    try:
        return validate(body.get('settings'))
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None


def receipt_public(row):
    if row is None:
        return None
    state = row.get('state') if row.get('state') in ('sent', 'failed', 'claimed', 'uncertain', 'skipped') else 'uncertain'
    destination = snowflake(row.get('channel_id'))
    ids = [valid for item in row.get('message_ids', []) if (valid := snowflake(item))]
    urls = [f'https://discord.com/channels/{GUILD_ID}/{destination}/{item}' for item in ids] if destination else []
    return dict(state=state, status=state, test=row.get('test') is True,
                at=row.get('finished_at') or row.get('attempt_at'),
                detail=row.get('detail') or '', urls=urls, url=urls[0] if urls else None)


def sample_messages(row, **context):
    event, rows = notices.sample_notice(row, **context)
    parts = notices.serialize_notice(notices.render_notice(event, rows, test=True))
    return [dict(flags=32768, components=part,
                 allowed_mentions=dict(parse=[], users=[], roles=[], replied_user=False)) for part in parts]


async def read(request):
    await require_manage(request, 'clans')
    async with mongo(request) as db:
        store = StrikeNoticeStore(db)
        row = await clan(request, store)
        config = await store.get_settings(row['tag'])
        history = await store.recent_deliveries(row['tag'])
        tests = await store.recent_deliveries(row['tag'], test=True)
        status = await store.get_status(row['tag'])
        latest = await store.latest_delivery(row['tag'])
    category, label, detail = health(config, status, latest, datetime.now(timezone.utc))
    return web.json_response(dict(settings=settings(config), revision=revision(config),
        history=[receipt_public(item) for item in history], tests=[receipt_public(item) for item in tests],
        status=status, health=dict(category=category, label=label, detail=detail)), dumps=DUMPS)


async def overview(request):
    await require_manage(request, 'clans')
    selected = overview_clan_tag(request)
    async with mongo(request) as db:
        rows = await StrikeNoticeStore(db).family_overview(**({"clan_tag": selected} if selected else {}))
    now = datetime.now(timezone.utc)
    entries = []
    for row, config, status, latest in rows:
        category, label, detail = health(config, status, latest, now)
        entries.append(dict(clan=public_clan(row), settings=settings(config), revision=revision(config),
            checked_at=(status or {}).get('checked_at'), last_delivery=receipt_public(latest),
            last_posted_at=(status or {}).get('last_posted_at'),
            health=dict(category=category, label=label, detail=detail)))
    return web.json_response(dict(clans=entries, generated_at=now), dumps=DUMPS)


async def validate_destination(request, before, values):
    previous = settings(before)
    if values['channel_id'] and (values['enabled'] and not previous['enabled']
                               or values['channel_id'] != previous['channel_id']):
        await channel(request, values['channel_id'])


async def save(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    values = candidate(body)
    if set(body) != {'revision', 'settings'} or not isinstance(body['revision'], str):
        raise web.HTTPBadRequest(text='Reload strike notices before saving.')
    async with mongo(request) as db:
        store = StrikeNoticeStore(db)
        row = await clan(request, store)
        before = await store.get_settings(row['tag'])
        if body['revision'] != revision(before):
            raise web.HTTPConflict(text='Strike notices changed. Reload before saving.')
        await validate_destination(request, before, values)
        try:
            await store.save_settings(row['tag'], before, values, actor['user_id'])
        except SettingsConflict:
            raise web.HTTPConflict(text='Strike notices changed. Reload before saving.') from None
    return await read(request)


async def preview(request):
    await require_manage(request, 'clans')
    from .app import _json
    body = await _json(request)
    candidate(body)
    if set(body) != {'settings'}:
        raise web.HTTPBadRequest(text='Reload the sample preview.')
    async with mongo(request) as db:
        row = await clan(request, StrikeNoticeStore(db))
        context = await warning_context(db, GUILD_ID)
    return web.json_response(dict(messages=sample_messages(row, **context)))


async def test_send(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    values = candidate(body)
    if set(body) != {'settings', 'revision', 'request_id'} or not isinstance(body['revision'], str):
        raise web.HTTPBadRequest(text='Reload the strike notice test form.')
    try:
        request_id = str(UUID(body['request_id']))
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text='Reload the test form and try again.') from None
    await channel(request, values['channel_id'])
    async with mongo(request) as db:
        store = StrikeNoticeStore(db)
        row = await clan(request, store)
        if not is_active_clan(row):
            raise web.HTTPConflict(text='This clan is paused. Change its type before sending a test.')
        before = await store.get_settings(row['tag'])
        if body['revision'] != revision(before):
            raise web.HTTPConflict(text='Strike notices changed. Reload before testing.')
        from extensions.strike_notice_delivery import send_http_test
        receipt = await send_http_test(store, partial(discord, request), row,
                                       values['channel_id'], request_id, actor['user_id'])
    if receipt is None:
        raise web.HTTPConflict(text='This clan is paused. Change its type before sending a test.')
    public = receipt_public(receipt)
    if public['state'] != 'sent':
        raise web.HTTPConflict(text='This test was already submitted or delivery is unconfirmed. Check test history and the channel.')
    return web.json_response(public, dumps=DUMPS)


async def copy_targets(request):
    await require_manage(request, 'clans')
    async with mongo(request) as db:
        store = StrikeNoticeStore(db)
        source = await clan(request, store)
        rows = await store.family_overview()
    return web.json_response(dict(clans=[dict(tag=row['tag'], name=row['name'], type=row.get('type') or '',
        revision=revision(config), settings=settings(config))
        for row, config, _, _ in rows if row['tag'] != source['tag']]))


def copy_body(body, source_tag):
    try:
        return war_feed_copy_body(body, source_tag)
    except web.HTTPBadRequest as exc:
        raise web.HTTPBadRequest(text=exc.text.replace('war feed', 'strike notice')) from None


async def copy_settings(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    targets_body = await _json(request)
    targets = copy_body(targets_body, tag(request))
    results = []
    async with mongo(request) as db:
        store = StrikeNoticeStore(db)
        source = await clan(request, store)
        config = await store.get_settings(source['tag'])
        if targets_body['revision'] != revision(config):
            raise web.HTTPConflict(text='Source strike notices changed. Review the copy again.')
        for target in targets:
            target_tag = target['tag']
            try:
                if not await store.clan_exists(target_tag):
                    raise ValueError('Clan removed. Refresh the list.')
                before = await store.get_settings(target_tag)
                if target['revision'] != revision(before):
                    raise SettingsConflict
                values = settings(before)
                values['enabled'] = settings(config)['enabled'] and bool(values['channel_id'])
                await validate_destination(request, before, values)
                await store.save_settings(target_tag, before, values, actor['user_id'])
                results.append(dict(tag=target_tag, ok=True,
                    message='Copied' if values['channel_id'] else 'Copied · Needs a channel · Off'))
            except SettingsConflict:
                results.append(dict(tag=target_tag, ok=False, message='Settings changed. Review this clan again.'))
            except (ValueError, web.HTTPBadRequest) as exc:
                results.append(dict(tag=target_tag, ok=False,
                    message=exc.text if isinstance(exc, web.HTTPException) else str(exc)))
            except Exception:
                results.append(dict(tag=target_tag, ok=False,
                    message='Could not confirm the save. Check this clan before retrying.'))
    return web.json_response(dict(results=results))


BASE = API + '/clans/{tag}/strike-notices'
routes = [web.get(API + '/strike-notices/overview', overview), web.get(BASE, read), web.put(BASE, save),
          web.post(BASE + '/preview', preview), web.post(BASE + '/test', test_send),
          web.get(BASE + '/copy', copy_targets), web.post(BASE + '/copy', copy_settings)]
