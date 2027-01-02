"""Recovery safety checks against actual SQLite files, without live services."""
import importlib.util
from pathlib import Path
import sqlite3
import pytest

spec = importlib.util.spec_from_file_location('cwl_backup', Path(__file__).parents[1] / 'tools/backup/cwl_backup.py')
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def test_missing_source_never_created(tmp_path):
    source, target = tmp_path / 'absent.sqlite', tmp_path / 'backup.sqlite'
    with pytest.raises(RuntimeError, match='missing or empty'):
        backup.snapshot(source, target)
    assert not source.exists()
    assert not target.exists()


def test_consistent_backup_includes_committed_wal_and_preserves_source(tmp_path):
    source, target = tmp_path / 'live.sqlite', tmp_path / 'backup.sqlite'
    with sqlite3.connect(source) as live:
        live.executescript('PRAGMA journal_mode=WAL; CREATE TABLE seasons(id INTEGER PRIMARY KEY);'
                          'CREATE TABLE signups(id INTEGER PRIMARY KEY, season INTEGER REFERENCES seasons(id));'
                          'INSERT INTO seasons VALUES(1); INSERT INTO signups VALUES(1,1);')
        counts = backup.snapshot(source, target)
        assert counts['signups'] == 1
        live.execute('INSERT INTO signups VALUES(2,1)')
        live.commit()
        assert backup.sqlite_check(target)['signups'] == 1
        assert backup.sqlite_check(source)['signups'] == 2


def test_invalid_snapshot_does_not_replace_good_backup(tmp_path):
    source, target = tmp_path / 'bad.sqlite', tmp_path / 'backup.sqlite'
    target.write_bytes(b'existing verified backup')
    with sqlite3.connect(source) as db:
        db.executescript('CREATE TABLE seasons(id INTEGER PRIMARY KEY);'
                        'CREATE TABLE signups(id INTEGER PRIMARY KEY, season INTEGER REFERENCES seasons(id));'
                        'INSERT INTO signups VALUES(1,999);')
    with pytest.raises(RuntimeError, match='foreign-key'):
        backup.snapshot(source, target)
    assert target.read_bytes() == b'existing verified backup'
    assert not target.with_suffix('.pending').exists()


