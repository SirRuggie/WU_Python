import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from utils import lazy_cwl_reminder_store as module
from utils.war_reminder_store import occurrence_key as ordinary_key
from test_war_reminder_status_identity import ConditionalStatus


@pytest.fixture
def store(monkeypatch):
    rows = {}
    def collection(db, name='war_reminder_settings'):
        return rows.setdefault(name, NS(create_index=AsyncMock(), update_one=AsyncMock(),
                                         find_one=AsyncMock(), insert_one=AsyncMock()))
    monkeypatch.setattr(module, 'collection', collection)
    return module.LazyCwlReminderStore(NS()), rows


def test_collection_owner_indexes_and_defaults(store):
    value, rows = store
    asyncio.run(value.ensure_indexes())
    assert set(rows) == {'lazy_cwl_reminder_settings', 'lazy_cwl_reminder_status', 'lazy_cwl_reminder_deliveries'}
    assert value.deliveries.create_index.await_count == 2
    assert all('expireAfterSeconds' not in call.kwargs for call in value.deliveries.create_index.await_args_list)
    assert module.settings() == dict(enabled=False, channel_id='', minutes=[240, 60], war_started=False)
    asyncio.run(value.get_settings())
    value.settings.find_one.assert_awaited_once_with({'_id': 'lazy-cwl'})


@pytest.mark.parametrize('version', [0, 2])
def test_save_version_conflicts(store, version):
    value, _ = store
    value.settings.update_one.side_effect = DuplicateKeyError('raced')
    with pytest.raises(module.SettingsConflict):
        asyncio.run(value.save_settings(module.settings(), version, 'staff'))
    assert value.settings.update_one.await_args.args[0]['version'] == (2 if version else {'$exists': False})


def test_claims_permanent_and_unique_under_concurrency(store):
    value, _ = store
    claimed = set()
    async def insert(row):
        if row['_id'] in claimed:
            raise DuplicateKeyError('duplicate')
        claimed.add(row['_id'])
    value.deliveries.insert_one.side_effect = insert
    async def run():
        return await asyncio.gather(value.claim_delivery('one'), value.claim_delivery('one'))
    assert asyncio.run(run()) == [True, False]
    start = datetime.now(timezone.utc)
    assert module.occurrence_key('#P2Y', start, '60') != ordinary_key('#P2Y', start, '60')


def test_status_identity_and_liveness_are_preserved():
    value = module.LazyCwlReminderStore.__new__(module.LazyCwlReminderStore)
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    value.status = ConditionalStatus(None)
    async def run():
        assert await value.record_status('#P2Y', settings_updated_at=at, settings_version=2,
                                         checked_at=at, error=None)
        assert not await value.record_status('#P2Y', settings_updated_at=at, settings_version=1,
                                             checked_at=at+timedelta(seconds=180), error='old')
        assert not await value.record_status('#P2Y', settings_updated_at=at, settings_version=2,
                                             checked_at=at+timedelta(seconds=60), error=None)
        assert await value.record_status('#P2Y', settings_updated_at=at, settings_version=2,
                                         checked_at=at+timedelta(seconds=120), error=None)
    asyncio.run(run())


def test_all_children_follow_explicit_bot_config_database(monkeypatch):
    from pymongo import MongoClient
    from utils.mongo_routes import load_routes, RoutedCollections
    import json
    monkeypatch.setenv('MONGODB_ROUTES', json.dumps({
        'bot_config': {'database': 'isolated_config', 'collection': 'bot_config'},
    }))
    client = MongoClient('mongodb://127.0.0.1:1', connect=False)
    try:
        db = RoutedCollections(client)
        value = module.LazyCwlReminderStore(db)
        assert {value.settings.full_name, value.status.full_name, value.deliveries.full_name} == {
            'isolated_config.lazy_cwl_reminder_settings', 'isolated_config.lazy_cwl_reminder_status',
            'isolated_config.lazy_cwl_reminder_deliveries'}
        assert value.settings.write_concern.document == {'w':'majority'}
    finally:
        client.close()
