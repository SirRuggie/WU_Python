"""Read-only clan summaries of durable FWA war-plan automation claims."""
from datetime import datetime, timezone

from aiohttp import web

from utils.fwa_war_plan_auto import WarPlanAutomationStore
from .server_management import API, GUILD_ID, allowed, mongo, require_manage
from .th_upgrade_alerts import snowflake, timestamp


async def overview(request):
    actor = await require_manage(request, 'clans')
    async with mongo(request) as db:
        store = WarPlanAutomationStore(db)
        result = await store.overview(GUILD_ID)
        if actor.get('permissions', 0) & 8 and await allowed(actor, 'fwa_points', db):
            try:
                result['auto_post'] = await store.auto_post_enabled()
            except Exception:
                result['unavailable'].append('auto_post')
    for clan in result['clans']:
        clan['channel_id'] = snowflake(clan['channel_id'])
        clan['updated_at'] = timestamp(clan['updated_at'])
        clan['sent_at'] = timestamp(clan['sent_at'])
    result.update(window_days=30, generated_at=datetime.now(timezone.utc).isoformat())
    response = web.json_response(result)
    response.headers['Cache-Control'] = 'no-store'
    return response


routes = [web.get(API + '/fwa-war-plans/overview', overview)]
