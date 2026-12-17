import asyncio
import copy
from datetime import timedelta
import json
import logging
import hashlib
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pymongo.errors import DuplicateKeyError
import pytest

from tools.maintenance import clashperk_link_sync as cli
from utils import clashperk_link_sync as sync
from utils.clashperk_link_writes import LinkResult

USER = '123456789012345678'
OTHER = '223456789012345678'
TAG = '#P2Y'
TAG2 = '#Q2Y'


class Collection:
    def __init__(self):
        self.rows = {}

    def matches(self, row, query):
        if row is None:
            return False
        for key, value in query.items():
            if isinstance(value, dict):
                for op, bound in value.items():
                    if op == '$lte' and not row[key] <= bound:
                        return False
                    if op == '$gt' and not row[key] > bound:
                        return False
            elif row.get(key) != value:
                return False
        return True

    async def insert_one(self, row):
        if row['_id'] in self.rows:
            raise DuplicateKeyError('fixture')
        self.rows[row['_id']] = copy.deepcopy(row)

    async def find_one(self, query):
        row = self.rows.get(query['_id'])
        return copy.deepcopy(row) if self.matches(row, query) else None

    async def update_one(self, query, update):
        row = self.rows.get(query['_id'])
        hit = self.matches(row, query)
        if hit:
            row.update(copy.deepcopy(update.get('$set', {})))
        return SimpleNamespace(matched_count=int(hit))

    async def replace_one(self, query, row, upsert=False):
        old = self.rows.get(query['_id'])
        hit = self.matches(old, query)
        if hit or upsert and old is None:
            self.rows[query['_id']] = copy.deepcopy(row)
        return SimpleNamespace(matched_count=int(hit))

    async def delete_one(self, query):
        if self.matches(self.rows.get(query['_id']), query):
            del self.rows[query['_id']]


async def exercise(*, members=None, collection=None, **overrides):
    collection = collection or Collection()
    callbacks = {
        'resolve': AsyncMock(return_value=[TAG]),
        'lookup': AsyncMock(return_value=[]),
        'create': AsyncMock(return_value=LinkResult('linked', TAG, '', wrote=True)),
        'sleep': AsyncMock(),
    }
    options = {'apply': True, 'publish_report': lambda report: {'path': '.local/fixture.json', 'sha256': '0' * 64}, **callbacks, **overrides}
    report = await sync.sync_members(members or [USER], sync.ProgressStore(collection), **options)
    return report, collection, callbacks


@pytest.mark.parametrize('owner,status', [(USER, 'cp_already_linked'), (OTHER, 'cp_other_owner')])
def test_clashperk_ownership_always_wins(owner, status):
    async def run():
        lookup = AsyncMock(return_value=[{'tag': TAG, 'userId': owner}])
        report, db, providers = await exercise(lookup=lookup)
        providers['create'].assert_not_awaited()
        assert report['counts'][status] == 1
        assert db.rows['member:' + USER]['status'] == 'done'
        assert report['review'] == ([] if owner == USER else [{'tag': TAG, 'member': '<@' + USER + '>', 'status': status}])
    asyncio.run(run())


def test_one_create_and_durable_fence_precedes_call():
    async def run():
        db = Collection()
        async def create(user, tag):
            assert db.rows['tag:' + tag]['status'] == 'unknown'
            return LinkResult('linked', tag, '', wrote=True)
        report, db, _ = await exercise(collection=db, create=create)
        assert report['counts']['linked'] == report['counts']['post_slots'] == 1
        assert db.rows['tag:' + TAG]['status'] == 'linked'
        assert db.rows['member:' + USER]['results'][0]['wrote'] is True
    asyncio.run(run())


def test_unknown_never_retries_on_resume_recheck_or_another_member():
    async def run():
        create = AsyncMock(return_value=LinkResult('unknown', TAG, '', wrote=True))
        report, db, _ = await exercise(create=create)
        assert report['counts']['unknown'] == 1
        await exercise(collection=db, create=create, recheck=True)
        again, _, _ = await exercise(collection=db, create=create, members=[OTHER])
        create.assert_awaited_once_with(int(USER), TAG)
        assert again['counts']['unknown'] == 1
    asyncio.run(run())


