"""HTTP boundary for explicit revision-checked per-clan automation settings."""
from aiohttp import web
from utils.clan_log_settings import SettingsConflict, settings, revision, validate
from utils.player_activity_polling import active_clan
from .manage_clans import tag
from .server_management import require_manage, mongo, GUILD_ID


async def save_clan_setting(request, store_type, label):
    actor = await require_manage(request, 'clans', write=True)
    from .app import _json
    body = await _json(request)
    try:
        if not isinstance(body, dict) or set(body) != {'revision', 'settings'} or not isinstance(body['revision'], str):
            raise ValueError('Reload the clan log before saving.')
        values = validate(body['settings'])
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from None
    clan_tag = tag(request)
    async with mongo(request) as db:
        row = await db.clans.find_one({'tag': clan_tag})
        if (not row or row.get('type') != 'FWA' or not active_clan(row)
                or row.get('guild_id') is not None and str(row['guild_id']) != str(GUILD_ID)):
            raise web.HTTPNotFound(text='This active FWA clan is no longer available.')
        store = store_type(db)
        before = await store.get_settings(clan_tag)
        if body['revision'] != revision(before):
            return web.json_response({'error': f'{label} changed. Review the current setting.',
                                      'settings': settings(before), 'revision': revision(before)}, status=409)
        try:
            saved = await store.save_settings(clan_tag, before, values, actor['user_id'],
                                             history_context=(row, actor))
        except SettingsConflict:
            current = await store.get_settings(clan_tag)
            return web.json_response({'error': f'{label} changed. Review the current setting.',
                                      'settings': settings(current), 'revision': revision(current)}, status=409)
    response = web.json_response({'settings': settings(saved), 'revision': revision(saved)})
    response.headers['Cache-Control'] = 'no-store'
    return response
