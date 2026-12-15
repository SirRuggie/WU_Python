"""Read-only staff view of the existing Town Hall alert receipts."""

from utils.clan_directory import AWAITING
from .clan_directory import overview_clan_tag
from datetime import datetime, timezone

from aiohttp import web

from utils.th_upgrade_alerts import ThUpgradeAlertStore
from utils.ints import strict_int
from .manage_clans import tag
from .server_management import API, GUILD_ID, require_manage, mongo


def snowflake(value):
    """Reject malformed stored IDs before placing them in a URL or response."""
    if isinstance(value, bool):
        return ''
    text = str(value) if isinstance(value, (str, int)) else ''
    return text if 15 <= len(text) <= 22 and text.isascii() and text.isdecimal() and int(text) > 0 else ''


def timestamp(value):
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def alert_public(row):
    if row is None:
        return None
    state = row.get('state') if row.get('state') in ('sent', 'failed', 'claimed') else 'claimed'
    channel_id, message_id = snowflake(row.get('channel_id')), snowflake(row.get('message_id'))
    url = (f'https://discord.com/channels/{GUILD_ID}/{channel_id}/{message_id}'
           if state == 'sent' and channel_id and message_id else None)
    player_tag = row.get('player_tag') if isinstance(row.get('player_tag'), str) else ''
    name = row.get('player_name')
    level = row.get('town_hall')
    return {
        'player_tag': player_tag, 'player_name': name if isinstance(name, str) and name.strip() else player_tag,
        'town_hall': int(level) if strict_int(level) and level > 0 else None,
        'state': state, 'ping_kind': row.get('ping_kind') if row.get('ping_kind') in ('user', 'rep_role') else None,
        'claimed_at': timestamp(row.get('claimed_at')), 'sent_at': timestamp(row.get('sent_at')),
        'failed_at': timestamp(row.get('failed_at')), 'message_url': url,
    }


async def overview(request):
    await require_manage(request, 'clans')
    selected = overview_clan_tag(request)
    async with mongo(request) as db:
        store = ThUpgradeAlertStore(db)
        clans, unavailable = [], []
        if selected:
            row = await db.clans.find_one({'tag': selected})
            rows = [row] if row else []
        else:
            rows = await store.active_fwa_clans()
        for row in rows:
            entry = {
                'tag': row['tag'], 'name': row.get('name') or row['tag'], 'type': row.get('type'),
                'chat_channel_id': snowflake(row.get('chat_channel_id')),
                'last_alert': alert_public(await store.latest_alert(row['tag'])),
            }
            try:
                from utils.clan_log_settings import settings, revision
                config = await store.get_settings(row['tag'])
                entry.update(settings=settings(config), revision=revision(config))
            except Exception:
                entry.update(settings=None, revision=None)
                unavailable.append(row['tag'])
            clans.append(entry)
    return web.json_response({'clans': clans, 'unavailable': unavailable, 'generated_at': datetime.now(timezone.utc).isoformat()})


async def recent(request):
    await require_manage(request, 'clans')
    clan_tag = tag(request)
    async with mongo(request) as db:
        store = ThUpgradeAlertStore(db)
        row = await db.clans.find_one({'tag': clan_tag})
        if not row or (row.get('type') != AWAITING and await store.active_fwa_clan(clan_tag) is None):
            raise web.HTTPNotFound(text='This active FWA clan is no longer available.')
        alerts = await store.recent_alerts(clan_tag)
        row = await db.clans.find_one({'tag': clan_tag})
        if not row or (row.get('type') != AWAITING and await store.active_fwa_clan(clan_tag) is None):
            raise web.HTTPNotFound(text='This active FWA clan is no longer available.')
    return web.json_response({'alerts': [alert_public(row) for row in alerts]})


async def save(request):
    from .clan_log_settings import save_clan_setting
    return await save_clan_setting(request, ThUpgradeAlertStore, 'TH upgrades')


async def lifecycle(app):
    """Install the single approved index before serving dashboard requests."""
    db = app.get('dashboard_mongo')
    if db is not None:
        await ThUpgradeAlertStore(db).ensure_indexes()
    yield


routes = [
    web.get(API + '/th-upgrade-alerts/overview', overview),
    web.put(API + '/th-upgrade-alerts/{tag}', save),
    web.get(API + '/th-upgrade-alerts/{tag}/recent', recent),
]