def test_crash_after_provider_accepts_never_replays():
    async def run():
        db = Collection()
        async def cancel(user, tag):
            raise asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError):
            await exercise(collection=db, create=cancel)
        assert db.rows['tag:' + TAG]['status'] == 'unknown'
        report, _, providers = await exercise(collection=db)
        providers['create'].assert_not_awaited()
        assert report['counts']['unknown'] == 1
    asyncio.run(run())


def test_dry_run_only_writes_separate_run_receipt():
    async def run():
        db = Collection()
        db.rows['member:' + USER] = {'_id': 'member:' + USER, 'status': 'done'}
        before = copy.deepcopy(db.rows)
        report, db, providers = await exercise(collection=db, apply=False, recheck=True)
        providers['create'].assert_not_awaited()
        assert report['counts']['would_link'] == 1
        assert db.rows['member:' + USER] == before['member:' + USER]
        assert all(key.startswith('run:') for key in db.rows.keys() - before.keys())
        receipt = db.rows['run:' + report['run_id']]
        assert receipt['mode'] == 'dry_run'
        assert receipt['report']['counts']['would_link'] == 1
        assert 'members' not in receipt['report']
        assert report['members'][0]['results'][0]['status'] == 'would_link'
    asyncio.run(run())


@pytest.mark.parametrize('result', [LinkResult('linked', TAG, '', wrote=True), LinkResult('unknown', TAG, '', wrote=False)])
def test_capped_run_stops_after_first_possible_post(result):
    async def run():
        create = AsyncMock(return_value=result)
        resolve = AsyncMock(return_value=[TAG, TAG2])
        report, db, _ = await exercise(members=[USER, OTHER], resolve=resolve, create=create, max_writes=1)
        create.assert_awaited_once()
        resolve.assert_awaited_once()
        assert report['state'] == 'write_limit'
        assert report['counts']['post_slots'] == 1
        assert db.rows['member:' + USER]['status'] == 'pending'
        assert 'tag:' + TAG2 not in db.rows
    asyncio.run(run())


def test_resume_skips_done_and_paces_members():
    async def run():
        report, db, _ = await exercise()
        report, _, providers = await exercise(collection=db, members=[USER, OTHER])
        providers['resolve'].assert_awaited_once_with(int(OTHER))
        providers['create'].assert_not_awaited()
        providers['sleep'].assert_awaited_once_with(2)
        assert report['counts']['members_skipped'] == 1
    asyncio.run(run())


def test_ten_consecutive_read_failures_stop_with_retry_receipts():
    async def run():
        members = [str(int(USER) + n) for n in range(12)]
        resolve = AsyncMock(return_value=None)
        report, db, providers = await exercise(members=members, resolve=resolve)
        assert resolve.await_count == 10
        assert report['state'] == 'failure_limit'
        assert report['counts']['retry_later'] == 10
        providers['create'].assert_not_awaited()
        assert sum(row.get('status') == 'retry_later' for row in db.rows.values()) == 10
    asyncio.run(run())


@pytest.mark.parametrize('row', [None, {}, {'tag': TAG}, {'tag': TAG, 'userId': True}, {'tag': '#GGG', 'userId': USER}])
def test_invalid_provider_ownership_fails_closed(row):
    async def run():
        lookup = AsyncMock(return_value=None if row is None else [row])
        report, _, providers = await exercise(lookup=lookup)
        assert report['counts']['retry_later'] == 1
        providers['create'].assert_not_awaited()
    asyncio.run(run())


def test_numeric_provider_id_is_supported():
    async def run():
        report, _, providers = await exercise(lookup=AsyncMock(return_value=[{'tag': TAG, 'userId': int(USER)}]))
        assert report['counts']['cp_already_linked'] == 1
        providers['create'].assert_not_awaited()
    asyncio.run(run())


def test_apply_lock_and_tag_receipts_are_atomic():
    async def run():
        db = Collection()
        a, b = sync.ProgressStore(db), sync.ProgressStore(db)
        await a.start('first', apply=True, metadata={})
        with pytest.raises(sync.SyncBusy):
            await b.start('second', apply=True, metadata={})
        await a.release('first')
        await b.start('second', apply=True, metadata={})
        results = await asyncio.gather(b.reserve_tag('second', USER, TAG), b.reserve_tag('second', OTHER, TAG))
        assert sum(item[0] for item in results) == 1
    asyncio.run(run())


