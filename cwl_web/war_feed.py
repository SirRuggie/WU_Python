"""Authorized HTTP adapters for synthetic war-feed previews and explicit writes."""

from utils.clan_directory import is_active_clan
from .clan_directory import overview_clan_tag
import asyncio
from datetime import datetime, timezone
from functools import partial
import json
from pathlib import Path
from uuid import UUID

import aiohttp
from aiohttp import web

from utils import war_feed as feed
from utils.war_feed_store import WarFeedStore, SettingsConflict, health, settings, validate
from .server_management import API, GUILD_ID, require_manage, mongo, discord
from .manage_clans import tag, public as public_clan
from .manage_operations import revision
from .war_reminders import channel, clan, json_value

EVENTS = {'preparation': 'prep', 'battle': 'battle', 'part2': 'part2',
          'full': 'full', 'cwl': 'cwl', 'ended': 'end'}
DUMPS = partial(json.dumps, default=json_value)


def candidate(body):
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='Check the war feed settings.')
    try:
        return validate(body.get('settings'))
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None


def event_key(body):
    value = body.get('event', 'battle')
    if not isinstance(value, str) or value not in EVENTS:
        raise web.HTTPBadRequest(text='Select a sample war.')
    return value


def board_public(row):
    if row is None:
        return None
    ids = [str(value) for value in row.get('message_ids', []) if value]
    channel_id = str(row.get('channel_id', ''))
    urls = [f'https://discord.com/channels/{GUILD_ID}/{channel_id}/{value}' for value in ids]
    return dict(state=row.get('state'), status=row.get('state'),
                created_at=row.get('created_at'), at=row.get('created_at'),
                channel_id=channel_id, message_ids=ids, urls=urls,
                url=urls[0] if urls else None, last_order=row.get('last_order', 0),
                parts=[{key: part[key] for key in ('state', 'hash', 'message_id', 'reposts') if key in part}
                       for part in row.get('parts', [])])


def sample_messages(row, event):
    data = feed.sample_snapshot(row.get('name') or 'Sample Clan', scenario=EVENTS[event])
    components = feed.serialize_board(feed.render_board(data))
    return [dict(flags=32768, components=part,
                 allowed_mentions=dict(parse=[], users=[], roles=[], replied_user=False),
                 footer='attachment://Gold_Footer.png' in json.dumps(part))
            for part in components]


async def read(request):
    await require_manage(request, 'clans')
    async with mongo(request) as db:
        store = WarFeedStore(db)
        row = await clan(request, store)
        config = await store.get_settings(row['tag'])
        history = await store.recent_boards(row['tag'])
        status = await store.get_status(row['tag'])
        latest = await store.latest_board(row['tag'])
    category, label, detail = health(config, status, latest, datetime.now(timezone.utc))
    return web.json_response(dict(settings=settings(config), revision=revision(config),
        history=[board_public(item) for item in history], status=status,
        health=dict(category=category, label=label, detail=detail)), dumps=DUMPS)


async def overview(request):
    await require_manage(request, 'clans')
    selected = overview_clan_tag(request)
    async with mongo(request) as db:
        rows = await WarFeedStore(db).family_overview(**({"clan_tag": selected} if selected else {}))
    now = datetime.now(timezone.utc)
    entries = []
    for row, config, status, latest in rows:
        category, label, detail = health(config, status, latest, now)
        entries.append(dict(clan=public_clan(row), settings=settings(config),
            revision=revision(config), health=dict(category=category, label=label, detail=detail),
            checked_at=(status or {}).get('checked_at'), last_delivery=board_public(latest)))
    return web.json_response(dict(clans=entries, generated_at=now), dumps=DUMPS)


async def validate_destinations(request, before, values):
    """Keep Off usable after a saved destination disappears.

    Revalidate changed destinations and every destination on a transition to On.
    An unchanged saved destination cannot prevent a revision-checked Off save.
    """
    previous = settings(before)
    enabling = values['enabled'] and not previous['enabled']
    for field in ('channel_id', 'cwl_channel_id'):
        if values[field] and (enabling or values[field] != previous[field]):
            await channel(request, values[field])


