"""One-time FWA cleanup. Default read-only; never sends messages or restarts services.

Run with PYTHONPATH=. and an explicitly supplied MONGODB_URI from a clean checkout.
Production apply requires Ruggie's separate hash-specific authorization.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import gzip
import re
import os
from pathlib import Path

from bson import json_util, decode_file_iter

from utils.mongo import MongoClient
from utils.mongo_routes import load_routes
from utils.strike_fwa_cleanup import markdown, validate_plan, digest, validate_review
from utils.strike_store import StrikeService, stamp

REPORTS = Path('/home/ruggie/wu-handoff/reports')
ALIASES = ('strike_records', 'strike_war_snapshots', 'clans', 'fwa_war_plans')


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def backup_gate(path, plan, report, *, review=None):
    """Read external normal-backup evidence; never invoke production adapters."""
    validate_plan(plan)
    checked = plan['selected'] if review is None else validate_review(plan, review)
    evidence = json_util.loads(Path(path).read_text())
    if (evidence.get('verified') is not True or evidence.get('target') != plan['target']
            or evidence.get('plan_hash') != plan['plan_hash']
            or evidence.get('report_sha256') != file_hash(report)):
        raise ValueError('Backup evidence must bind verified target, plan and saved report')
    if not stamp(plan['generated_at']) <= stamp(evidence['verified_at']) <= datetime.now(timezone.utc):
        raise ValueError('Backup verification must follow this dry run')
    for prefix in ('backup', 'metadata', 'manifest', 'verification'):
        if file_hash(evidence[prefix + '_path']) != evidence[prefix + '_sha256']:
            raise ValueError('Backup/verification file hash mismatch')
    if not re.fullmatch(r'[0-9a-f]{64}', str(evidence.get('snapshot_id', ''))):
        raise ValueError('Full normal-backup snapshot ID required')
    restored = {key: evidence[key] for key in ('snapshot_id', 'target', 'backup_sha256',
        'metadata_sha256', 'manifest_sha256', 'verification_sha256', 'verified_at')}
    if evidence.get('restore_verification') != restored:
        raise ValueError('Structured restore attribution must bind snapshot, target and artifact hashes')
    namespace = plan['target']['namespaces']['strike_records']
    backup = Path(evidence['backup_path'])
    if backup.name != namespace['collection'] + '.bson.gz' or backup.parent.name != namespace['database']:
        raise ValueError('Backup file namespace mismatch')
    if Path(evidence['metadata_path']) != backup.with_name(namespace['collection'] + '.metadata.json.gz'):
        raise ValueError('Backup metadata namespace mismatch')
    manifest = json_util.loads(Path(evidence['manifest_path']).read_text())
    if (namespace['database'] not in manifest['databases']
            or not stamp(plan['generated_at']) <= stamp(manifest['created_at']) <= stamp(evidence['verified_at'])):
        raise ValueError('Backup manifest must name the target database and follow the dry run')
    with gzip.open(backup, 'rb') as stream:
        rows = list(decode_file_iter(stream))
    by_id = {row['_id']: row for row in rows}
    if any(digest(by_id.get(item['row_id'])) != item['before_hash'] for item in checked):
        raise ValueError('Backup selected rows differ from reviewed plan')
    if 'Mongo restore verified:' not in Path(evidence['verification_path']).read_text():
        raise ValueError('Expected normal Mongo isolated-restore verification output')
    if REPORTS.resolve() not in Path(report).resolve().parents:
        raise ValueError('Apply requires the saved dry-run report under handoff reports')
    return evidence


def reserve_report(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    streams = []
    try:
        for output in (path, path.with_suffix('.md')):
            fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            streams.append(os.fdopen(fd, 'w', encoding='utf-8'))
    except BaseException:
        for stream in streams:
            stream.close()
        raise
    return streams


def save_report(streams, report):
    streams[0].write(json_util.dumps(report, indent=2) + '\n')
    streams[1].write(markdown(report))
    for stream in streams:
        stream.flush()
        os.fsync(stream.fileno())


async def run(args):
    routes = load_routes()
    streams = reserve_report(args.output)
    client = MongoClient(os.environ['MONGODB_URI'], connect=False,
                         serverSelectionTimeoutMS=15000, tz_aware=True)
    try:
        await client.admin.command('ping')
        target = {'servers': [list(node) for node in sorted(client.nodes)],
                  'namespaces': {key: vars(routes[key]) for key in ALIASES}}
        service = StrikeService(client)
        if args.apply or args.undo:
            plan = json_util.loads(args.report.read_text())
            validate_plan(plan)
            if args.plan != plan['plan_hash'] or target != plan['target']:
                raise ValueError('Plan hash or database target mismatch')
            if args.apply:
                review = await service.fwa_non_win_cleanup_prepare(plan, target=target)
                if review['status'] == 'ready':
                    backup_gate(args.backup_evidence, plan, args.report, review=review)
                    result = await service.fwa_non_win_cleanup_apply(plan, target=target,
                        backed_applicable_ids=[item['row_id'] for item in review['applicable']])
                else:
                    result = review
            else:
                result = await service.fwa_non_win_cleanup_undo(plan, target=target)
            result.update(plan_hash=args.plan, target=target)
        else:
            result = await service.fwa_non_win_cleanup_plan(target=target)
        print(json_util.dumps(result, indent=2), flush=True)
        save_report(streams, result)
        return 0 if result.get('status') != 'blocked' else 2
    finally:
        await client.close()
        for stream in streams:
            stream.close()


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--dry-run', action='store_true')
    modes.add_argument('--apply', action='store_true')
    modes.add_argument('--undo', action='store_true')
    parser.add_argument('--plan')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--backup-evidence', type=Path)
    parser.add_argument('--output', type=Path, default=REPORTS / (
        'fwa-non-win-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json'))
    args = parser.parse_args(argv)
    if (args.apply or args.undo) and (not args.plan or not args.report):
        parser.error('--apply/--undo require --plan and --report')
    if args.apply and not args.backup_evidence:
        parser.error('--apply requires --backup-evidence')
    if not (args.apply or args.undo) and (args.plan or args.report or args.backup_evidence):
        parser.error('Dry run does not accept apply/undo evidence flags')
    if args.output.suffix != '.json':
        parser.error('--output must end in .json')
    if args.output.exists() or args.output.with_suffix('.md').exists():
        parser.error('Output files exist; choose new paths')
    return args


def main(argv=None):
    return asyncio.run(run(options(argv)))


if __name__ == '__main__':
    raise SystemExit(main())