def test_expired_apply_lock_resumes_but_preserves_unknown_fences():
    async def run():
        db = Collection()
        store = sync.ProgressStore(db)
        await store.start('crashed', apply=True, metadata={})
        await store.reserve_tag('crashed', USER, TAG)
        db.rows['apply-lock']['lease_until'] = sync.utcnow() - timedelta(seconds=1)
        report, _, providers = await exercise(collection=db)
        providers['create'].assert_not_awaited()
        assert report['counts']['unknown'] == 1
        with pytest.raises(sync.SyncBusy):
            await store.renew('crashed')
    asyncio.run(run())


def test_provider_body_exception_and_logging_are_suppressed(capsys, caplog):
    async def fail(member):
        print('SECRET_PROVIDER_RESPONSE')
        logging.getLogger('utils.clashperk_link_writes').warning('SECRET_TOKEN_CODE')
        raise RuntimeError('https://private.invalid/?token=SECRET_VALUE')
    report, _, providers = asyncio.run(exercise(resolve=fail))
    assert report['counts']['retry_later'] == 1
    providers['create'].assert_not_awaited()
    assert 'SECRET' not in capsys.readouterr().out + caplog.text
    assert 'SECRET' not in json.dumps(report)


def roster(tmp_path, rows):
    path = tmp_path / 'members.json'
    path.write_text(json.dumps(rows))
    return path


def test_file_skips_bots(tmp_path):
    path = roster(tmp_path, [{'discord_id': USER, 'is_bot': False}, {'discord_id': OTHER, 'is_bot': True}])
    assert cli.load_members(path) == [USER]


@pytest.mark.parametrize('rows', [[], {}, [None], [{'discord_id': USER}],
    [{'discord_id': 123, 'is_bot': False}], [{'discord_id': '123x', 'is_bot': False}],
    [{'discord_id': '9' * 5000, 'is_bot': False}],
    [{'discord_id': USER, 'is_bot': False}, {'discord_id': USER, 'is_bot': True}]])
def test_invalid_file_rejected_before_run(tmp_path, monkeypatch, rows):
    path = roster(tmp_path, rows)
    run = AsyncMock()
    monkeypatch.setattr(cli, 'run', run)
    with pytest.raises(SystemExit):
        cli.main(['--members-file', str(path), '--report', str(tmp_path / 'report.json')])
    run.assert_not_awaited()


def test_malformed_file_rejected_before_run(tmp_path, monkeypatch):
    path = tmp_path / 'members.json'
    path.write_text('{')
    run = AsyncMock()
    monkeypatch.setattr(cli, 'run', run)
    with pytest.raises(SystemExit):
        cli.main(['--members-file', str(path), '--report', str(tmp_path / 'report.json')])
    run.assert_not_awaited()


def test_apply_without_yes_refuses_before_file_or_network(tmp_path, monkeypatch):
    run = AsyncMock()
    monkeypatch.setattr(cli, 'run', run)
    with pytest.raises(SystemExit):
        cli.main(['--apply', '--members-file', str(tmp_path / 'absent.json'), '--report', str(tmp_path / 'report.json')])
    run.assert_not_awaited()


@pytest.mark.parametrize('delay', ['nan', 'inf', '-1'])
def test_invalid_delay_rejected(tmp_path, delay):
    path = roster(tmp_path, [{'discord_id': USER, 'is_bot': False}])
    with pytest.raises(SystemExit):
        cli.options(['--members-file', str(path), '--report', str(tmp_path / 'report.json'), '--delay', delay])


def test_dry_run_does_not_promise_unknown_write():
    async def run():
        result, db, _ = await exercise(create=AsyncMock(return_value=LinkResult('unknown', TAG, '', wrote=True)))
        report, _, providers = await exercise(collection=db, apply=False, recheck=True)
        assert report['counts']['would_link'] == 0
        assert report['counts']['unknown'] == 1
        providers['create'].assert_not_awaited()
        assert db.rows['tag:' + TAG]['status'] == 'unknown'
    asyncio.run(run())


