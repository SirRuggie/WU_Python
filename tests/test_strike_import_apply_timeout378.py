"""Large import payloads are read only by the background apply operation."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
from pymongo.errors import NetworkTimeout

from test_strike_import_war_filter import setup_import


PROJECTION = {'_id': 1, 'guild_id': 1, 'actor_id': 1, 'expires_at': 1, 'war_keys': 1}


class PreviewReads:
    """Apply the exact type, ownership and inclusion projection used by Mongo."""
    def __init__(self, rows, active):
        self.rows = rows
        self.active = active
        self.reads = []

    async def find_one(self, query, projection=None):
        self.reads.append((deepcopy(query), deepcopy(projection), list(self.active)))
        row = self.rows.get(query['_id'])
        if row is None:
            return None
        if any(row.get(key) != query[key] for key in ('guild_id', 'actor_id')):
            return None
        if row['expires_at'] <= query['expires_at']['$gt']:
            return None
        if '$expr' in query:
            assert query['$expr'] == {'$eq': [{'$type': '$approved_row_wars'}, 'object']}
            if not isinstance(row.get('approved_row_wars'), dict):
                return None
        if projection is not None:
            assert projection == PROJECTION
            assert not self.active
            return {key: row[key] for key in projection if key in row}
        assert self.active == [120]
        return deepcopy(row)


async def fixture(monkeypatch):
    db, ledger, wars = setup_import()
    preview = await ledger.preview_import(123, wars[:2], 9)
    key = preview['war_list'][0]['war_key']
    active = []

    @contextmanager
    def timeout(seconds):
        active.append(seconds)
        try:
            yield
        finally:
            active.pop()

    monkeypatch.setattr('utils.strike_store.pymongo.timeout', timeout)
    reads = PreviewReads(db.strike_imports.rows, active)
    db.strike_imports = reads
    return db, ledger, preview['preview_id'], key, reads


def test_validation_projects_metadata_and_apply_reads_full_preview_once(monkeypatch):
    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        reads.rows[preview]['approved_rows']['large-fixture-row'] = 'x' * 2_100_000
        before = deepcopy(db.strike_records.rows)
        validated = await ledger.validate_import_selection(123, preview, 9, [key])
        assert set(validated) == set(PROJECTION)
        assert db.strike_records.rows == before
        assert len(reads.reads) == 1
        assert reads.reads[0][1:] == (PROJECTION, [])
        result = await ledger.apply_import(123, preview, 9, war_keys=[key])
        assert result['applied'] == 3 and result['strikes'] == 2
        assert len(reads.reads) == 2
        assert reads.reads[1][1:] == (None, [120])
        assert not reads.active
    asyncio.run(run())


@pytest.mark.parametrize('map_value', [None, [], [{}], 'invalid'])
def test_legacy_or_nonobject_map_keeps_new_preview_error_without_loading_it(monkeypatch, map_value):
    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        reads.rows[preview]['approved_row_wars'] = map_value
        with pytest.raises(ValueError, match='Create a new preview'):
            await ledger.validate_import_selection(123, preview, 9, [key])
        assert len(reads.reads) == 2
        assert all(projection == PROJECTION for _query, projection, _active in reads.reads)
        assert db.strike_records.rows == {}
    asyncio.run(run())


@pytest.mark.parametrize('mutation,error', [
    ('actor', 'belongs to another staff member'),
    ('guild', 'belongs to another staff member'),
    ('expired', 'expired'),
    ('war_keys', 'Create a new preview'),
    ('selection', 'Select wars to import'),
])
def test_projected_validation_preserves_authority_and_errors(monkeypatch, mutation, error):
    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        actor, guild, selected = 9, 123, [key]
        if mutation == 'actor':
            actor = 10
        elif mutation == 'guild':
            guild = 124
        elif mutation == 'expired':
            reads.rows[preview]['expires_at'] = datetime.now(timezone.utc) - timedelta(seconds=1)
        elif mutation == 'war_keys':
            reads.rows[preview].pop('war_keys')
        else:
            selected = ['unknown']
        with pytest.raises(ValueError, match=error):
            await ledger.validate_import_selection(guild, preview, actor, selected)
        assert all(projection == PROJECTION for _query, projection, _active in reads.reads)
        assert db.strike_records.rows == {}
    asyncio.run(run())


def test_full_load_failure_writes_nothing_and_job_reports_failure(monkeypatch):
    from cwl_web import strikes

    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        original = reads.find_one

        async def failing(query, projection=None):
            if projection is None:
                assert reads.active == [120]
                raise NetworkTimeout('Synthetic full read timed out')
            return await original(query, projection)

        reads.find_one = failing
        row = {'kind': 'apply'}
        await strikes._run_job(row, lambda: ledger.apply_import(123, preview, 9, war_keys=[key]))
        assert row['status'] == 'failed'
        assert row['error'] == 'Import could not complete. Try again; existing records will not be duplicated.'
        assert db.strike_records.rows == {}
        assert not reads.active
    asyncio.run(run())


def test_route_accepts_projected_preview_and_duplicate_submit_uses_one_job(monkeypatch):
    from cwl_web import strikes

    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        entered = asyncio.Event()
        release = asyncio.Event()
        operations = []

        async def permit(*args, **kwargs):
            return None

        @asynccontextmanager
        async def mongo(_request):
            yield db

        async def service(*args):
            return ledger

        async def body(*args):
            return {'preview_id': preview, 'war_keys': [key], 'excluded_keys': []}

        async def apply(*args):
            operations.append(args)
            entered.set()
            await release.wait()
            return {'applied': 3}

        monkeypatch.setattr(strikes.shared, 'require_manage', permit)
        monkeypatch.setattr(strikes.shared, 'mongo', mongo)
        monkeypatch.setattr(strikes, 'service', service)
        monkeypatch.setattr(strikes, 'body', body)
        monkeypatch.setattr(strikes, '_apply_work', apply)
        monkeypatch.setattr(strikes, 'GUILD_ID', 123)
        monkeypatch.setattr('cwl_web.app._session', lambda _: {'user_id': '9'})
        app = {}
        request = SimpleNamespace(method='POST', app=app)
        first = await strikes.import_apply(request)
        assert first.status == 202
        await entered.wait()
        second = await strikes.import_apply(request)
        assert second.status == 202
        assert json.loads(first.text)['job_id'] == json.loads(second.text)['job_id']
        assert len(operations) == 1
        assert all(projection == PROJECTION for _query, projection, _active in reads.reads)
        assert db.strike_records.rows == {}
        release.set()
        await asyncio.gather(*strikes._jobs(app)['tasks'])
    asyncio.run(run())


@pytest.mark.parametrize('mutation,error', [
    ('actor', 'belongs to another staff member'),
    ('expired', 'expired'),
    ('war_keys', 'Select wars'),
    ('approved_row_wars', 'Create a new preview'),
])
def test_job_revalidates_preview_after_request_validation(monkeypatch, mutation, error):
    async def run():
        db, ledger, preview, key, reads = await fixture(monkeypatch)
        await ledger.validate_import_selection(123, preview, 9, [key])
        saved = reads.rows[preview]
        if mutation == 'actor':
            saved['actor_id'] = 10
        elif mutation == 'expired':
            saved['expires_at'] = datetime.now(timezone.utc) - timedelta(seconds=1)
        elif mutation == 'war_keys':
            saved['war_keys'] = []
        else:
            saved['approved_row_wars'] = [{}]
        with pytest.raises(ValueError, match=error):
            await ledger.apply_import(123, preview, 9, war_keys=[key])
        assert len(reads.reads) == 2
        assert reads.reads[-1][1:] == (None, [120])
        assert db.strike_records.rows == {}
    asyncio.run(run())
