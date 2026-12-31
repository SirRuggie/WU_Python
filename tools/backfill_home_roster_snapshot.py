"""Backfill only December 2026 home rosters; preview without writes by default."""
import argparse
import asyncio
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import home_roster_snapshots as storage
from utils.home_roster_service import collect

CUTOFF = datetime(2026, 12, 2, tzinfo=timezone.utc)


async def run(path, season_id, providers, *, apply=False, durability=None, all_war_players=False):
    path = Path(path).expanduser().resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        storage.validate_backfill_season(db, season_id, allow_missing_schema=True)
        hosts = storage.hosting_clans(db, season_id)
    async with asyncio.timeout(90):
        rows, home_clans = await collect(providers, CUTOFF, war_only=True, with_clans=True, all_war_players=all_war_players, hosting_clans=hosts)
    result = {'season_id': season_id, 'cutoff': CUTOFF.isoformat(), 'applied': False, 'all_war_players': all_war_players, **storage.summary(rows)}
    result['clans'] = {home: result['clans'].get(home, 0) for home in home_clans}
    if apply:
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                if durability is not None:
                    from utils.cwl_dashboard_state import encode, canonical_image_sha256
                    document = durability.acquire()
                    if encode(db)['sha256'] != canonical_image_sha256(
                            document, getattr(durability, 'collection', None)):
                        raise ValueError('Local dashboard differs from its current recovery checkpoint')
                storage.backfill(db, season_id, rows)
                if storage.summary(storage.players(db, season_id)) != storage.summary(rows):
                    raise ValueError('Home snapshot readback differs')
                if durability is not None:
                    durability.publish(db)
                try:
                    db.commit()
                except Exception:
                    if durability is not None:
                        durability.poisoned = True
                    raise
            except BaseException:
                db.rollback()
                raise
        result['applied'] = True
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--season', type=int, required=True)
    parser.add_argument('--db', default=os.getenv('CWL_WEB_DB_PATH'))
    parser.add_argument('--all-war-players', action='store_true', help='December only: keep every last-war player from FWA clans')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    if args.season < 1 or not args.db:
        parser.error('A positive season and --db or CWL_WEB_DB_PATH are required')
    from cwl_web.providers import LiveProviders
    from utils.cwl_dashboard_state import MongoDashboardState, database_lock
    providers = LiveProviders()

    async def execute(durability):
        try:
            return await run(args.db, args.season, providers, apply=args.apply, durability=durability, all_war_players=args.all_war_players)
        finally:
            await providers.close()
    durability = None
    try:
        with database_lock(args.db) if args.apply else nullcontext():
            if args.apply:
                durability = MongoDashboardState.open(os.getenv('MONGODB_URI', ''))
            result = asyncio.run(execute(durability))
    except Exception as error:
        print(json.dumps({'status': 'failed', 'error_class': type(error).__name__}))
        return 1
    finally:
        if durability is not None:
            durability.close()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