async def save(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    config = candidate(body)
    if set(body) != {'revision', 'settings'} or not isinstance(body['revision'], str):
        raise web.HTTPBadRequest(text='Reload the war feed form before saving.')
    async with mongo(request) as db:
        store = WarFeedStore(db)
        row = await clan(request, store)
        before = await store.get_settings(row['tag'])
        if body['revision'] != revision(before):
            raise web.HTTPConflict(text='War feed changed. Reload before saving.')
        await validate_destinations(request, before, config)
        try:
            await store.save_settings(row['tag'], before, config, actor['user_id'])
        except SettingsConflict:
            raise web.HTTPConflict(text='War feed changed. Reload before saving.') from None
    return await read(request)


async def preview(request):
    await require_manage(request, 'clans')
    from .app import _json
    body = await _json(request)
    candidate(body)
    event = event_key(body)
    async with mongo(request) as db:
        row = await clan(request, WarFeedStore(db))
    return web.json_response({'messages': sample_messages(row, event)})


async def test_send(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    config = candidate(body)
    event = event_key(body)
    try:
        request_id = str(UUID(body.get('request_id', '')))
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text='Reload the test form and try again.') from None
    destination = config['cwl_channel_id'] if event == 'cwl' else config['channel_id']
    await channel(request, destination)
    async with mongo(request) as db:
        store = WarFeedStore(db)
        row = await clan(request, store)
        if not is_active_clan(row):
            raise web.HTTPConflict(text='This clan is paused. Change its type before sending a test.')
        before = await store.get_settings(row['tag'])
        if body.get('revision') != revision(before):
            raise web.HTTPConflict(text='War feed changed. Reload before testing.')
        payloads = sample_messages(row, event)
        # Read the local asset before any send: a missing footer cannot leave a
        # partially delivered test merely because its final attachment failed.
        footer = (Path(__file__).resolve().parents[1] / 'assets/Gold_Footer.png').read_bytes()
        if not is_active_clan(await clan(request, store)):
            raise web.HTTPConflict(text='This clan is paused. Change its type before sending a test.')
        if not await store.claim_test(request_id, clan_tag=row['tag'], channel_id=destination,
                                      actor=actor['user_id']):
            raise web.HTTPConflict(text='This test was already submitted. Check the channel before sending another.')
        ids = []
        try:
            for payload in payloads:
                message = {key: value for key, value in payload.items() if key != 'footer'}
                if payload['footer']:
                    message['attachments'] = [{'id': 0, 'filename': 'Gold_Footer.png'}]
                    form = aiohttp.FormData()
                    form.add_field('payload_json', json.dumps(message), content_type='application/json')
                    form.add_field('files[0]', footer, filename='Gold_Footer.png', content_type='image/png')
                    sent = await discord(request, 'POST', f'/channels/{destination}/messages', data=form, allow_redirects=False)
                else:
                    sent = await discord(request, 'POST', f'/channels/{destination}/messages', json=message, allow_redirects=False)
                ids.append(str(sent['id']))
                if not await store.finish_test(request_id, message_ids=ids):
                    raise RuntimeError('Could not record the test delivery receipt.')
            if not await store.finish_test(request_id, state='sent', message_ids=ids):
                raise RuntimeError('Could not confirm the test delivery receipt.')
        except (Exception, asyncio.CancelledError):
            await asyncio.shield(store.finish_test(request_id, state='unconfirmed', message_ids=ids,
                detail='Discord did not confirm the full delivery. Check the channel before sending another test.'))
            raise
    urls = [f'https://discord.com/channels/{GUILD_ID}/{destination}/{value}' for value in ids]
    return web.json_response({'url': urls[0], 'urls': urls})


async def copy_targets(request):
    await require_manage(request, 'clans')
    async with mongo(request) as db:
        store = WarFeedStore(db)
        source = await clan(request, store)
        rows = await store.copy_targets()
    return web.json_response({'clans': [dict(tag=row['tag'], name=row['name'], type=row.get('type') or '',
        revision=revision(config), settings=settings(config))
        for row, config in rows if row['tag'] != source['tag']]})


def copy_body(body, source_tag):
    if (not isinstance(body, dict) or set(body) != {'revision', 'fields', 'targets'}
            or not isinstance(body['revision'], str) or body['fields'] != ['enabled']):
        raise web.HTTPBadRequest(text='Review the war feed copy first. Only On/Off can be copied.')
    targets = body['targets']
    if not isinstance(targets, list) or not 1 <= len(targets) <= 100:
        raise web.HTTPBadRequest(text='Select between 1 and 100 clans.')
    from .providers import tag as normalize_tag
    seen = set()
    for target in targets:
        if not isinstance(target, dict) or set(target) != {'tag', 'revision'} or not isinstance(target['revision'], str):
            raise web.HTTPBadRequest(text='Refresh the target clans before copying.')
        try:
            valid_tag = normalize_tag(target['tag'])
        except (ValueError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text='Select a valid target clan.') from None
        if valid_tag != target['tag'] or valid_tag in seen or valid_tag == source_tag:
            raise web.HTTPBadRequest(text='Select each other clan once.')
        seen.add(valid_tag)
    return targets


async def copy_settings(request):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    targets = copy_body(body, tag(request))
    results = []
    async with mongo(request) as db:
        store = WarFeedStore(db)
        source = await clan(request, store)
        config = await store.get_settings(source['tag'])
        if body['revision'] != revision(config):
            raise web.HTTPConflict(text='Source war feed changed. Review the copy again.')
        for target in targets:
            target_tag = target['tag']
            try:
                if not await store.clan(target_tag):
                    raise ValueError('Clan removed. Refresh the list.')
                before = await store.get_settings(target_tag)
                if target['revision'] != revision(before):
                    raise SettingsConflict
                values = settings(before)
                values['enabled'] = settings(config)['enabled'] and bool(values['channel_id'])
                await validate_destinations(request, before, values)
                await store.save_settings(target_tag, before, values, actor['user_id'])
                results.append(dict(tag=target_tag, ok=True,
                    message='Copied' if values['channel_id'] else 'Copied · Needs a channel · Off'))
            except SettingsConflict:
                results.append(dict(tag=target_tag, ok=False, message='Settings changed. Review this clan again.'))
            except (ValueError, web.HTTPBadRequest) as exc:
                results.append(dict(tag=target_tag, ok=False,
                    message=exc.text if isinstance(exc, web.HTTPException) else str(exc)))
            except Exception:
                import logging
                logging.getLogger(__name__).exception('War feed copy needs verification for %s', target_tag)
                results.append(dict(tag=target_tag, ok=False,
                    message='Could not confirm the save. Check this clan before retrying.'))
    return web.json_response({'results': results})


BASE = API + '/clans/{tag}/war-feed'
routes = [web.get(API + '/war-feed/overview', overview), web.get(BASE, read), web.put(BASE, save),
          web.get(BASE + '/copy', copy_targets), web.post(BASE + '/copy', copy_settings),
          web.post(BASE + '/preview', preview), web.post(BASE + '/test', test_send)]
