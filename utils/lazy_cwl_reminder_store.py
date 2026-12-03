"""Single storage owner for global Lazy CWL reminder settings and receipts."""
from datetime import datetime, timezone

import pymongo
from pymongo.errors import DuplicateKeyError

from utils import war_reminders as reminders
from utils.war_reminder_store import WarReminderStore, SettingsConflict, collection

DEFAULTS = dict(enabled=False, channel_id='', minutes=[240, 60], war_started=False)


def settings(row=None):
    values = {key: (row or {}).get(key, value) for key, value in DEFAULTS.items()}
    values['minutes'] = list(values['minutes'])
    return values


def validate(values):
    if not isinstance(values, dict) or set(values) != set(DEFAULTS):
        raise ValueError('Check the Lazy CWL reminder settings.')
    checked = reminders.validate({**values, 'audience': 'remaining'})
    return {key: checked[key] for key in DEFAULTS}


class LazyCwlReminderStore(WarReminderStore):
    """Reuse permanent claims and status CAS semantics with separate collections."""
    def __init__(self, db):
        self.db = db
        self.settings = collection(db, 'lazy_cwl_reminder_settings')
        self.status = collection(db, 'lazy_cwl_reminder_status')
        self.deliveries = collection(db, 'lazy_cwl_reminder_deliveries')

    async def ensure_indexes(self):
        with pymongo.timeout(30):
            await self.deliveries.create_index(
                [('clan_tag', 1), ('at', -1)], name='clan_delivery_history')
        with pymongo.timeout(30):
            await self.deliveries.create_index(
                [('test', 1), ('at', -1)], name='test_delivery_history')

    async def get_settings(self):
        return await self.settings.find_one({'_id': 'lazy-cwl'})

    async def save_settings(self, values, expected_version, actor):
        values = validate(values)
        if type(expected_version) is not int or expected_version < 0:
            raise SettingsConflict
        query = {'_id': 'lazy-cwl', 'version': expected_version if expected_version else {'$exists': False}}
        try:
            result = await self.settings.update_one(query, {
                '$set': {**values, 'updated_by': actor, 'updated_at': datetime.now(timezone.utc)},
                '$inc': {'version': 1},
            }, upsert=expected_version == 0)
        except DuplicateKeyError as exc:
            raise SettingsConflict from exc
        if not result.matched_count and result.upserted_id is None:
            raise SettingsConflict

    async def history(self, limit=20):
        return await self.deliveries.find({}, {'_id': 0}).sort('at', -1).limit(limit).to_list(length=limit)

    async def own_reminders_enabled(self, tags):
        if not tags:
            return set()
        rows = await collection(self.db).find(
            {'_id': {'$in': list(tags)}, 'enabled': True}, {'_id': 1, 'enabled': 1},
        ).to_list(length=None)
        return {row['_id'] for row in rows}


def occurrence_key(clan_tag, war_start, event):
    return f'lazy:{clan_tag}:{int(war_start.timestamp())}:{event}'