def test_failed_tool_log_survives_success_and_stays_private(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    def fail(args, **kwargs):
        kwargs['stderr'].write('private diagnostic')
        return subprocess.CompletedProcess(args, 1, stdout='private stdout')
    monkeypatch.setattr(backup.subprocess, 'run', fail)
    with pytest.raises(RuntimeError, match='private diagnostics') as error:
        backup.command(['mongodump'], capture=True)
    assert 'private diagnostic' not in str(error.value).replace('private diagnostics', '')
    files = list((tmp_path/'tool-failures').glob('*.log'))
    assert len(files) == 1
    assert files[0].stat().st_mode & 0o777 == 0o600
    assert 'private stdout' in files[0].read_text()
    monkeypatch.setattr(backup.subprocess, 'run', lambda args, **kwargs: subprocess.CompletedProcess(args,0,stdout='ok'))
    assert backup.command(['restic'], capture=True) == 'ok'
    assert list((tmp_path/'tool-failures').glob('*.log')) == files


def test_timeout_retains_private_diagnostics(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    def timeout(args, **kwargs):
        raise subprocess.TimeoutExpired(args,1800)
    monkeypatch.setattr(backup.subprocess, 'run', timeout)
    with pytest.raises(RuntimeError, match='private diagnostics'):
        backup.command(['mongodump'])
    assert 'TimeoutExpired' in next((tmp_path/'tool-failures').glob('*.log')).read_text()


@pytest.mark.parametrize('failures',[1,3])
def test_dump_retries_without_partial_database(tmp_path,monkeypatch,failures):
    output=tmp_path/'dump';calls=[]
    def command(args):
        calls.append(args)
        assert not (output/'settings'/'partial').exists()
        if len(calls)<=failures:
            (output/'settings').mkdir(parents=True,exist_ok=True)
            (output/'settings'/'partial').write_text('partial')
            raise RuntimeError('network failed')
    monkeypatch.setattr(backup,'command',command)
    monkeypatch.setattr(backup.time,'sleep',lambda _:None)
    if failures==3:
        with pytest.raises(RuntimeError):backup.dump_database(tmp_path/'config','settings',output)
    else:backup.dump_database(tmp_path/'config','settings',output)
    assert len(calls)==min(failures+1,3)


@pytest.fixture
def artwork(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    images = SimpleNamespace(capture=lambda *args: 1, verify=lambda *args: 1)
    monkeypatch.setitem(sys.modules, 'command_images', images)
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    sleeps = []
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    return images, sleeps


def s3_error(code='InternalError', status=500):
    from botocore.exceptions import ClientError
    return ClientError({'Error': {'Code': code, 'Message': 'secret-fixture-credential'},
                        'ResponseMetadata': {'HTTPStatusCode': status},
                        'private': 'secret-fixture-credential'}, 'GetObject')


def test_artwork_transient_then_success(tmp_path, monkeypatch, artwork, capsys):
    images, sleeps = artwork
    calls = []
    def capture(*args):
        calls.append(args)
        if len(calls) == 1:
            raise s3_error()
        return 7
    monkeypatch.setattr(images, 'capture', capture)
    result = backup.protect_artwork(tmp_path)
    assert len(calls) == 2 and sleeps == [10]
    assert datetime_from(result['artwork_success']).utcoffset().total_seconds() == 0
    assert result['artwork_failing_since'] is None and result['artwork_error'] is None
    assert 'Dashboard artwork protected: 7 images' in capsys.readouterr().out


def datetime_from(value):
    from datetime import datetime
    return datetime.fromisoformat(value)


def test_artwork_exhaustion_keeps_first_streak_and_safe_warning(tmp_path, monkeypatch, artwork, capsys):
    images, sleeps = artwork
    calls = []
    def capture(*args):
        calls.append(args)
        raise s3_error()
    monkeypatch.setattr(images, 'capture', capture)
    monkeypatch.setattr(images, 'verify', lambda stage: 79)
    first = backup.protect_artwork(tmp_path)
    backup.status('cwl', **first)
    second = backup.protect_artwork(tmp_path)
    assert len(calls) == 6 and sleeps == [10, 30, 10, 30]
    assert first == second
    assert first['artwork_error'] == 'ClientError:InternalError'
    lines = capsys.readouterr().out.splitlines()
    assert lines == ['Dashboard artwork skipped after 3 tries (ClientError:InternalError); previous copy kept: 79 images'] * 2
    assert 'secret-fixture-credential' not in '\n'.join(lines)


@pytest.mark.parametrize('error', [s3_error('AccessDenied', 403), RuntimeError('Dashboard artwork exceeds backup size limit')])
def test_artwork_nontransient_skips_without_retry(tmp_path, monkeypatch, artwork, error):
    images, sleeps = artwork
    calls = []
    def capture(*args):
        calls.append(args)
        raise error
    monkeypatch.setattr(images, 'capture', capture)
    assert backup.protect_artwork(tmp_path)['artwork_error'].startswith(type(error).__name__)
    assert len(calls) == 1 and sleeps == []


@pytest.mark.parametrize('error', [OSError('disk full'), KeyError('R2_FIXTURE'), TypeError('fixture bug')])
def test_artwork_nonboto_errors_raise_without_skip(tmp_path, monkeypatch, artwork, capsys, error):
    images, sleeps = artwork
    def capture(*args):
        raise error
    monkeypatch.setattr(images, 'capture', capture)
    monkeypatch.setattr(images, 'verify', lambda *args: pytest.fail('must not verify as skip'))
    with pytest.raises(type(error)):
        backup.protect_artwork(tmp_path)
    assert sleeps == [] and capsys.readouterr().out == ''


@pytest.mark.parametrize('error', [s3_error('PreconditionFailed', 412), RuntimeError('Dashboard artwork changed during backup')])
def test_artwork_precondition_and_changed_retry(tmp_path, monkeypatch, artwork, error):
    images, sleeps = artwork
    calls = []
    def capture(*args):
        calls.append(args)
        if len(calls) == 1:
            raise error
        return 1
    monkeypatch.setattr(images, 'capture', capture)
    assert backup.protect_artwork(tmp_path)['artwork_error'] is None
    assert len(calls) == 2 and sleeps == [10]


@pytest.mark.parametrize('name,kwargs', [
    ('EndpointConnectionError', {'endpoint_url': 'https://fixture.invalid'}),
    ('ConnectTimeoutError', {'endpoint_url': 'https://fixture.invalid'}),
    ('ReadTimeoutError', {'endpoint_url': 'https://fixture.invalid'}),
    ('ConnectionClosedError', {'endpoint_url': 'https://fixture.invalid'}),
    ('ResponseStreamingError', {'error': 'fixture'}),
    ('IncompleteReadError', {'actual_bytes': 1, 'expected_bytes': 3}),
])
def test_artwork_botocore_transient_base_classes(tmp_path, monkeypatch, artwork, name, kwargs):
    import botocore.exceptions
    images, sleeps = artwork
    calls = []
    def capture(*args):
        calls.append(args)
        if len(calls) == 1:
            raise getattr(botocore.exceptions, name)(**kwargs)
        return 1
    monkeypatch.setattr(images, 'capture', capture)
    assert backup.protect_artwork(tmp_path)['artwork_error'] is None
    assert len(calls) == 2 and sleeps == [10]


def test_skip_verifies_before_warning_and_raises_corruption(tmp_path, monkeypatch, artwork, capsys):
    images, sleeps = artwork
    def capture(*args):
        raise s3_error('AccessDenied', 403)
    def verify(*args):
        raise RuntimeError('Restored dashboard artwork checksum mismatch')
    monkeypatch.setattr(images, 'capture', capture)
    monkeypatch.setattr(images, 'verify', verify)
    with pytest.raises(RuntimeError, match='checksum mismatch'):
        backup.protect_artwork(tmp_path)
    assert capsys.readouterr().out == ''


@pytest.mark.parametrize('skipped', [False, True])
def test_cwl_backup_persists_artwork_status_only_after_restic(tmp_path, monkeypatch, artwork, skipped):
    images, sleeps = artwork
    root = tmp_path / 'repo'
    home = tmp_path / 'home'
    config = tmp_path / 'config'
    (root / '.local').mkdir(parents=True)
    (home / '.config/systemd/user').mkdir(parents=True)
    config.mkdir()
    (config / 'r2-enabled').touch()
    source = root / 'fixture.sqlite'
    with sqlite3.connect(source) as db:
        db.executescript('CREATE TABLE seasons(id INTEGER); CREATE TABLE signups(id INTEGER); INSERT INTO seasons VALUES(1);')
    env_file = root / '.local/cwl-web.env'
    env_file.write_text('CWL_WEB_DB_PATH=' + str(source) + '\n')
    monkeypatch.setattr(backup, 'ROOT', root)
    monkeypatch.setattr(backup, 'HOME', home)
    monkeypatch.setattr(backup, 'CONFIG', config)
    monkeypatch.setattr(backup.os.path, 'ismount', lambda _: True)
    if skipped:
        def fail(*args):
            raise s3_error('AccessDenied', 403)
        monkeypatch.setattr(images, 'capture', fail)
    calls = []
    def restic(*args, **kwargs):
        assert not (tmp_path / 'cwl-status.json').exists()
        calls.append(('restic', args))
    def command(*args, **kwargs):
        assert (tmp_path / 'cwl-status.json').exists()
        calls.append(('remote', args))
    monkeypatch.setattr(backup, 'restic', restic)
    monkeypatch.setattr(backup, 'restic_env', lambda remote: {})
    monkeypatch.setattr(backup, 'command', command)
    backup.backup('cwl')
    import json
    status = json.loads((tmp_path / 'cwl-status.json').read_text())
    assert status['local_success'] and status['remote_success']
    assert bool(status['artwork_error']) is skipped
    assert bool(status['artwork_failing_since']) is skipped
    assert ('artwork_success' in status) is not skipped
    assert calls[0][0] == 'restic' and calls[1][0] == 'remote'
    assert calls[0][1][:5] == ('backup', '--tag', 'cwl', '--host', 'wu-cwl')
    stage = tmp_path / 'cwl'
    assert (stage / 'cwl-web.env').read_bytes() == env_file.read_bytes()
    assert backup.sqlite_check(stage / 'cwl.sqlite') == backup.sqlite_check(source)
    assert (stage / 'manifest.json').is_file()


@pytest.mark.parametrize('name,kwargs', [
    ('ResponseStreamingError', {'error': 'fixture'}),
    ('IncompleteReadError', {'actual_bytes': 1, 'expected_bytes': 3}),
])
def test_body_read_failure_retries_real_capture_and_kept_copy_verifies(tmp_path, monkeypatch, name, kwargs):
    import io
    import sys
    import botocore.exceptions
    from types import SimpleNamespace as NS
    spec = importlib.util.spec_from_file_location('fixture_images', Path(__file__).parents[1] / 'tools/backup/command_images.py')
    images = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(images)
    calls = []
    closed = []
    class BrokenBody:
        def read(self, size):
            raise getattr(botocore.exceptions, name)(**kwargs)
        def close(self):
            closed.append(True)
    def get(**kwargs):
        calls.append(kwargs)
        return {'Body': BrokenBody() if len(calls) == 1 else io.BytesIO(b'new')}
    client = NS(get_paginator=lambda _: NS(paginate=lambda **kw: [{'Contents': [
        {'Key': 'clans/image.png', 'ETag': 'v2', 'Size': 3}]}]), get_object=get)
    capture = images.capture
    images.capture = lambda root, stage: capture(root, stage, client, 'fixture')
    monkeypatch.setitem(sys.modules, 'command_images', images)
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    sleeps = []
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    result = backup.protect_artwork(tmp_path)
    assert result['artwork_error'] is None
    assert len(calls) == 2 and sleeps == [10] and closed == [True]
    assert images.verify(tmp_path) == 1


def test_skipped_real_capture_preserves_and_verifies_previous_copy(tmp_path, monkeypatch, capsys):
    import io
    import sys
    from types import SimpleNamespace as NS
    spec = importlib.util.spec_from_file_location('fixture_images', Path(__file__).parents[1] / 'tools/backup/command_images.py')
    images = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(images)
    client = NS(get_paginator=lambda _: NS(paginate=lambda **kw: [{'Contents': [
        {'Key': 'clans/image.png', 'ETag': 'v1', 'Size': 3}]}]),
        get_object=lambda **kw: {'Body': io.BytesIO(b'old')})
    assert images.capture(tmp_path, tmp_path, client, 'fixture') == 1
    before = {path.name: path.read_bytes() for path in (tmp_path / 'command-images').iterdir()}
    def pages(**kwargs):
        raise s3_error('AccessDenied', 403)
    client.get_paginator = lambda _: NS(paginate=pages)
    capture = images.capture
    images.capture = lambda root, stage: capture(root, stage, client, 'fixture')
    monkeypatch.setitem(sys.modules, 'command_images', images)
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    monkeypatch.setattr(backup.time, 'sleep', lambda _: pytest.fail('no nontransient retry'))
    assert backup.protect_artwork(tmp_path)['artwork_error'] == 'ClientError:AccessDenied'
    assert images.verify(tmp_path) == 1
    assert {path.name: path.read_bytes() for path in (tmp_path / 'command-images').iterdir()} == before
    assert 'previous copy kept: 1 images' in capsys.readouterr().out


def test_restic_failure_does_not_persist_new_artwork_status(tmp_path, monkeypatch, artwork):
    images, sleeps = artwork
    root = tmp_path / 'repo'
    home = tmp_path / 'home'
    (root / '.local').mkdir(parents=True)
    (home / '.config/systemd/user').mkdir(parents=True)
    env_file = root / '.local/cwl-web.env'
    env_file.write_text('CWL_WEB_DB_PATH=' + str(root / 'fixture.sqlite') + '\n')
    monkeypatch.setattr(backup, 'ROOT', root)
    monkeypatch.setattr(backup, 'HOME', home)
    monkeypatch.setattr(backup, 'CONFIG', tmp_path / 'config')
    monkeypatch.setattr(backup.os.path, 'ismount', lambda _: True)
    def snapshot(source, target):
        target.write_bytes(b'fixture snapshot')
        return {'seasons': 1, 'signups': 0}
    monkeypatch.setattr(backup, 'snapshot', snapshot)
    def restic(*args, **kwargs):
        raise RuntimeError('fixture Restic failure')
    monkeypatch.setattr(backup, 'restic', restic)
    with pytest.raises(RuntimeError, match='Restic failure'):
        backup.backup('cwl')
    assert not (tmp_path / 'cwl-status.json').exists()



def test_manifest_disk_failure_cannot_be_skipped_as_provider_failure(tmp_path, monkeypatch, capsys):
    import sys
    import traceback
    from types import SimpleNamespace as NS
    spec = importlib.util.spec_from_file_location('fixture_images', Path(__file__).parents[1] / 'tools/backup/command_images.py')
    images = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(images)
    first_error = s3_error('AccessDenied', 403)
    def pages(**kwargs):
        raise first_error
    client = NS(get_paginator=lambda _: NS(paginate=pages))
    capture = images.capture
    images.capture = lambda root, stage: capture(root, stage, client, 'fixture')
    original_write = Path.write_text
    def write(path, *args, **kwargs):
        if path.name == 'manifest.pending':
            raise OSError('fixture disk full')
        return original_write(path, *args, **kwargs)
    root = tmp_path / 'repo'
    (root / '.local').mkdir(parents=True)
    env_file = root / '.local/cwl-web.env'
    env_file.write_text('CWL_WEB_DB_PATH=' + str(root / 'fixture.sqlite') + '\n')
    def snapshot(source, target):
        target.write_bytes(b'fixture snapshot')
        return {'seasons': 1, 'signups': 0}
    monkeypatch.setattr(backup, 'ROOT', root)
    monkeypatch.setattr(backup, 'snapshot', snapshot)
    monkeypatch.setattr(backup.os.path, 'ismount', lambda _: True)
    monkeypatch.setattr(Path, 'write_text', write)
    monkeypatch.setitem(sys.modules, 'command_images', images)
    monkeypatch.setattr(backup, 'STATE', tmp_path)
    monkeypatch.setattr(backup.time, 'sleep', lambda _: pytest.fail('local failure must not retry'))
    monkeypatch.setattr(backup, 'restic', lambda *args, **kwargs: pytest.fail('local failure must stop before Restic'))
    with pytest.raises(RuntimeError, match='manifest persistence failed') as raised:
        backup.backup('cwl')
    assert raised.value.capture_error is first_error
    assert isinstance(first_error.__cause__, OSError)
    assert first_error.response['Error']['Message'] == 'secret-fixture-credential'
    rendered = ''.join(traceback.format_exception(raised.value))
    assert 'secret-fixture-credential' not in rendered
    assert 'fixture disk full' not in rendered
    assert raised.value.__suppress_context__
    assert capsys.readouterr().out == ''
    assert not (tmp_path / 'cwl-status.json').exists()


@pytest.mark.parametrize('code', [
    'https://example.invalid/key-secret-token',
    'InternalError\nsecret-fixture-credential',
    {'secret': 'fixture-credential'},
])
def test_unknown_provider_code_cannot_leak_into_warning_or_status(tmp_path, monkeypatch, artwork, capsys, code):
    images, sleeps = artwork
    def capture(*args):
        raise s3_error(code, 403)
    monkeypatch.setattr(images, 'capture', capture)
    result = backup.protect_artwork(tmp_path)
    backup.status('cwl', **result)
    assert result['artwork_error'] == 'ClientError:UnknownCode'
    assert capsys.readouterr().out == (
        'Dashboard artwork skipped after 1 tries (ClientError:UnknownCode); previous copy kept: 1 images\n')
    assert 'secret' not in (tmp_path / 'cwl-status.json').read_text()


def test_local_backup_uses_online_snapshot_and_keeps_independent_receipt(tmp_path):
    from test_dashboard_local_store import completed, session
    from utils.dashboard_local_store import completion_path, local_path
    source = tmp_path / 'main.sqlite'
    target = tmp_path / 'backup.sqlite'
    store = completed(source)
    store.create_session(session(), now=100)
    store.claim_delivery('sub', 'event', 60, 200)
    with sqlite3.connect(store.path) as live:
        live.execute("INSERT INTO push_deliveries VALUES('other','event',60,200)")
        live.commit()
        manifest = backup.snapshot_local(source, target)
        assert manifest['counts'] == {'sessions': 1, 'push_deliveries': 2, 'migration_complete': 1}
        assert local_path(target).stat().st_mode & 0o777 == 0o600
        assert completion_path(target).stat().st_mode & 0o777 == 0o600
        backup.verify_local(target, manifest)
        live.execute("DELETE FROM push_deliveries")
        live.commit()
        assert backup.sqlite_check(local_path(target), local=True)['push_deliveries'] == 2


def test_local_backup_refuses_missing_completed_ledger(tmp_path):
    from test_dashboard_local_store import completed
    from utils.dashboard_local_store import LocalStoreUnavailable, local_path
    source = tmp_path / 'main.sqlite'
    completed(source)
    local_path(source).unlink()
    with pytest.raises(LocalStoreUnavailable):
        backup.snapshot_local(source, tmp_path / 'backup.sqlite')
    assert not local_path(source).exists()


def test_legacy_backup_removes_stale_local_artifacts(tmp_path):
    from utils.dashboard_local_store import completion_path, local_path
    source = tmp_path / 'main.sqlite'
    target = tmp_path / 'backup.sqlite'
    local_path(target).write_bytes(b'stale')
    completion_path(target).write_bytes(b'stale')
    assert backup.snapshot_local(source, target) is None
    assert not local_path(target).exists()
    assert not completion_path(target).exists()
    backup.verify_local(target, None)


@pytest.mark.parametrize('failure', ['absent-collection', 'parts-only', 'unrelated-head'])
def test_complete_mongo_export_requires_routed_head(tmp_path, monkeypatch, failure):
    import gzip
    import json
    from bson import BSON
    from test_dashboard_changed_parts404 import leased_image
    from utils.cwl_dashboard_state import DashboardDurabilityError

    monkeypatch.setenv('MONGODB_ROUTES', json.dumps({
        'cwl_dashboard_state': {'database': 'routedsettings404', 'collection': 'image404'},
    }))
    head, parts = leased_image()
    def dump(credentials, name, output, **kwargs):
        folder = output / name
        folder.mkdir(parents=True)
        if failure == 'absent-collection':
            return
        collection = 'unrelated' if failure == 'unrelated-head' else 'image404'
        rows = [head, *parts.values()] if failure == 'unrelated-head' else list(parts.values())
        with gzip.open(folder / (collection + '.bson.gz'), 'wb') as file:
            for row in rows:
                file.write(BSON.encode(row))
    monkeypatch.setattr(backup, 'dump_database', lambda credentials, name, output, **kwargs: None)
    monkeypatch.setattr(backup, 'dashboard_dump_query', lambda *args: {
        '$or': [{}, {'_id': {'$in': []}}, {'last_used_at': {'$gte': backup.datetime.now(backup.timezone.utc)}}],
    })
    monkeypatch.setattr(backup, 'command', lambda args: dump(None, 'routedsettings404', args[-1]))
    with pytest.raises(DashboardDurabilityError, match='missing'):
        backup.dump_complete_databases(tmp_path / 'fixture-config', ['routedsettings404'], tmp_path / 'dump')


def test_complete_mongo_export_preserves_other_database_scope(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv('MONGODB_ROUTES', json.dumps({
        'cwl_dashboard_state': {'database': 'routedsettings404', 'collection': 'image404'},
    }))
    monkeypatch.setattr(backup, 'dump_database', lambda credentials, name, output: (output / name).mkdir(parents=True))
    assert backup.dump_complete_databases(tmp_path / 'fixture-config', ['other_database'], tmp_path / 'dump') == 0


@pytest.mark.parametrize('case', [
    'complete', 'recent-extra', 'rollover', 'still-missing', 'no-metadata',
    'bad-gzip', 'bad-metadata', 'corrupt-image', 'absent-options', 'wrong-options',
    'old-extra', 'corrupt-extra', 'old-requested', 'corrupt-requested',
])
def test_dashboard_export_filters_and_retries_only_routed_collection(tmp_path, monkeypatch, case):
    import gzip
    import hashlib
    import json
    import zlib
    from copy import deepcopy
    from datetime import datetime, timedelta, timezone

    from bson import BSON, json_util
    from test_dashboard_changed_parts404 import leased_image
    from tools.backup.dashboard_image import documents
    from utils.cwl_dashboard_state import DashboardDurabilityError, DashboardPartMissing
    from utils.mongo_routes import Namespace

    namespace = Namespace('dashboard-fixture', 'routed-image')
    output, config = tmp_path / 'dump', tmp_path / 'fixture-config'
    database_calls, collection_calls, cutoffs = [], [], []
    head, parts = leased_image()
    now = datetime(2026, 12, 31, 23, 0, 0, 123456, tzinfo=timezone.utc)
    for part in parts.values():
        part['last_used_at'] = now - timedelta(hours=2)
    raw_extra = b'\n-- fixture during export\n'
    extra = {'_id': hashlib.sha256(raw_extra).hexdigest(), 'payload': zlib.compress(raw_extra),
             'raw_bytes': len(raw_extra),
             'last_used_at': (now - timedelta(minutes=5)).replace(microsecond=123000)}
    newer_head = deepcopy(head)
    newer_head['revision'] += 1
    newer_head['parts'] = [*head['parts'], extra['_id']]
    raw = b''.join(zlib.decompress(parts[key]['payload']) for key in head['parts']) + raw_extra
    newer_head.update(sha256=hashlib.sha256(raw).hexdigest(), raw_bytes=len(raw))
    role = {'_id': 'pool-role-progress', 'members': [1, 2]}
    hash_role = {'_id': 'a' * 64, 'kind': 'role-progress'}
    document_role = {'_id': {'scope': 'role-progress'}, 'kind': 'document-id'}
    image, metadata = namespace.collection + '.bson.gz', namespace.collection + '.metadata.json.gz'

    def dump_database(credentials, name, destination, **kwargs):
        assert credentials == config and destination == output
        database_calls.append((name, kwargs))
        folder = destination / name
        folder.mkdir(parents=True)
        (folder / 'other.bson.gz').write_bytes(name.encode())
        assert not (folder / image).exists()

    def query(credentials, route):
        assert credentials == config and route == namespace
        cutoff = (now - timedelta(minutes=5)).replace(microsecond=123000) + timedelta(seconds=len(cutoffs))
        cutoffs.append(cutoff)
        return {'$or': [
            {'$nor': [{'_id': {'$regex': '^[a-f0-9]{64}$'},
                       'payload': {'$exists': True}, 'raw_bytes': {'$exists': True},
                       'last_used_at': {'$exists': True}}]},
            {'_id': {'$in': [*parts, extra['_id']] if case in {'old-requested', 'corrupt-requested'} else list(parts)}},
            {'last_used_at': {'$gte': cutoff}},
        ]}

    def dump_collection(args):
        assert args[:8] == [
            backup.MONGO_TOOLS / 'mongodump', '--config', config,
            '--db', namespace.database, '--collection', namespace.collection, '--queryFile',
        ]
        assert args[9:-1] == ['--gzip', '--out']
        destination = args[-1]
        assert destination.parent == tmp_path and destination != output
        selected = json_util.loads(args[8].read_text(), json_options=json_util.JSONOptions(tz_aware=True))
        expected_requested = [*parts, extra['_id']] if case in {'old-requested', 'corrupt-requested'} else list(parts)
        assert selected['$or'][1]['_id']['$in'] == expected_requested
        assert selected['$or'][2]['last_used_at']['$gte'] == cutoffs[-1]
        assert '$date' in args[8].read_text()
        assert args[8].stat().st_mode & 0o777 == 0o600
        collection_calls.append(args)
        folder = destination / namespace.database
        folder.mkdir()
        first = len(collection_calls) == 1
        selected_head = deepcopy(newer_head if case == 'rollover' else head)
        if case == 'corrupt-image':
            selected_head['sha256'] = 'f' * 64
        rows = [selected_head, role, hash_role, document_role]
        complete_initial = case != 'complete' and case != 'still-missing'
        if complete_initial or (not first and case != 'still-missing'):
            rows += list(parts.values())
        if case in {'recent-extra', 'rollover', 'old-extra', 'corrupt-extra', 'old-requested', 'corrupt-requested'}:
            exported_extra = deepcopy(extra)
            if case in {'old-extra', 'old-requested', 'corrupt-requested'}:
                exported_extra['last_used_at'] = now - timedelta(seconds=310)
            if case == 'corrupt-extra':
                exported_extra['payload'] = b'not compressed'
            if case == 'corrupt-requested':
                exported_extra['payload'] = zlib.compress(b'x' * len(raw_extra))
            rows.append(exported_extra)
        with gzip.open(folder / image, 'wb') as file:
            for row in rows:
                file.write(BSON.encode(row))
        if case == 'bad-gzip':
            (folder / metadata).write_bytes(b'not gzip')
        elif case != 'no-metadata':
            value = {'options': {'validator': {}}, 'indexes': [{'name': '_id_'}]}
            if case == 'absent-options':
                del value['options']
            if case == 'wrong-options':
                value['options'] = []
            with gzip.open(folder / metadata, 'wt', encoding='utf-8') as file:
                json.dump([] if case == 'bad-metadata' else value, file)

    monkeypatch.setattr(backup, 'dump_database', dump_database)
    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', dump_collection)
    names = ['settings-fixture', namespace.database]
    success = case in {'complete', 'recent-extra', 'rollover', 'absent-options', 'old-requested'}
    if success:
        assert backup.dump_complete_databases(config, names, output, namespace=namespace) == 1
    else:
        exception = DashboardPartMissing if case == 'still-missing' else (
            DashboardDurabilityError if case in {'corrupt-image', 'old-extra', 'corrupt-extra', 'corrupt-requested'} else RuntimeError)
        with pytest.raises(exception):
            backup.dump_complete_databases(config, names, output, namespace=namespace)

    assert database_calls == [
        ('settings-fixture', {}), (namespace.database, {'exclude_collection': namespace.collection}),
    ]
    expected_attempts = 2 if case in {'complete', 'still-missing'} else 1
    assert len(collection_calls) == len(cutoffs) == expected_attempts
    if expected_attempts == 2:
        assert cutoffs[1] > cutoffs[0]
        assert collection_calls[0][-1] != collection_calls[1][-1]
    for name in names:
        assert (output / name / 'other.bson.gz').read_bytes() == name.encode()
    if success:
        exported = list(documents(output / namespace.database / image))
        assert document_role in exported
        ids = {row['_id'] for row in exported if isinstance(row['_id'], str)}
        expected_ids = {head['_id'], role['_id'], hash_role['_id'], *parts}
        if case in {'recent-extra', 'rollover', 'old-requested'}:
            expected_ids.add(extra['_id'])
        assert ids == expected_ids
        with gzip.open(output / namespace.database / metadata, 'rt') as file:
            restored_metadata = json.load(file)
        assert restored_metadata.get('options', {}) == ({} if case == 'absent-options' else {'validator': {}})
    else:
        assert not (output / namespace.database / image).exists()
        assert not (output / namespace.database / metadata).exists()
    assert not list(tmp_path.glob('dashboard-export-*'))


def test_dashboard_query_uses_cutoff_before_current_head_read(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from test_dashboard_changed_parts404 import leased_image
    from utils.mongo_routes import Namespace

    namespace = Namespace('routed-database', 'custom-image')
    head, parts = leased_image()
    config = tmp_path / 'private-config'
    config.write_text(json.dumps({'uri': 'mongodb://fixture.invalid/'}))
    now = datetime(2026, 12, 31, 23, 0, 0, 123456, tzinfo=timezone.utc)
    events = []
    def clock(zone):
        assert zone == timezone.utc
        events.append('clock')
        return now
    client = MagicMock()
    collection = client.__enter__.return_value.__getitem__.return_value.__getitem__.return_value.with_options.return_value
    def read_head(query):
        events.append('head')
        assert query == {'_id': 'warriors-united-dashboard'}
        return head
    collection.find_one.side_effect = read_head
    monkeypatch.setattr('pymongo.MongoClient', lambda *args, **kwargs: client)
    monkeypatch.setattr(backup, 'datetime', SimpleNamespace(now=clock))
    query = backup.dashboard_dump_query(config, namespace)
    assert query == {'$or': [
        {'$nor': [{'_id': {'$regex': '^[a-f0-9]{64}$'},
                   'payload': {'$exists': True}, 'raw_bytes': {'$exists': True},
                   'last_used_at': {'$exists': True}}]},
        {'_id': {'$in': list(parts)}},
        {'last_used_at': {'$gte': (now - timedelta(minutes=5)).replace(microsecond=123000)}},
    ]}
    assert events == ['clock', 'head']
    cutoff = query['$or'][2]['last_used_at']['$gte']
    assert cutoff.microsecond == 123000
    from bson import json_util
    encoded = json_util.dumps(query)
    decoded = json_util.loads(encoded, json_options=json_util.JSONOptions(tz_aware=True))
    assert decoded['$or'][2]['last_used_at']['$gte'] == cutoff
    concern = client.__enter__.return_value.__getitem__.return_value.__getitem__.return_value.with_options.call_args.kwargs
    assert concern['read_concern'].level == 'majority'
    assert concern['read_preference'].name == 'Primary'
    head['format'] = 1
    assert backup.dashboard_dump_query(config, namespace)['$or'][1] == {'_id': {'$in': []}}
    collection.find_one.side_effect = lambda query: None
    from utils.cwl_dashboard_state import DashboardDurabilityError
    with pytest.raises(DashboardDurabilityError, match='missing'):
        backup.dashboard_dump_query(config, namespace)


@pytest.mark.parametrize('failures', [1, 2, 3])
def test_dashboard_command_errors_retry_three_fresh_exports(tmp_path, monkeypatch, failures):
    import gzip
    import json
    from datetime import datetime, timezone
    from bson import BSON
    from test_dashboard_changed_parts404 import leased_image
    from utils.mongo_routes import Namespace

    head, parts = leased_image()
    calls, sleeps, queries = [], [], []
    namespace = Namespace('fixture-db', 'image')
    output = tmp_path / 'dump'
    def query(*args):
        queries.append(True)
        return {'$or': [{}, {'_id': {'$in': list(parts)}}, {'last_used_at': {'$gte': datetime.now(timezone.utc)}}]}
    def command(args):
        destination = args[-1]
        assert not destination.exists() or not (destination / namespace.database).exists()
        calls.append(destination)
        folder = destination / namespace.database
        folder.mkdir()
        if len(calls) <= failures:
            (folder / 'partial').write_bytes(b'partial')
            raise RuntimeError('synthetic transport failure')
        with gzip.open(folder / 'image.bson.gz', 'wb') as file:
            for row in [head, *parts.values()]:
                file.write(BSON.encode(row))
        with gzip.open(folder / 'image.metadata.json.gz', 'wt') as file:
            json.dump({'indexes': []}, file)
    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', command)
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    if failures == 3:
        with pytest.raises(RuntimeError, match='transport'):
            backup.dump_dashboard_collection(tmp_path / 'config', namespace, output)
    else:
        assert backup.dump_dashboard_collection(tmp_path / 'config', namespace, output) == 1
    assert len(calls) == len(queries) == min(failures + 1, 3)
    assert len(set(calls)) == len(calls)
    assert sleeps == [2, 5][:min(failures, 2)]
    assert not list(tmp_path.glob('dashboard-export-*'))


@pytest.mark.parametrize('failures', [1, 2, 3])
def test_dashboard_head_errors_share_bounded_transport_retry(tmp_path, monkeypatch, failures):
    import gzip
    import json
    from datetime import datetime, timezone

    from bson import BSON
    from pymongo.errors import ConnectionFailure
    from test_dashboard_changed_parts404 import leased_image
    from utils.mongo_routes import Namespace

    head, parts = leased_image()
    namespace = Namespace('fixture-db', 'image')
    reads, commands, sleeps = [], [], []

    def query(*args):
        reads.append(True)
        if len(reads) <= failures:
            raise ConnectionFailure('synthetic unavailable head')
        return {'$or': [{}, {'_id': {'$in': list(parts)}},
                        {'last_used_at': {'$gte': datetime.now(timezone.utc)}}]}

    def command(args):
        commands.append(args)
        folder = args[-1] / namespace.database
        folder.mkdir()
        with gzip.open(folder / 'image.bson.gz', 'wb') as file:
            for row in [head, *parts.values()]:
                file.write(BSON.encode(row))
        with gzip.open(folder / 'image.metadata.json.gz', 'wt') as file:
            json.dump({'indexes': []}, file)

    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', command)
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    if failures == 3:
        with pytest.raises(ConnectionFailure):
            backup.dump_dashboard_collection(tmp_path / 'config', namespace, tmp_path / 'dump')
    else:
        assert backup.dump_dashboard_collection(tmp_path / 'config', namespace, tmp_path / 'dump') == 1
    assert len(reads) == min(failures + 1, 3)
    assert len(commands) == (0 if failures == 3 else 1)
    assert sleeps == [2, 5][:min(failures, 2)]
    assert not list(tmp_path.glob('dashboard-export-*'))


def test_dashboard_invalid_head_is_not_a_transport_retry(tmp_path, monkeypatch):
    from utils.cwl_dashboard_state import DashboardDurabilityError
    from utils.mongo_routes import Namespace

    reads = []
    def query(*args):
        reads.append(True)
        raise DashboardDurabilityError('synthetic malformed manifest')
    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', lambda args: pytest.fail('No command for invalid head'))
    monkeypatch.setattr(backup.time, 'sleep', lambda _: pytest.fail('No retry for invalid head'))
    with pytest.raises(DashboardDurabilityError, match='malformed'):
        backup.dump_dashboard_collection(tmp_path / 'config', Namespace('fixture-db', 'image'), tmp_path / 'dump')
    assert len(reads) == 1
    assert not list(tmp_path.glob('dashboard-export-*'))


@pytest.mark.parametrize('retry_kind', ['command', 'missing'])
@pytest.mark.parametrize('lineage', ['hash', 'cutoff'])
def test_dashboard_selection_belongs_only_to_successful_attempt(tmp_path, monkeypatch, retry_kind, lineage):
    import gzip
    import hashlib
    import json
    import zlib
    from datetime import datetime, timedelta, timezone

    from bson import BSON
    from test_dashboard_changed_parts404 import leased_image
    from utils.cwl_dashboard_state import DashboardDurabilityError
    from utils.mongo_routes import Namespace

    head, parts = leased_image()
    namespace = Namespace('fixture-db', 'image')
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    raw = b'\n-- requested by abandoned attempt\n'
    old = {'_id': hashlib.sha256(raw).hexdigest(), 'payload': zlib.compress(raw),
           'raw_bytes': len(raw), 'last_used_at': now - timedelta(seconds=310)}
    reads, destinations, sleeps = [], [], []
    def query(*args):
        reads.append(True)
        selected = [*parts, old['_id']] if lineage == 'hash' and len(reads) == 1 else list(parts)
        minutes = 6 if lineage == 'cutoff' and len(reads) == 1 else 5
        return {'$or': [{}, {'_id': {'$in': selected}},
                        {'last_used_at': {'$gte': now - timedelta(minutes=minutes)}}]}
    def command(args):
        destination = args[-1]
        destinations.append(destination)
        folder = destination / namespace.database
        folder.mkdir()
        if len(destinations) == 1 and retry_kind == 'command':
            (folder / 'partial').write_bytes(b'incomplete')
            raise RuntimeError('synthetic command failure')
        rows = [head] if len(destinations) == 1 else [head, *parts.values(), old]
        with gzip.open(folder / 'image.bson.gz', 'wb') as file:
            for row in rows:
                file.write(BSON.encode(row))
        with gzip.open(folder / 'image.metadata.json.gz', 'wt') as file:
            json.dump({'indexes': []}, file)
    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', command)
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    with pytest.raises(DashboardDurabilityError, match='extra'):
        backup.dump_dashboard_collection(tmp_path / 'config', namespace, tmp_path / 'dump')
    assert len(reads) == len(destinations) == 2
    assert len(set(destinations)) == 2
    assert sleeps == ([2] if retry_kind == 'command' else [])
    assert not (tmp_path / 'dump' / namespace.database / 'image.bson.gz').exists()
    assert not list(tmp_path.glob('dashboard-export-*'))


def test_dashboard_query_and_command_share_three_attempt_budget(tmp_path, monkeypatch):
    import gzip
    import json
    from datetime import datetime, timezone

    from bson import BSON
    from pymongo.errors import ConnectionFailure
    from test_dashboard_changed_parts404 import leased_image
    from utils.mongo_routes import Namespace

    head, parts = leased_image()
    reads, commands, sleeps = [], [], []
    namespace = Namespace('fixture-db', 'image')
    def query(*args):
        reads.append(True)
        if len(reads) == 1:
            raise ConnectionFailure('first head unavailable')
        return {'$or': [{}, {'_id': {'$in': list(parts)}},
                        {'last_used_at': {'$gte': datetime.now(timezone.utc)}}]}
    def command(args):
        commands.append(args)
        if len(commands) == 1:
            raise RuntimeError('second attempt command failed')
        folder = args[-1] / namespace.database
        folder.mkdir()
        with gzip.open(folder / 'image.bson.gz', 'wb') as file:
            for row in [head, *parts.values()]:
                file.write(BSON.encode(row))
        with gzip.open(folder / 'image.metadata.json.gz', 'wt') as file:
            json.dump({'indexes': []}, file)
    monkeypatch.setattr(backup, 'dashboard_dump_query', query)
    monkeypatch.setattr(backup, 'command', command)
    monkeypatch.setattr(backup.time, 'sleep', sleeps.append)
    assert backup.dump_dashboard_collection(tmp_path / 'config', namespace, tmp_path / 'dump') == 1
    assert len(reads) == 3 and len(commands) == 2 and sleeps == [2, 5]
