"""Staff HTTP adapter and dashboard-owned restart-safe home snapshot worker."""
import asyncio
import logging

from aiohttp import web

from utils import home_roster_service as service, home_roster_snapshots as storage
from utils.background import run_periodic

LOG = logging.getLogger(__name__)


async def advance(app, *, now=None):
    store = app['store']
    with store.read() as db:
        jobs = storage.due(db, now=now)
    complete = True
    for job in jobs:
        claimed = await store.run_tx(lambda db: storage.claim(db, job['season_id'], now=now))
        if claimed is None:
            continue
        try:
            with store.read() as db:
                hosts = storage.hosting_clans(db, claimed['season_id'])
            async with asyncio.timeout(90):
                rows = await service.collect(app['providers'], claimed['requested_at'], hosting_clans=hosts)
            await store.run_tx(lambda db: storage.save(db, claimed['season_id'], rows,
                                                      attempt=claimed['attempts'], now=now))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            LOG.warning('Home roster snapshot attempt failed error=%s', type(error).__name__)
            await store.run_tx(lambda db: storage.retry(db, claimed['season_id'], claimed['attempts'], error, now=now))
            complete = False
    return complete


async def lifecycle(app):
    wake = asyncio.Event()
    app['home_roster_wake'] = wake

    async def worker():
        while True:
            wake.clear()
            await run_periodic('dashboard-home-roster', lambda: advance(app), 30, once=True, logger=LOG)
            try:
                await asyncio.wait_for(wake.wait(), timeout=30)
            except TimeoutError:
                pass

    task = asyncio.create_task(worker(), name='home-roster-snapshots')
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def listing(request):
    from .app import _require, _sid, _season, _store, _fail
    _require(request, 'editor')
    sid = _sid(request)
    if set(request.query) != {'clan'}:
        _fail(400, 'Select an FWA clan')
    try:
        home = storage.clan_tag(request.query['clan'])
    except ValueError:
        _fail(400, 'Select an FWA clan')
    with _store(request).read() as db:
        _season(db, sid)
        snapshot = storage.get(db, sid)
        rows = storage.players(db, sid, home) if snapshot and snapshot['status'] == 'saved' else []
        hosts = storage.hosting_clans(db, sid) if snapshot and snapshot['status'] == 'saved' else []
    result = {'snapshot': snapshot, 'clan_tag': home, 'players': []}
    if snapshot and snapshot['status'] == 'saved':
        try:
            async with asyncio.timeout(30):
                result.update(await service.view(request.app['providers'], home, rows, hosting_clans=hosts))
        except ValueError:
            _fail(503, 'Home roster sources unavailable. Try again shortly.')
        except Exception:
            _fail(503, 'Home roster sources unavailable. Try again shortly.')
    return web.json_response(result, headers={'Cache-Control': 'no-store'})


routes = [web.get('/api/cwl/seasons/{season_id}/home-roster', listing)]
