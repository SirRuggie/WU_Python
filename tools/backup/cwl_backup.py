"""SQLite online snapshots + official MongoDB tools + encrypted Restic repositories.

No production restore operation is provided. Run with the project's Python.
Secrets are read from private files and never placed in subprocess arguments.
"""
from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zlib
import time
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values
from botocore.exceptions import (
    BotoCoreError, ClientError, ConnectionError, HTTPClientError, IncompleteReadError,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from utils.dashboard_local_store import DashboardLocalStore, completion_path, local_path
HOME = Path.home()
STATE = HOME / '.local/state/wu-backup'
CONFIG = HOME / '.config/wu-backup'
REPO = HOME / '.local/share/wu-backup/restic'
RESTIC = HOME / '.local/bin/restic'
MONGO_TOOLS = HOME / '.local/opt/wu-backup-tools'


def sqlite_check(path, *, local=False):
    if local:
        DashboardLocalStore(path, readonly=True)
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise RuntimeError('SQLite integrity check failed')
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise RuntimeError('SQLite foreign-key check failed')
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if not local and ('seasons' not in tables or 'signups' not in tables):
            raise RuntimeError('Expected CWL tables missing')
        return {t: db.execute('SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"').fetchone()[0] for t in tables}


def snapshot(source, target, *, local=False):
    """Read-only source URI prevents missing files becoming empty databases."""
    if not source.is_file() or source.stat().st_size == 0:
        raise RuntimeError('Live SQLite database missing or empty; refusing backup')
    temporary = target.with_suffix('.pending')
    try:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as src:
            with sqlite3.connect(temporary) as dst:
                src.backup(dst, pages=256, sleep=0.05)
        counts = sqlite_check(temporary, local=local)
        os.replace(temporary, target)
        return counts
    finally:
        temporary.unlink(missing_ok=True)


def snapshot_local(main_source, main_target):
    """Back up a completed local ledger and its independent completion receipt."""
    store = DashboardLocalStore.open_completed(main_source, readonly=True)
    target = local_path(main_target)
    receipt = completion_path(main_target)
    if store is None:
        target.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)
        return None
    counts = snapshot(local_path(main_source), target, local=True)
    os.chmod(target, 0o600)
    DashboardLocalStore(target).write_completion_receipt(main_target)
    DashboardLocalStore.open_completed(main_target, required=True, readonly=True)
    return {
        'counts': counts, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        'receipt_sha256': hashlib.sha256(receipt.read_bytes()).hexdigest(),
    }


def verify_local(main_path, manifest):
    if manifest is None:
        if local_path(main_path).exists() or completion_path(main_path).exists():
            raise RuntimeError('Unexpected local storage in legacy backup')
        return
    path = local_path(main_path)
    receipt = completion_path(main_path)
    if (hashlib.sha256(path.read_bytes()).hexdigest() != manifest['sha256']
            or hashlib.sha256(receipt.read_bytes()).hexdigest() != manifest['receipt_sha256']):
        raise RuntimeError('Restored local storage checksum mismatch')
    DashboardLocalStore.open_completed(main_path, required=True, readonly=True)
    if sqlite_check(path, local=True) != manifest['counts']:
        raise RuntimeError('Restored local table counts mismatch')


def command(args, env=None, capture=False):
    # Each command owns its output; failed output survives later successful jobs.
    # Raw diagnostics can contain credentials, so never print them to the journal.
    logs = STATE / 'tool-failures'
    logs.mkdir(mode=0o700, exist_ok=True)
    os.chmod(logs, 0o700)
    tool = Path(args[0]).name
    fd, path = tempfile.mkstemp(prefix=tool + '-', suffix='.log', dir=logs)
    log = Path(path)
    failed = False
    try:
        with os.fdopen(fd, 'w') as out:
            try:
                result = subprocess.run([str(a) for a in args], env=env,
                                        stdout=subprocess.PIPE if capture else out,
                                        stderr=out, text=True, timeout=1800)
            except (subprocess.TimeoutExpired, OSError) as exc:
                failed = True
                out.write('\nCommand ended: ' + type(exc).__name__ + '\n')
                raise RuntimeError(f'{tool} failed; private diagnostics: {log.name}') from None
            if result.returncode:
                failed = True
                if capture and result.stdout:
                    out.write(result.stdout)
        if failed:
            raise RuntimeError(f'{tool} failed (exit {result.returncode}); private diagnostics: {log.name}')
        return result.stdout if capture else None
    finally:
        if not failed:
            log.unlink(missing_ok=True)
        # Bound private diagnostic retention to the latest 100 failures.
        old = sorted(logs.glob('*.log'), key=lambda item: item.stat().st_mtime, reverse=True)
        for item in old[100:]:
            item.unlink(missing_ok=True)


