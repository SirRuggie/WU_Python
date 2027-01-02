"""Authenticated HTTP adapters for the shared Lazy CWL reminder settings."""
from datetime import datetime, timezone
from functools import partial
import json
from pathlib import Path
from uuid import UUID

import aiohttp
from aiohttp import web

from utils.cwl_dashboard_state import DashboardDurabilityError, lazy_hosting_clans
from utils.lazy_cwl_reminder_store import LazyCwlReminderStore, SettingsConflict, settings, validate
from utils.war_reminder_health import health
from .manage_operations import revision
from .server_management import API, GUILD_ID, discord, mongo, require_manage
from .war_reminder_samples import test_messages
from .war_reminders import channel, event_key, json_value

FIELDS = {'enabled', 'channel_id', 'minutes', 'war_started'}
CONFLICT = 'Lazy CWL reminders changed. Refresh to see the latest.'
UNCERTAIN = 'Discord did not confirm the full delivery. Check the channel before sending another test.'
MISSED_REASONS = {'Maintenance', 'Account links', 'Channel', 'Clash', 'Dashboard data', 'Not running'}


def candidate(body):
    if not isinstance(body, dict) or not isinstance(body.get('settings'), dict) or set(body['settings']) != FIELDS:
        raise web.HTTPBadRequest(text='Check the Lazy CWL reminder settings.')
    try:
        values = validate(body['settings'])
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None
    return {key: values[key] for key in FIELDS}


async def body_object(request):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        raise web.HTTPBadRequest(text='Check the request body.') from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text='Check the request body.')
    return body


def public_delivery(row):
    if not row:
        return None
    result = {key: row.get(key) for key in ('status', 'at', 'event', 'url')}
    if row.get('status') == 'missed':
        reason = row.get('reason') or row.get('detail')
        result['detail'] = (reason if isinstance(reason, str) and reason in MISSED_REASONS
                            else 'Could not send this reminder.')
        due = row.get('scheduled_at')
        if isinstance(due, datetime):
            result['scheduled_at'] = due
    return result


async def response(request, db):
    store = LazyCwlReminderStore(db)
    config = await store.get_settings()
    history = await store.history(limit=20)
    try:
        current = await request.app['store'].run_read(lazy_hosting_clans)
    except DashboardDurabilityError:
        current = None
    names = {row['tag']: row['name'] for row in current['clans']} if current else {}
    own = await store.own_reminders_enabled(list(names)) if names else set()
    clans = []
    now = datetime.now(timezone.utc)
    for tag, name in names.items():
        state = await store.get_status(tag)
        latest = await store.latest_scheduled_delivery(tag)
        missed = await store.active_missed_delivery(tag, state, now)
        category, _, detail = health(config, state, latest, now)
        if missed is not None:
            latest = missed
            category, detail = 'attention', public_delivery(missed)['detail']
        category = {'tracking': 'ok', 'pending': 'waiting', 'not_configured': 'off',
                    'maintenance': 'waiting'}.get(category, category)
        if tag in own and missed is None:
            category, detail = 'off', 'Uses its own war reminders.'
        clans.append(dict(tag=tag, name=name, own_reminders=tag in own, health=category,
                          detail=detail, checked_at=(state or {}).get('checked_at'),
                          war_end=(state or {}).get('war_end'), latest=public_delivery(latest)))
    updated_by_name = None
    actor = (config or {}).get('updated_by')
    if actor:
        from .providers import ProviderUnavailable
        try:
            actors = await request.app['providers'].home_roster_member_names([str(actor)])
            updated_by_name = actors.get(str(actor))
        except ProviderUnavailable:
            pass
    result = dict(settings=settings(config), revision=revision(config),
                  updated_at=(config or {}).get('updated_at'), updated_by_name=updated_by_name,
                  season=None if current is None else dict(id=current['season_id'], label=current['label'], cycle=current['cycle']),
                  season_error='The current Lazy CWL season could not be loaded. Try again shortly.' if current is None else None,
                  clans=clans, history=[dict(clan_tag=row.get('clan_tag'),
                      clan_name=row.get('clan_name') or names.get(row.get('clan_tag')) or 'Lazy CWL clan',
                      **public_delivery(row), test=row.get('test') is True,
                      **({} if row.get('status') == 'missed' else {'detail': row.get('detail') or ''})) for row in history])
    return web.json_response(result, dumps=partial(json.dumps, default=json_value))


async def read(request):
    await require_manage(request, 'cwl')
    async with mongo(request) as db:
        return await response(request, db)