def test_helper_precheck_unavailable_counts_consecutive_failure():
    async def run():
        members = [str(int(USER) + n) for n in range(12)]
        create = AsyncMock(return_value=LinkResult('unavailable', TAG, '', wrote=False))
        report, db, _ = await exercise(members=members, create=create)
        assert create.await_count == 10
        assert report['state'] == 'failure_limit'
        assert report['counts']['retry_later'] == 10
        assert report['counts']['unavailable'] == 10
        assert db.rows['tag:' + TAG]['status'] == 'unavailable'
    asyncio.run(run())


def test_capped_last_tag_keeps_member_done_and_stops_other_members():
    async def run():
        report, db, providers = await exercise(members=[USER, OTHER], max_writes=1)
        assert report['state'] == 'write_limit'
        assert db.rows['member:' + USER]['status'] == 'done'
        providers['resolve'].assert_awaited_once()
    asyncio.run(run())


def test_cp_batches_never_exceed_one_hundred():
    async def run():
        lookup = AsyncMock(return_value=[])
        tags = ['#' + ('P' * i) for i in range(3, 104)]
        await sync.current_owners(tags, lookup)
        assert [len(call.kwargs['player_tags']) for call in lookup.await_args_list] == [100, 1]
    asyncio.run(run())


def test_resumed_linked_receipt_is_not_a_new_run_write():
    async def run():
        resolve = AsyncMock(return_value=[TAG, TAG2])
        first, db, _ = await exercise(resolve=resolve, max_writes=1)
        assert first['counts']['linked'] == 1
        second, _, callbacks = await exercise(collection=db, resolve=resolve, max_writes=1)
        assert second['counts']['linked'] == 1
        assert second['counts']['previously_linked'] == 1
        assert second['counts']['write_calls'] == second['counts']['post_slots'] == 1
        callbacks['create'].assert_awaited_once_with(int(USER), TAG2)
        rows = second['members'][0]['results']
        assert rows[0] == {'tag': TAG, 'status': 'previously_linked', 'wrote': False, 'prior_receipt': True}
        assert rows[1]['wrote'] is True
    asyncio.run(run())


def test_lease_takeover_during_inflight_call_stops_later_writes():
    async def run():
        db = Collection()
        create = AsyncMock()
        async def takeover(user, tag):
            assert db.rows['tag:' + TAG]['status'] == 'unknown'
            db.rows['apply-lock']['token'] = 'replacement'
            db.rows['apply-lock']['lease_until'] = sync.utcnow() + sync.LEASE
            return LinkResult('linked', tag, '', wrote=True)
        create.side_effect = takeover
        with pytest.raises(sync.SyncBusy):
            await exercise(collection=db, resolve=AsyncMock(return_value=[TAG, TAG2]), create=create)
        create.assert_awaited_once()
        assert db.rows['apply-lock']['token'] == 'replacement'
        assert db.rows['tag:' + TAG]['status'] == 'linked'
        assert 'tag:' + TAG2 not in db.rows
    asyncio.run(run())


def test_cli_private_report_and_count_only_stdout(tmp_path, monkeypatch, capsys):
    import dotenv
    path = roster(tmp_path, [{'discord_id': USER, 'is_bot': False}])
    output = report_root(tmp_path, monkeypatch) / 'report.json'
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda: None)
    for key in ('MONGODB_URI', 'CLASHKING_API_TOKEN', 'CLASHPERK_PASSKEY'):
        monkeypatch.setenv(key, 'fixture-only')
    report, _, _ = asyncio.run(exercise(apply=False))
    async def fake_run(args, *, uri, routes, publish_report):
        publish_report(report)
        return report
    monkeypatch.setattr(cli, 'run', fake_run)
    assert cli.main(['--members-file', str(path), '--report', str(output)]) == 0
    assert output.stat().st_mode & 0o777 == 0o600
    assert json.loads(output.read_text())['members'][0]['member'] == '<@' + USER + '>'
    stdout = capsys.readouterr().out
    assert USER not in stdout
    assert 'fixture-only' not in stdout
    assert json.loads(stdout) == report['counts']
    with pytest.raises(SystemExit):
        cli.main(['--members-file', str(path), '--report', str(output)])


