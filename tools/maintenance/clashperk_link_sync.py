"""Copy ClashKing links absent from ClashPerk using a supplied guild roster."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from utils.clashperk_link_sync import GUILD_ID, ROUTE, ProgressStore, sync_members, valid_id
from utils.mongo_routes import load_routes

ROOT = Path(__file__).resolve().parents[2]


def load_members(path):
    try:
        payload = Path(path).read_text(encoding='utf-8')
        rows = json.loads(payload)
    except (OSError, UnicodeError, ValueError):
        raise ValueError('Members file must be readable UTF-8 JSON.') from None
    if not isinstance(rows, list) or not rows:
        raise ValueError('Members file must contain a non-empty JSON list.')
    seen, members = set(), []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not valid_id(row.get('discord_id')):
            raise ValueError(f'Members file entry {index} needs a numeric snowflake string.')
        if not isinstance(row.get('is_bot'), bool):
            raise ValueError(f'Members file entry {index} needs a boolean is_bot value.')
        member = row['discord_id']
        if member in seen:
            raise ValueError(f'Members file entry {index} repeats a Discord ID.')
        seen.add(member)
        if not row['is_bot']:
            members.append(member)
    return members


def options(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--members-file', type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--dry-run', action='store_true', help='only read providers; record a dry-run report (default)')
    modes.add_argument('--apply', action='store_true', help='create missing links after separate owner authorization')
    parser.add_argument('--yes', action='store_true', help='confirm the apply target')
    parser.add_argument('--clashperk-account', default='', help='non-secret operator account label, not independently verified')
    parser.add_argument('--report', type=Path, required=True, help='new private JSON report file')
    parser.add_argument('--delay', type=float, default=2)
    parser.add_argument('--max-failures', type=int, default=10)
    parser.add_argument('--max-writes', type=int)
    parser.add_argument('--recheck', action='store_true')
    args = parser.parse_args(argv)
    if args.apply and not args.yes:
        parser.error('--apply requires --yes after separate owner authorization.')
    if args.apply and not args.clashperk_account:
        parser.error('--apply requires --clashperk-account with a non-secret operator label.')
    if args.clashperk_account and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}', args.clashperk_account):
        parser.error('--clashperk-account must be a short non-secret label using letters, digits, spaces, dots, underscores or hyphens.')
    if not math.isfinite(args.delay) or args.delay < 0 or args.max_failures < 1:
        parser.error('--delay must be finite and nonnegative; --max-failures must be positive.')
    if args.max_writes is not None and (args.max_writes < 1 or not args.apply):
        parser.error('--max-writes requires --apply and a positive integer.')
    try:
        args.members = load_members(args.members_file)
    except ValueError as error:
        parser.error(str(error))
    try:
        args.report = report_path(args.report)
    except ValueError as error:
        parser.error(str(error))
    return args


async def run(args, *, uri, routes, publish_report):
    from pymongo import AsyncMongoClient
    client = AsyncMongoClient(uri, connect=False, serverSelectionTimeoutMS=15000)
    try:
        store = ProgressStore.from_client(client, routes=routes)
        return await sync_members(args.members, store, publish_report=publish_report,
            apply=args.apply, recheck=args.recheck,
            delay=args.delay, max_failures=args.max_failures, max_writes=args.max_writes,
            account_label=args.clashperk_account)
    finally:
        await client.close()


def report_path(value):
    path = Path(os.path.abspath(value))
    local = ROOT / '.local'
    if not path.is_relative_to(local) or path == local:
        raise ValueError('--report must be under this checkout’s Git-ignored .local directory.')
    relative = path.relative_to(ROOT).as_posix()
    tracked = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--error-unmatch', '--', relative],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    ignored = subprocess.run(['git', '-C', str(ROOT), 'check-ignore', '--no-index', '--quiet', '--', relative],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if tracked.returncode != 1 or ignored.returncode != 0:
        raise ValueError('--report must be an untracked Git-ignored .local path.')
    try:
        fd = open_report_parent(path)
        try:
            try:
                os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return path
            raise ValueError('--report already exists.')
        finally:
            os.close(fd)
    except OSError:
        raise ValueError('--report needs an existing .local directory without symlinks.') from None


def open_report_parent(path):
    """Walk from the checkout with no-follow directory opens, anchoring races."""
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parent.relative_to(ROOT).parts:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def rename_no_replace(directory_fd, source, destination):
    """Linux atomic publication; unsupported filesystems fail without replacing."""
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOTSUP, 'Atomic no-replace rename is unavailable.')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(directory_fd, os.fsencode(source), directory_fd, os.fsencode(destination), 1) != 0:
        code = ctypes.get_errno() or errno.EIO
        raise OSError(code, os.strerror(code), destination)


class ReportPublisher:
    """Publish a complete private file atomically without replacing any name."""
    def __init__(self, path):
        self.path = report_path(path)
        self.fd = open_report_parent(self.path)
        self.published = False
        self.temp = '.link-sync-' + uuid.uuid4().hex + '.tmp'
        try:
            self.descriptor = os.open(self.temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                      0o600, dir_fd=self.fd)
        except BaseException:
            os.close(self.fd)
            raise

    def close(self):
        if self.descriptor is not None:
            os.close(self.descriptor)
            self.descriptor = None
        try:
            os.unlink(self.temp, dir_fd=self.fd)
        except FileNotFoundError:
            pass
        os.close(self.fd)

    def publish(self, report):
        if self.published or self.descriptor is None:
            raise ValueError('Report publisher has already been consumed.')
        encoded = (json.dumps(report, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
        descriptor = self.descriptor
        self.descriptor = None
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            # RENAME_NOREPLACE publishes only the complete, fsynced file and
            # refuses an existing regular file, directory or symbolic link.
            rename_no_replace(self.fd, self.temp, self.path.name)
            os.fsync(self.fd)
            self.published = True
        finally:
            try:
                os.unlink(self.temp, dir_fd=self.fd)
            except FileNotFoundError:
                pass
        return {'path': self.path.relative_to(ROOT).as_posix(),
                'sha256': hashlib.sha256(encoded).hexdigest()}


def main(argv=None):
    args = options(argv)
    # Input and confirmation are checked before credentials, clients or providers.
    from dotenv import load_dotenv
    load_dotenv()
    try:
        routes = load_routes()
    except ValueError:
        print('Mongo route configuration is invalid.', file=sys.stderr)
        return 2
    uri = os.getenv('MONGODB_URI', '')
    if not uri or not os.getenv('CLASHKING_API_TOKEN', '').strip() or not os.getenv('CLASHPERK_PASSKEY', '').strip():
        print('MONGODB_URI, CLASHKING_API_TOKEN and CLASHPERK_PASSKEY must be configured.', file=sys.stderr)
        return 2
    namespace = routes[ROUTE]
    if args.apply:
        target = {'mode': 'apply', 'route': ROUTE,
                  'namespace': namespace.database + '.' + namespace.collection,
                  'guild': 'Warriors United',
                  'clashperk_account_operator_label': args.clashperk_account,
                  'account_identity_independently_verified': False}
        print(json.dumps(target), file=sys.stderr, flush=True)
    try:
        publisher = ReportPublisher(args.report)
    except (OSError, ValueError):
        print('Could not prepare a new private .local report.', file=sys.stderr)
        return 2
    try:
        try:
            report = asyncio.run(run(args, uri=uri, routes=routes, publish_report=publisher.publish))
        except (Exception, KeyboardInterrupt):
            print('Sync interrupted. Check durable progress and private .local reports before resuming.', file=sys.stderr)
            return 1
    finally:
        publisher.close()
    print(json.dumps(report['counts']))
    return 0 if report['state'] in ('complete', 'write_limit') else 1


if __name__ == '__main__':
    raise SystemExit(main())