def dump_database(credentials, name, output, *, exclude_collection=None):
    """Retry a failed logical dump in fresh staging; never publish a partial dump."""
    for attempt in range(3):
        try:
            args = [MONGO_TOOLS / 'mongodump', '--config', credentials, '--db', name,
                    '--gzip', '--out', output]
            if exclude_collection is not None:
                args += ['--excludeCollection', exclude_collection]
            command(args)
            return
        except RuntimeError:
            if attempt == 2:
                raise
            shutil.rmtree(output / name, ignore_errors=True)
            print('Mongo dump retry after temporary failure', flush=True)
            time.sleep((2, 5)[attempt])


def dashboard_dump_query(credentials, namespace):
    """Read the current manifest and retain every document outside part storage."""
    from pymongo import MongoClient, ReadPreference
    from pymongo.read_concern import ReadConcern
    from utils.cwl_dashboard_state import DashboardDurabilityError, image_part_hashes

    # backup() creates this private JSON Mongo tools configuration itself.
    settings = json.loads(credentials.read_text())
    with MongoClient(settings['uri'], serverSelectionTimeoutMS=10000,
                     connectTimeoutMS=10000, socketTimeoutMS=10000) as client:
        collection = client[namespace.database][namespace.collection].with_options(
            read_concern=ReadConcern('majority'), read_preference=ReadPreference.PRIMARY)
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=5)
        # BSON dates store milliseconds. Validate extras against the exact date
        # mongodump receives, including parts on that inclusive boundary.
        cutoff = cutoff.replace(microsecond=cutoff.microsecond // 1000 * 1000)
        head = collection.find_one({'_id': 'warriors-united-dashboard'})
    if head is None:
        raise DashboardDurabilityError('Dashboard recovery head is missing before export.')
    hashes = image_part_hashes(head) if head.get('format') == 2 else []
    return {'$or': [
        {'$nor': [{'_id': {'$regex': '^[a-f0-9]{64}$'},
                   'payload': {'$exists': True}, 'raw_bytes': {'$exists': True},
                   'last_used_at': {'$exists': True}}]},
        {'_id': {'$in': hashes}},
        {'last_used_at': {'$gte': cutoff}},
    ]}


def dump_dashboard_collection(credentials, namespace, output):
    """Keep a current image plus recent parts through concurrent logical exports."""
    from bson import json_util
    from pymongo.errors import PyMongoError
    from tools.backup.dashboard_image import documents, verify_dashboard_dump
    from utils.cwl_dashboard_state import DashboardDurabilityError, DashboardPartMissing, MAX_PART_RAW, image_part_hashes

    for image_attempt in range(2):
        for command_attempt in range(3):
            with tempfile.TemporaryDirectory(dir=output.parent, prefix='dashboard-export-') as retry:
                replacement = Path(retry)
                try:
                    query_filter = dashboard_dump_query(credentials, namespace)
                except PyMongoError:
                    if command_attempt == 2:
                        raise
                    print('Dashboard head read retry after temporary failure', flush=True)
                    time.sleep((2, 5)[command_attempt])
                    continue
                requested = set(query_filter['$or'][1]['_id']['$in'])
                cutoff = query_filter['$or'][2]['last_used_at']['$gte']
                query = replacement / 'query.json'
                query.write_text(json_util.dumps(query_filter))
                os.chmod(query, 0o600)
                try:
                    command([MONGO_TOOLS / 'mongodump', '--config', credentials,
                             '--db', namespace.database, '--collection', namespace.collection,
                             '--queryFile', query, '--gzip', '--out', replacement])
                except RuntimeError:
                    if command_attempt == 2:
                        raise
                    print('Dashboard collection dump retry after temporary failure', flush=True)
                    time.sleep((2, 5)[command_attempt])
                    continue
                try:
                    count = verify_dashboard_dump(replacement, namespace=namespace)
                except DashboardPartMissing:
                    if image_attempt:
                        raise
                    break
                exported = replacement / namespace.database / (namespace.collection + '.bson.gz')
                rows = list(documents(exported))
                head = next(row for row in rows if row.get('_id') == 'warriors-united-dashboard')
                referenced = set(image_part_hashes(head)) if head.get('format') == 2 else set()
                for row in rows:
                    identity = row.get('_id')
                    is_part = (isinstance(identity, str) and re.fullmatch('[a-f0-9]{64}', identity)
                               and all(field in row for field in ('payload', 'raw_bytes', 'last_used_at')))
                    if not is_part or identity in referenced:
                        continue
                    stamp = row['last_used_at']
                    if isinstance(stamp, datetime) and stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=timezone.utc)
                    raw_bytes = row['raw_bytes']
                    if (not isinstance(stamp, datetime)
                            or (identity not in requested and stamp < cutoff)
                            or type(raw_bytes) is not int or not 0 < raw_bytes <= MAX_PART_RAW
                            or not isinstance(row['payload'], bytes)):
                        raise DashboardDurabilityError('Invalid extra dashboard recovery part in export.')
                    decoder = zlib.decompressobj()
                    try:
                        raw = decoder.decompress(row['payload'], MAX_PART_RAW + 1)
                    except zlib.error as error:
                        raise DashboardDurabilityError('Invalid extra dashboard recovery part in export.') from error
                    if (len(raw) != raw_bytes or not decoder.eof or decoder.unused_data
                            or hashlib.sha256(raw).hexdigest() != identity):
                        raise DashboardDurabilityError('Invalid extra dashboard recovery part in export.')
                source = replacement / namespace.database
                target = output / namespace.database
                files = [
                    source / (namespace.collection + suffix)
                    for suffix in ('.bson.gz', '.metadata.json.gz')
                ]
                if not all(file.is_file() for file in files):
                    raise RuntimeError('Incomplete dashboard collection export output')
                try:
                    with gzip.open(files[1], 'rt', encoding='utf-8') as stream:
                        metadata = json.load(stream)
                except (OSError, EOFError, ValueError) as error:
                    raise RuntimeError('Invalid dashboard collection export metadata') from error
                if (not isinstance(metadata, dict) or not isinstance(metadata.get('options', {}), dict)
                        or not isinstance(metadata.get('indexes'), list)):
                    raise RuntimeError('Invalid dashboard collection export metadata')
                target.mkdir(parents=True, exist_ok=True)
                for file in files:
                    os.replace(file, target / file.name)
                return count