def test_real_read_helpers_dry_run_transport_refuses_write_route(monkeypatch):
    import aiohttp
    from utils import clash_links, clashperk_links
    trace = []
    class Response:
        def __init__(self, payload):
            self.status, self.payload = 200, payload
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def json(self, **kwargs):
            return self.payload
    class Transport:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        def post(self, url, **kwargs):
            trace.append(('POST', url))
            if url == clash_links.LINK_API_URL:
                return Response({'items': [{'player_tag': TAG, 'user_id': USER}]})
            assert url == clashperk_links.BASE_URL + '/auth/login', 'Link mutation route used'
            return Response({'accessToken': 'fixture-token'})
        def request(self, method, url, **kwargs):
            trace.append((method, url))
            assert method == 'QUERY' and url == clashperk_links.BASE_URL + '/links/query'
            return Response([])
    monkeypatch.setattr(aiohttp, 'ClientSession', Transport)
    monkeypatch.setenv('CLASHKING_API_TOKEN', 'fake')
    monkeypatch.setenv('CLASHPERK_PASSKEY', 'fake')
    monkeypatch.setattr(clashperk_links, '_token', '')
    monkeypatch.setattr(clashperk_links, '_key', '')
    monkeypatch.setattr(clashperk_links, '_expires', 0)
    async def run():
        create = AsyncMock()
        report, _, _ = await exercise(apply=False, resolve=clash_links.resolve_tags,
                                      lookup=clashperk_links.lookup, create=create)
        assert report['counts']['would_link'] == 1
        create.assert_not_awaited()
    asyncio.run(run())
    assert ('POST', clashperk_links.BASE_URL + '/links') not in trace
    assert len(trace) == 3


def test_large_private_report_keeps_mongo_run_summary_bounded():
    from bson import BSON
    async def run():
        db = Collection()
        store = sync.ProgressStore(db)
        await store.start('large-fixture', apply=False, metadata={})
        detail = {'member': '<@' + USER + '>', 'status': 'done',
                  'results': [{'tag': TAG, 'status': 'would_link', 'wrote': False}]}
        report = {'run_id': 'large-fixture', 'mode': 'dry_run', 'state': 'complete',
                  'target': {'route': sync.ROUTE, 'guild': str(sync.GUILD_ID), 'account_label': ''},
                  'counts': dict.fromkeys(sync.COUNTERS, 0), 'elapsed_seconds': 1,
                  'members': [detail] * 140000,
                  'review': [{'tag': TAG, 'member': '<@' + USER + '>', 'status': 'unknown'}] * 140000}
        report['counts']['would_link'] = 140000
        assert len(BSON.encode(report)) > 16 * 1024 * 1024
        await store.finish('large-fixture', report)
        assert list(db.rows) == ['run:large-fixture']
        saved = db.rows['run:large-fixture']
        assert len(BSON.encode(saved)) < 2048
        assert saved['report']['counts']['would_link'] == 140000
        assert 'members' not in saved['report'] and 'review' not in saved['report']
        assert len(report['members']) == len(report['review']) == 140000
        assert report['members'][0]['results'][0]['status'] == 'would_link'
    asyncio.run(run())


def report_root(tmp_path, monkeypatch):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('.local/\n')
    local = tmp_path / '.local'
    local.mkdir(exist_ok=True)
    monkeypatch.setattr(cli, 'ROOT', tmp_path)
    return local