async def save(request):
    actor = await require_manage(request, 'cwl', write=True)
    body = await body_object(request)
    values = candidate(body)
    if values['channel_id']:
        await channel(request, values['channel_id'])
    async with mongo(request) as db:
        store = LazyCwlReminderStore(db)
        before = await store.get_settings()
        if body.get('revision') != revision(before):
            raise web.HTTPConflict(text=CONFLICT)
        try:
            await store.save_settings(values, (before or {}).get('version', 0), str(actor['user_id']))
        except SettingsConflict:
            raise web.HTTPConflict(text=CONFLICT) from None
        return await response(request, db)


async def selected_clan(request, body):
    try:
        current = await request.app['store'].run_read(lazy_hosting_clans)
    except DashboardDurabilityError:
        raise web.HTTPBadRequest(text='Select a Lazy clan.') from None
    value = body.get('clan_tag')
    if not isinstance(value, str):
        raise web.HTTPBadRequest(text='Select a Lazy clan.')
    for clan in current['clans']:
        if clan['tag'] == value:
            return clan
    raise web.HTTPBadRequest(text='Select a Lazy clan.')


async def samples(request, clan, config, event, body, actor):
    for key in ('mine', 'mention_me'):
        if type(body.get(key, False)) is not bool:
            raise web.HTTPBadRequest(text='Check the test options.')
    options = {'use_my_accounts': body.get('mine', False), 'mention_me': body.get('mention_me', False)}
    return await test_messages(request, clan, {**config, 'audience': 'remaining'}, event,
                               options, actor, attack_limit=1)


async def preview(request):
    actor = await require_manage(request, 'cwl')
    body = await body_object(request)
    config = candidate(body)
    event = event_key(body)
    # Preview never mentions a real member; the actual test has its own explicit choice.
    body = {**body, 'mention_me': False}
    clan = await selected_clan(request, body)
    payloads = await samples(request, clan, config, event, body, actor)
    return web.json_response({'messages': payloads})


async def test_send(request):
    actor = await require_manage(request, 'cwl', write=True)
    body = await body_object(request)
    config = candidate(body)
    event = event_key(body)
    try:
        submission = str(UUID(body.get('submission_id', '')))
    except (ValueError, TypeError, AttributeError):
        raise web.HTTPBadRequest(text='Reload the test form and try again.') from None
    async with mongo(request) as db:
        store = LazyCwlReminderStore(db)
        clan = await selected_clan(request, body)
        await channel(request, config['channel_id'])
        payloads = await samples(request, clan, config, event, body, actor)
        key = 'lazy:test:' + submission
        if not await store.claim_delivery(key, at=datetime.now(timezone.utc), event=event,
                channel_id=config['channel_id'], status='sending', test=True, actor=str(actor['user_id']),
                clan_tag=clan['tag'], clan_name=clan['name']):
            raise web.HTTPConflict(text='This test was already submitted. Check delivery history before sending another.')
        urls = []
        try:
            for payload in payloads:
                message = {key: value for key, value in payload.items() if key != 'footer'}
                if payload.get('footer'):
                    message['attachments'] = [{'id': 0, 'filename': 'Gold_Footer.png'}]
                    form = aiohttp.FormData()
                    form.add_field('payload_json', json.dumps(message), content_type='application/json')
                    form.add_field('files[0]', (Path(__file__).resolve().parents[1] / 'assets/Gold_Footer.png').read_bytes(),
                                   filename='Gold_Footer.png', content_type='image/png')
                    sent = await discord(request, 'POST', f"/channels/{config['channel_id']}/messages", data=form)
                else:
                    sent = await discord(request, 'POST', f"/channels/{config['channel_id']}/messages", json=message)
                urls.append(f"https://discord.com/channels/{GUILD_ID}/{config['channel_id']}/{sent['id']}")
                await store.finish_delivery(key, urls=list(urls))
            await store.finish_delivery(key, status='sent', url=urls[0], urls=list(urls))
        except Exception:
            await store.finish_delivery(key, status='uncertain', urls=list(urls), detail=UNCERTAIN)
            return web.json_response(dict(status='uncertain', urls=urls, detail=UNCERTAIN, clan_name=clan['name']))
    return web.json_response(dict(status='sent', urls=urls, detail='Test reminder sent.', clan_name=clan['name']))


BASE = API + '/lazy-cwl-reminders'
routes = [web.get(BASE, read), web.put(BASE, save),
          web.post(BASE + '/preview', preview), web.post(BASE + '/test', test_send)]