def dump_complete_databases(credentials, names, output, *, namespace=None):
    """Dump each database while filtering old recovery parts at the source."""
    from utils.mongo_routes import load_routes

    namespace = namespace or load_routes()['cwl_dashboard_state']
    databases = tuple(names)
    for name in databases:
        shutil.rmtree(output / name, ignore_errors=True)
        if name == namespace.database:
            dump_database(credentials, name, output, exclude_collection=namespace.collection)
        else:
            dump_database(credentials, name, output)
    if namespace.database not in databases:
        return 0
    return dump_dashboard_collection(credentials, namespace, output)


def restic_env(remote=False):
    env = os.environ.copy()
    # Do not inherit a shell's unrelated Restic repository or credentials.
    for name in list(env):
        if name.startswith(('RESTIC_', 'AWS_')):
            env.pop(name)
    env.update(RESTIC_REPOSITORY=str(REPO), RESTIC_PASSWORD_FILE=str(CONFIG / 'password'))
    if remote:
        values = dotenv_values(ROOT / '.local/cwl-backup-r2.env')
        main = dotenv_values(ROOT / '.env')
        for key in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY'):
            if not values.get(key):
                raise RuntimeError('Private R2 backup credentials are not configured')
            env[key] = values[key]
        env['AWS_DEFAULT_REGION'] = 'auto'
        env['RESTIC_REPOSITORY'] = f"s3:https://{main['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com/wu-private-backups/restic"
    return env


