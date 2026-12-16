"""An ambiguous preview save is checked once without replaying the insert."""

import asyncio
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta

import pytest
from pymongo.errors import (
    AutoReconnect, DuplicateKeyError, ExecutionTimeout, NetworkTimeout, WTimeoutError,
)

from test_strike_import_war_filter import setup_import


RECOVERABLE_ERRORS = (NetworkTimeout, ExecutionTimeout, WTimeoutError, AutoReconnect)


def preview_fixture(monkeypatch, *, insert_error=None, stored=True, lookup_error=None):
    db, service, wars = setup_import()
    active = []
    entered = []
    inserts = []
    lookups = []
    protected = (db.strike_records, db.strike_profiles, db.strike_notice_deliveries)
    before = [deepcopy(collection.rows) for collection in protected]

    @contextmanager
    def timeout(seconds):
        entered.append(seconds)
        active.append(seconds)
        try:
            yield
        finally:
            active.pop()

    async def insert_one(document):
        assert active == [90]
        inserts.append(deepcopy(document))
        if stored:
            db.strike_imports.rows[document['_id']] = deepcopy(document)
        if insert_error is not None:
            raise insert_error

    async def find_one(query, projection):
        assert active == [30]
        lookups.append((query, projection))
        if lookup_error is not None:
            raise lookup_error
        return {'_id': query['_id']} if query['_id'] in db.strike_imports.rows else None

    monkeypatch.setattr('utils.strike_store.pymongo.timeout', timeout)
    monkeypatch.setattr(db.strike_imports, 'insert_one', insert_one)
    monkeypatch.setattr(db.strike_imports, 'find_one', find_one)

    async def run():
        try:
            return await service.preview_import(123, wars[:2], 9, cwl_wars=wars[2:])
        finally:
            assert [collection.rows for collection in protected] == before
            assert active == []

    return run, db, entered, inserts, lookups


@pytest.mark.parametrize('error_type', RECOVERABLE_ERRORS)
def test_saved_preview_opens_after_ambiguous_insert(monkeypatch, error_type):
    run, db, entered, inserts, lookups = preview_fixture(
        monkeypatch, insert_error=error_type('save response lost'),
    )
    report = asyncio.run(run())
    assert len(inserts) == 1
    saved = inserts[0]
    assert report['preview_id'] == saved['_id']
    assert db.strike_imports.rows == {saved['_id']: saved}
    assert lookups == [({'_id': saved['_id']}, {'_id': 1})]
    assert entered == [90, 30]
    assert saved['expires_at'] - saved['created_at'] == timedelta(hours=24)
    assert saved['guild_id'] == 123
    assert saved['actor_id'] == 9
    assert report['summary'] == {'strikes': 2, 'accounts': 2, 'history_only': 5}
    assert saved['war_keys'] == [row['war_key'] for row in report['war_list']]
    assert saved['approved_rows'] == {row['_id']: row['kind'] for row in report['items']}


@pytest.mark.parametrize('error_type', RECOVERABLE_ERRORS)
def test_missing_preview_preserves_original_insert_error(monkeypatch, error_type):
    original = error_type('save response lost')
    run, db, entered, inserts, lookups = preview_fixture(
        monkeypatch, insert_error=original, stored=False,
    )
    with pytest.raises(error_type) as caught:
        asyncio.run(run())
    assert caught.value is original
    assert len(inserts) == 1
    assert db.strike_imports.rows == {}
    assert lookups == [({'_id': inserts[0]['_id']}, {'_id': 1})]
    assert entered == [90, 30]


@pytest.mark.parametrize('lookup_error', [NetworkTimeout('lookup timed out'), RuntimeError('lookup failed')])
def test_failed_recovery_lookup_preserves_original_insert_error(monkeypatch, lookup_error):
    original = NetworkTimeout('save response lost')
    run, _, entered, inserts, lookups = preview_fixture(
        monkeypatch, insert_error=original, lookup_error=lookup_error,
    )
    with pytest.raises(NetworkTimeout) as caught:
        asyncio.run(run())
    assert caught.value is original
    assert len(inserts) == len(lookups) == 1
    assert entered == [90, 30]


def test_successful_insert_uses_90_seconds_and_needs_no_lookup(monkeypatch):
    run, _, entered, inserts, lookups = preview_fixture(monkeypatch)
    report = asyncio.run(run())
    assert report['preview_id'] == inserts[0]['_id']
    assert len(inserts) == 1
    assert lookups == []
    assert entered == [90]


def test_unrelated_insert_error_propagates_without_lookup(monkeypatch):
    original = DuplicateKeyError('duplicate preview id')
    run, _, entered, inserts, lookups = preview_fixture(monkeypatch, insert_error=original)
    with pytest.raises(DuplicateKeyError) as caught:
        asyncio.run(run())
    assert caught.value is original
    assert len(inserts) == 1
    assert lookups == []
    assert entered == [90]