def test_private_publish_is_atomic_and_hash_bound(tmp_path, monkeypatch):
    path = report_root(tmp_path, monkeypatch) / 'detail.json'
    publisher = cli.ReportPublisher(path)
    report = {'state': 'complete', 'lists': {'would_link': [{'tag': TAG, 'member': '<@' + USER + '>'}]}}
    try:
        assert not path.exists()
        receipt = publisher.publish(report)
    finally:
        publisher.close()
    assert path.stat().st_mode & 0o777 == 0o600
    assert receipt == {'path': '.local/detail.json', 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    assert json.loads(path.read_text()) == report
    assert list(path.parent.iterdir()) == [path]


def test_atomic_publication_never_clobbers_a_racing_file(tmp_path, monkeypatch):
    path = report_root(tmp_path, monkeypatch) / 'detail.json'
    publisher = cli.ReportPublisher(path)
    path.write_text('concurrent file')
    try:
        with pytest.raises(FileExistsError):
            publisher.publish({'state': 'complete'})
    finally:
        publisher.close()
    assert path.read_text() == 'concurrent file'
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize('case', ['outside', 'symlink_directory', 'symlink_file', 'tracked'])
def test_report_path_refuses_escape_symlinks_and_tracked_files(tmp_path, monkeypatch, case):
    local = report_root(tmp_path, monkeypatch)
    outside = tmp_path / 'outside'
    outside.mkdir()
    if case == 'outside':
        path = outside / 'detail.json'
    elif case == 'symlink_directory':
        (local / 'escape').symlink_to(outside, target_is_directory=True)
        path = local / 'escape/detail.json'
    elif case == 'symlink_file':
        path = local / 'detail.json'
        path.symlink_to(outside / 'absent.json')
    else:
        path = local / 'detail.json'
        path.write_text('{}')
        subprocess.run(['git', '-C', str(tmp_path), 'add', '-f', str(path)], check=True)
        path.unlink()
    with pytest.raises(ValueError):
        cli.report_path(path)


def test_private_file_precedes_completed_mongo_receipt(tmp_path, monkeypatch):
    path = report_root(tmp_path, monkeypatch) / 'detail.json'
    publisher = cli.ReportPublisher(path)
    class OrderedCollection(Collection):
        async def update_one(self, query, update):
            if query['_id'].startswith('run:'):
                assert path.exists()
                detail = update['$set']['report']['detail']
                assert detail['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
            return await super().update_one(query, update)
    try:
        report, db, _ = asyncio.run(exercise(collection=OrderedCollection(), apply=False,
                                            publish_report=publisher.publish))
    finally:
        publisher.close()
    receipt = db.rows['run:' + report['run_id']]['report']
    assert receipt['detail']['path'] == '.local/detail.json'
    assert receipt['state'] == 'complete'
    assert len(db.rows) == 1
    assert json.loads(path.read_text())['lists']['would_link'][0]['member'] == '<@' + USER + '>'


def test_publication_failure_preserves_apply_recovery_without_complete_receipt():
    def fail(report):
        raise OSError('fixture publication failure')
    async def run():
        db = Collection()
        with pytest.raises(OSError):
            await exercise(collection=db, publish_report=fail)
        tags = [row for row in db.rows.values() if row.get('kind') == 'tag']
        assert len(tags) == 1 and tags[0]['wrote'] is True
        runs = [row for row in db.rows.values() if row.get('kind') == 'run']
        assert runs[0]['state'] == 'report_failed'
        assert runs[0]['report']['state'] == 'report_failed'
        assert tags[0]['run_id'] == runs[0]['report']['run_id']
        assert 'detail' not in runs[0]['report']
        assert 'apply-lock' not in db.rows
    asyncio.run(run())


def test_cancelled_write_is_recoverable_from_run_tag_receipt():
    async def run():
        db = Collection()
        create = AsyncMock(side_effect=asyncio.CancelledError())
        with pytest.raises(asyncio.CancelledError):
            await exercise(collection=db, create=create)
        row = db.rows['tag:' + TAG]
        assert row['status'] == 'unknown' and row['wrote'] is True
        run = db.rows['run:' + row['run_id']]
        assert run['state'] == 'interrupted'
        assert run['report']['counts']['unknown'] == 1
    asyncio.run(run())


def test_unsupported_atomic_rename_leaves_no_partial_or_final_file(tmp_path, monkeypatch):
    import errno
    path = report_root(tmp_path, monkeypatch) / 'detail.json'
    publisher = cli.ReportPublisher(path)
    def unsupported(*args):
        raise OSError(errno.ENOTSUP, 'fixture unsupported')
    monkeypatch.setattr(cli, 'rename_no_replace', unsupported)
    try:
        with pytest.raises(OSError):
            publisher.publish({'state': 'complete'})
    finally:
        publisher.close()
    assert not path.exists()
    assert list(path.parent.iterdir()) == []
