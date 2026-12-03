"""Staff HTTP adapter and dashboard-owned restart-safe home snapshot worker."""
import asyncio
import logging
import json
from datetime import datetime

from aiohttp import web

from utils import home_roster_service as service, home_roster_snapshots as storage
from utils.background import run_periodic
from utils import home_roster_returns as returns
from .mongo_client import get_client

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
    with store.read() as db:
        fill_jobs = storage.fill_due(db, now=now)
    for job in fill_jobs:
        claimed = await store.run_tx(lambda db: storage.claim_fill(db, job['season_id'], now=now))
        if claimed is None:
            continue
        def before_write():
            with store.read() as db:
                return storage.fill_current(db, claimed['season_id'], claimed['return_lists_attempts'],
                                            claimed['_member_revision'])
        try:
            mongo = app.get('server_management_mongo')
            if mongo is None:
                mongo = get_client(app)
            if mongo is None:
                raise RuntimeError('Return list settings are not connected')
            if not before_write():
                raise ValueError('The current home snapshot changed')
            with store.read() as db:
                rows = storage.players(db, claimed['season_id'])
                publication = db.execute('SELECT published_by FROM roster_publications WHERE season_id=? AND version=?',
                                         (claimed['season_id'], claimed['publication_version'])).fetchone()
                season = db.execute('SELECT label FROM seasons WHERE id=?', (claimed['season_id'],)).fetchone()
                binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (claimed['season_id'],)).fetchone()
            if publication is None:
                raise ValueError('Publishing staff identity unavailable')
            cycle = binding[0] if binding else datetime.strptime(season[0], '%B %Y').strftime('%Y-%m')
            directory = await app['providers'].home_roster_directory()
            if directory.get('status') != 'ok':
                raise ValueError('Family directory unavailable')
            names = {storage.clan_tag(row['tag']): row['name'] for row in directory['clans']
                     if str(row.get('type', '')).upper() == 'FWA'}
            progress = json.loads(claimed['return_lists_progress'])
            for home in sorted({row['clan_tag'] for row in rows}):
                if home in progress:
                    continue
                if home not in names:
                    raise ValueError('Snapshot FWA clan unavailable')
                players = await returns.linked_players([row for row in rows if row['clan_tag'] == home],
                                                       app['providers'].home_roster_links)
                if not before_write():
                    raise ValueError('The current home snapshot changed')
                async with asyncio.timeout(60):
                    result = await returns.fill_clan(mongo, home=home, name=names[home], players=players,
                                                    saved_by=int(publication[0]), cycle=cycle,
                                                    season_id=claimed['season_id'], before_write=before_write,
                                                    mutation_guard=store.member_season_guard)
                await store.run_tx(lambda db: storage.fill_progress(db, claimed['season_id'],
                                                                   claimed['return_lists_attempts'], home, result))
            await store.run_tx(lambda db: storage.finish_fill(db, claimed['season_id'],
                                                             claimed['return_lists_attempts'], now=now))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            LOG.warning('Home return list fill failed error=%s', type(error).__name__)
            await store.run_tx(lambda db: storage.finish_fill(db, claimed['season_id'],
                                                             claimed['return_lists_attempts'], error=error, now=now))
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