def restic(*args, remote=False, capture=False):
    return command([RESTIC, *args], env=restic_env(remote), capture=capture)


def status(kind, **fields):
    path = STATE / (kind + '-status.json')
    old = json.loads(path.read_text()) if path.exists() else {}
    old.update(fields)
    tmp = path.with_suffix('.pending')
    tmp.write_text(json.dumps(old, indent=2) + '\n')
    os.replace(tmp, path)



def protect_artwork(stage):
    """Keep a verified partial/prior copy when only the artwork provider fails."""
    import command_images

    for attempt in range(1, 4):
        if attempt > 1:
            time.sleep((10, 30)[attempt - 2])
        try:
            count = command_images.capture(ROOT, stage)
        except (ClientError, BotoCoreError, RuntimeError) as error:
            if getattr(error, '_artwork_manifest_write_failed', False):
                failure = RuntimeError('Dashboard artwork manifest persistence failed; backup aborted')
                failure.capture_error = error
                raise failure from None
            code = error.response.get('Error', {}).get('Code') if isinstance(error, ClientError) else None
            # Provider diagnostics are untrusted; only canonical S3 codes reach logs/status.
            safe_codes = {
                'InternalError', 'ServiceUnavailable', 'SlowDown', 'RequestTimeout', 'PreconditionFailed',
                'AccessDenied', 'InvalidAccessKeyId', 'SignatureDoesNotMatch', 'NoSuchBucket', 'NoSuchKey',
                'InvalidBucketName', 'InvalidArgument', 'InvalidRequest', 'AuthorizationHeaderMalformed',
                'ExpiredToken', 'InvalidToken', 'RequestTimeTooSkewed', 'OperationAborted', 'EntityTooLarge',
                'EntityTooSmall', 'NotImplemented', 'MethodNotAllowed', 'NoSuchUpload', 'InvalidPart',
                'InvalidPartOrder', 'TooManyBuckets',
            }
            if code is not None and (not isinstance(code, str) or code not in safe_codes):
                code = 'UnknownCode'
            transient = (
                isinstance(error, (ConnectionError, HTTPClientError, IncompleteReadError))
                or (isinstance(error, ClientError) and (
                    code in {'InternalError', 'ServiceUnavailable', 'SlowDown', 'RequestTimeout', 'PreconditionFailed'}
                    or error.response.get('ResponseMetadata', {}).get('HTTPStatusCode') in {500, 502, 503, 504, 412}
                ))
                or (type(error) is RuntimeError and str(error) == 'Dashboard artwork changed during backup')
            )
            if transient and attempt < 3:
                continue
            # Real local corruption must fail the backup before any skip warning.
            count = command_images.verify(stage)
            error_name = type(error).__name__ + (':' + str(code) if code else '')
            print(f'Dashboard artwork skipped after {attempt} tries ({error_name}); '
                  f'previous copy kept: {count} images', flush=True)
            old_path = STATE / 'cwl-status.json'
            old = json.loads(old_path.read_text()) if old_path.exists() else {}
            return {
                'artwork_error': error_name,
                'artwork_failing_since': old.get('artwork_failing_since') or datetime.now(timezone.utc).isoformat(),
            }
        else:
            print(f'Dashboard artwork protected: {count} images', flush=True)
            return {
                'artwork_success': datetime.now(timezone.utc).isoformat(),
                'artwork_failing_since': None,
                'artwork_error': None,
            }


