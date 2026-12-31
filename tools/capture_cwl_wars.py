"""Capture saved December 2026 Main league wars; dry-run unless --apply.

Use --db or CWL_WEB_DB_PATH for the existing dashboard database. The apply
operator must hold the dashboard maintenance lock and publishes through its
existing Mongo recovery checkpoint. Run only after the 355 schema is deployed.
"""

import argparse
import asyncio
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cwl_web.providers import LiveProviders, ProviderUnavailable
from utils.cwl_bonus_allowance import AllowanceStore
from utils.cwl_dashboard_state import MongoDashboardState, database_lock, encode, canonical_image_sha256

MONTH = '2026-12'


class CaptureStopped(Exception):
    """An apply stopped after an operation whose durable result needs review."""

    def __init__(self, summary):
        super().__init__('Capture stopped; inspect the recorded per-war states')
        self.summary = summary


def _connect(path, *, writable=False):
    db = sqlite3.connect(path.as_uri() + ('?mode=rw' if writable else '?mode=ro'),
                         uri=True, isolation_level=None, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    if not writable:
        db.execute('PRAGMA query_only=ON')
    return db


def _selection(db):
    seasons = [row['season_id'] for row in db.execute(
        'SELECT season_id FROM participation_sync_settings WHERE cycle=? ORDER BY season_id',
        (MONTH,),
    )]
    if not seasons:
        raise ValueError('No saved December season')
    sources, existing = {}, set()
    for sid in seasons:
        owner = AllowanceStore(db, sid, MONTH)
        for tag, source in owner.saved_war_sources(pool='main').items():
            sources[(sid, tag)] = source
        existing.update((sid, tag) for tag in owner.existing_war_detail_tags())
    return sources, existing


def _status(sid, tag, status, *, error_class=None):
    result = {'season_id': sid, 'war_tag': tag, 'status': status}
    if error_class:
        result['error_class'] = error_class
    return result


def _summary(records, *, apply):
    states = ('already saved', 'would insert', 'inserted', 'not served',
              'failed', 'unconfirmed', 'not attempted')
    counts = {state: sum(row['status'] == state for row in records) for state in states}
    return {
        'season': MONTH, 'pool': 'main', 'mode': 'apply' if apply else 'dry run',
        'counts': counts, 'wars': records,
        'exit_code': 2 if any(counts[state] for state in
                              ('failed', 'not served', 'unconfirmed', 'not attempted')) else 0,
    }


async def _fetch(providers, tags):
    semaphore = asyncio.Semaphore(3)

    async def one(tag):
        async with semaphore:
            try:
                return tag, await asyncio.wait_for(providers.league_war(tag), timeout=10), None
            except ProviderUnavailable as error:
                return tag, None, ('not served' if getattr(error, 'status_code', None) == 404
                                   else 'failed', type(error).__name__)
            except Exception as error:
                return tag, None, ('failed', type(error).__name__)

    return {tag: (war, error) for tag, war, error in await asyncio.gather(
        *(one(tag) for tag in sorted(tags))
    )}


def _apply_one(path, sid, tag, war, source, original_sources, durability, checkpoint):
    with closing(_connect(path, writable=True)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            current_sources, existing = _selection(db)
            if current_sources != original_sources:
                raise ValueError('Saved December source changed during capture')
            if (sid, tag) in existing:
                db.rollback()
                return False, checkpoint
            if durability is not None:
                if checkpoint is None:
                    document = durability.acquire()
                    checkpoint = canonical_image_sha256(
                        document, getattr(durability, 'collection', None))
                if encode(db)['sha256'] != checkpoint:
                    raise ValueError('Local dashboard differs from its recovery checkpoint')
            inserted = AllowanceStore(db, sid, MONTH).insert_war_details(
                tag, war, expected_side_tags=source['side_tags'],
                expected_team_size=source['team_size'],
            )
            if inserted and durability is not None:
                durability.publish(db)
                checkpoint = encode(db)['sha256']
            try:
                db.commit()
            except BaseException:
                if durability is not None:
                    durability.poisoned = True
                raise
            return inserted, checkpoint
        except BaseException:
            db.rollback()
            raise


async def run(path, providers, *, season=MONTH, pool='main', apply=False, durability=None):
    """Run against an existing DB; tests inject a fixture provider and durability."""
    if season != MONTH or pool != 'main':
        raise ValueError('Only December 2026 Main is supported')
    path = Path(path).expanduser().resolve(strict=True)
    records = []
    checkpoint = None
    with database_lock(path) if apply else nullcontext():
        with closing(_connect(path)) as db:
            db.execute('BEGIN')
            sources, existing = _selection(db)
        missing = {tag for sid, tag in sources if (sid, tag) not in existing}
        fetched = await _fetch(providers, missing)
        selected = list(sources.items())
        for index, ((sid, tag), source) in enumerate(selected):
            if (sid, tag) in existing:
                records.append(_status(sid, tag, 'already saved'))
                continue
            war, error = fetched[tag]
            if error:
                records.append(_status(sid, tag, error[0], error_class=error[1]))
                continue
            with closing(_connect(path)) as db:
                try:
                    AllowanceStore(db, sid, MONTH).validate_war_details(
                        tag, war, expected_side_tags=source['side_tags'],
                        expected_team_size=source['team_size'],
                    )
                except (ValueError, TypeError, KeyError) as error:
                    records.append(_status(sid, tag, 'failed', error_class=type(error).__name__))
                    continue
            if not apply:
                records.append(_status(sid, tag, 'would insert'))
                continue
            try:
                inserted, checkpoint = _apply_one(
                    path, sid, tag, war, source, sources, durability, checkpoint,
                )
            except Exception as error:
                # Publishing can succeed before confirmation fails. Preserve
                # committed progress without claiming the interrupted war was
                # rolled back durably, and do not attempt another write.
                records.append(_status(sid, tag, 'unconfirmed', error_class=type(error).__name__))
                records.extend(_status(other_sid, other_tag,
                                       'already saved' if (other_sid, other_tag) in existing
                                       else 'not attempted')
                               for (other_sid, other_tag), _ in selected[index + 1:])
                summary = _summary(records, apply=apply)
                summary.update(stopped=True, error_class=type(error).__name__)
                raise CaptureStopped(summary) from None
            records.append(_status(sid, tag, 'inserted' if inserted else 'already saved'))
    return _summary(records, apply=apply)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--season', required=True, choices=[MONTH])
    parser.add_argument('--pool', default='main', choices=['main'])
    parser.add_argument('--db', default=os.getenv('CWL_WEB_DB_PATH'))
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    if not args.db:
        parser.error('--db or CWL_WEB_DB_PATH is required')
    providers = None
    durability = None

    async def execute():
        try:
            return await run(args.db, providers, season=args.season, pool=args.pool,
                             apply=args.apply, durability=durability)
        finally:
            await providers.close()

    try:
        providers = LiveProviders()
        if args.apply:
            durability = MongoDashboardState.open(os.getenv('MONGODB_URI', ''))
        result = asyncio.run(execute())
    except CaptureStopped as error:
        print(json.dumps(error.summary, indent=2, sort_keys=True))
        return 2
    except Exception as error:
        print(json.dumps({'status': 'failed', 'error_class': type(error).__name__}))
        return 2
    finally:
        if durability is not None:
            durability.close()
    print(json.dumps(result, indent=2, sort_keys=True))
    return result['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())