def backup(kind):
    if not os.path.ismount('/nvme0n1-disk'):
        raise RuntimeError('Production volume is not mounted')
    stage = STATE / kind
    stage.mkdir(mode=0o700, exist_ok=True)
    artwork_status = {}
    if kind == 'cwl':
        web_env = ROOT / '.local/cwl-web.env'
        source = Path(dotenv_values(web_env)['CWL_WEB_DB_PATH'])
        counts = snapshot(source, stage / 'cwl.sqlite')
        local_storage = snapshot_local(source, stage / 'cwl.sqlite')
        artwork_status = protect_artwork(stage)
        manifest = {'created_at': datetime.now(timezone.utc).isoformat(), 'counts': counts,
                    'sha256': hashlib.sha256((stage / 'cwl.sqlite').read_bytes()).hexdigest(),
                    'local_storage': local_storage}
        (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        shutil.copy2(web_env, stage / 'cwl-web.env')
        # Preserve the VAPID identity so restored phone subscriptions still work.
        push_key = dotenv_values(web_env).get('CWL_PUSH_VAPID_PRIVATE_KEY')
        if push_key:
            shutil.copy2(Path(push_key), stage / 'push-vapid-private.pem')
        else:
            (stage / 'push-vapid-private.pem').unlink(missing_ok=True)
        for name in ('cwl-backup-alerts.env', 'cwl-backup-r2.env'):
            source_config = ROOT / '.local' / name
            if source_config.exists():
                shutil.copy2(source_config, stage / name)
            else:
                (stage / name).unlink(missing_ok=True)
        shutil.copytree(HOME / '.config/systemd/user', stage / 'systemd-user', dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('*.wants'))
        paths = [stage, ROOT, CONFIG]
    else:
        from pymongo import MongoClient
        from utils.mongo_routes import load_routes
        settings = dotenv_values(ROOT / '.env')
        uri = settings['MONGODB_URI']
        route_settings = os.environ.get('MONGODB_ROUTES', settings.get('MONGODB_ROUTES'))
        namespace = load_routes(json.loads(route_settings or '{}'))['cwl_dashboard_state']
        with MongoClient(uri, serverSelectionTimeoutMS=10000) as client:
            names = sorted(n for n in client.list_database_names() if n not in {'admin', 'local', 'config'})
        if not {'settings', 'database', namespace.database}.issubset(names):
            raise RuntimeError('Expected production Mongo databases missing')
        # Fresh directory avoids retaining dropped collections in later dumps.
        with tempfile.TemporaryDirectory(dir=STATE, prefix='mongo-') as temporary:
            tmp = Path(temporary)
            credentials = tmp / 'config.yml'
            credentials.write_text(json.dumps({'uri': uri}))
            dump_complete_databases(credentials, names, tmp / 'dump', namespace=namespace)
            if (stage / 'dump').exists():
                shutil.rmtree(stage / 'dump')
            shutil.move(str(tmp / 'dump'), stage / 'dump')
        (stage / 'manifest.json').write_text(json.dumps({'databases': names,
            'dashboard_namespace': {'database': namespace.database, 'collection': namespace.collection},
            'created_at': datetime.now(timezone.utc).isoformat(),
            'consistency': 'Logical collection backups; not a cross-database point-in-time snapshot.'}, indent=2))
        paths = [stage]
    excludes = ['.git', '.venv', 'node_modules', '__pycache__', '.pytest_cache', str(ROOT / '.local'), str(ROOT / '.local-backups'), '*.log']
    arguments = ['backup', '--tag', kind, '--host', 'wu-cwl', *map(str, paths)]
    for pattern in excludes:
        arguments += ['--exclude', pattern]
    restic(*arguments)
    status(kind, local_success=datetime.now(timezone.utc).isoformat(), **artwork_status)
    if (CONFIG / 'r2-enabled').exists():
        # Copy the already committed snapshot: local/off-site copies are identical.
        remote_env = restic_env(True)
        remote_env['RESTIC_FROM_REPOSITORY'] = str(REPO)
        remote_env['RESTIC_FROM_PASSWORD_FILE'] = str(CONFIG / 'password')
        # Catch up retained snapshots after outages; Restic skips existing copies.
        command([RESTIC, 'copy', '--tag', kind, '--host', 'wu-cwl'], env=remote_env)
        status(kind, remote_success=datetime.now(timezone.utc).isoformat())
    else:
        print('Off-site backup pending private R2 credentials', flush=True)
    print(kind + ' encrypted backup complete', flush=True)


def verify(remote=False):
    restic('check', '--read-data', remote=remote)
    snapshots = json.loads(restic('snapshots', '--tag', 'cwl', '--latest', '1', '--json', remote=remote, capture=True))
    if not snapshots:
        raise RuntimeError('No CWL snapshot available for recovery check')
    with tempfile.TemporaryDirectory(dir=STATE, prefix='restore-test-') as tmp:
        stage = STATE / 'cwl'
        restic('restore', snapshots[0]['id'] + ':' + str(stage), '--target', tmp, remote=remote)
        recovered = Path(tmp)
        manifest = json.loads((recovered / 'manifest.json').read_text())
        database = recovered / 'cwl.sqlite'
        if hashlib.sha256(database.read_bytes()).hexdigest() != manifest['sha256']:
            raise RuntimeError('Restored database checksum mismatch')
        from command_images import verify as verify_images
        print(f'Restored dashboard artwork verified: {verify_images(recovered)} images',flush=True)
        if sqlite_check(database) != manifest['counts']:
            raise RuntimeError('Restored table counts mismatch')
        verify_local(database, manifest.get('local_storage'))
    mongo_snapshots = json.loads(restic('snapshots', '--tag', 'mongo', '--latest', '1', '--json', remote=remote, capture=True))
    if not mongo_snapshots:
        raise RuntimeError('No Mongo snapshot available for recovery check')
    with tempfile.TemporaryDirectory(dir=STATE, prefix='mongo-restore-test-') as tmp:
        from verify_mongo import verify_dump
        stage = STATE / 'mongo'
        restic('restore', mongo_snapshots[0]['id'] + ':' + str(stage), '--target', tmp, remote=remote)
        recovered = Path(tmp)
        from utils.mongo_routes import load_routes
        manifest = json.loads((recovered / 'manifest.json').read_text())
        if 'dashboard_namespace' in manifest:
            namespace = load_routes({'cwl_dashboard_state': manifest['dashboard_namespace']})['cwl_dashboard_state']
        else:
            route_settings = os.environ.get('MONGODB_ROUTES', dotenv_values(ROOT / '.env').get('MONGODB_ROUTES'))
            namespace = load_routes(json.loads(route_settings or '{}'))['cwl_dashboard_state']
        if namespace.database not in manifest['databases']:
            raise RuntimeError('Dashboard database is missing from backup manifest')
        result = verify_dump(recovered / 'dump', Path(tmp) / 'scratch', MONGO_TOOLS, command,
                             namespace=namespace, databases=manifest['databases'])
        print(f"Mongo restore verified: {result['collections']} collections, {result['documents']} documents", flush=True)
    status('verification', **{('remote_success' if remote else 'local_success'): datetime.now(timezone.utc).isoformat()})
    print('Full repository check and isolated SQLite/Mongo restores verified', flush=True)


def maintain():
    # Never prune before establishing a verified recovery point.
    verify()
    for remote in [False, True] if (CONFIG / 'r2-enabled').exists() else [False]:
        if remote:
            verify(True)
        for kind in ('cwl', 'mongo'):
            restic('forget', '--tag', kind, '--group-by', 'host,tags', '--keep-within', '2d',
                   '--keep-hourly', '48', '--keep-daily', '30', '--keep-weekly', '12',
                   '--keep-monthly', '12', '--prune', remote=remote)
        restic('check', remote=remote)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['cwl', 'mongo', 'verify', 'maintain', 'init-r2'])
    args = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / 'lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action in ('cwl', 'mongo'):
            backup(args.action)
        elif args.action == 'verify':
            verify()
        elif args.action == 'maintain':
            maintain()
        else:
            restic('init', '--copy-chunker-params', '--from-repo', str(REPO),
                   '--from-password-file', str(CONFIG / 'password'), remote=True)
            (CONFIG / 'r2-enabled').write_text('wu-private-backups\n')


if __name__ == '__main__':
    main()
