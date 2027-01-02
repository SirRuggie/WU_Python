"""Single storage owner for global Lazy CWL reminder settings and receipts."""
from datetime import datetime, timedelta, timezone
import re

import pymongo
from pymongo.errors import DuplicateKeyError

from utils import war_reminders as reminders
from utils.war_reminder_store import WarReminderStore, SettingsConflict, collection
from utils.war_reminder_health import timestamp

DEFAULTS = dict(enabled=False, channel_id='', minutes=[240, 60], war_started=False)
MISSED_REASONS = frozenset({'Maintenance', 'Account links', 'Channel', 'Clash', 'Dashboard data', 'Not running'})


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

    async def active_missed_delivery(self, tag, state, now):
        """Keep this war's miss visible until its next successful scheduled send."""
        state = state or {}
        start, end = timestamp(state.get('war_start')), timestamp(state.get('war_end'))
        if start is None or end is None:
            query = {
                'clan_tag': tag, 'test': False, 'status': 'missed',
                'war_start': {'$lte': now}, 'war_end': {'$gt': now},
            }
            if start is not None:
                query['war_start'] = start
            rows = await self.deliveries.find(query, {'_id': 0}).sort(
                'war_start', -1,
            ).limit(1).to_list(length=1)
            if not rows:
                return None
            start, end = timestamp(rows[0].get('war_start')), timestamp(rows[0].get('war_end'))
        if start is None or end is None or not start <= now < end:
            return None
        identity = {
            'clan_tag': tag, 'test': False,
            '_id': {'$regex': '^' + re.escape(occurrence_key(tag, start, ''))},
        }
        sent = await self.latest_scheduled_success(tag, start, key_function=occurrence_key)
        after = timestamp(sent.get('at')) if sent else None
        query = {**identity, 'status': 'missed'}
        if after is not None:
            # A delayed receipt for an earlier missed time cannot undo a send.
            query['$or'] = [
                {'scheduled_at': {'$gt': after}},
                {'scheduled_at': None, 'at': {'$gt': after}},
            ]
        rows = await self.deliveries.find(query, {'_id': 0}).sort('at', -1).limit(1).to_list(length=1)
        if not rows:
            return None
        own_sent = await WarReminderStore(self.db).latest_scheduled_success(tag, start)
        own_after = timestamp(own_sent.get('at')) if own_sent else None
        if own_after is None or after is not None and own_after <= after:
            return rows[0]
        query['$or'] = [
            {'scheduled_at': {'$gt': own_after}},
            {'scheduled_at': None, 'at': {'$gt': own_after}},
        ]
        rows = await self.deliveries.find(query, {'_id': 0}).sort('at', -1).limit(1).to_list(length=1)
        return rows[0] if rows else None

    async def initialize_miss_tracking(self, tag, at):
        """Set the first completed new-worker check once, including old rows."""
        try:
            await self.status.update_one(
                {'_id': tag, 'miss_tracking_since': {'$exists': False}},
                {'$set': {'miss_tracking_since': at}}, upsert=True,
            )
        except DuplicateKeyError:
            pass  # Another completed check already supplied the permanent date.
        return timestamp((await self.get_status(tag) or {}).get('miss_tracking_since'))

    async def claim_missed(self, tag, config, war, event, scheduled_at, reason, now, *, clan_name):
        """Reserve the same permanent occurrence ID as a scheduled send."""
        start, end = timestamp(war.get('start')), timestamp(war.get('end'))
        scheduled_at, now = timestamp(scheduled_at), timestamp(now)
        if (reason not in MISSED_REASONS or start is None or end is None
                or scheduled_at is None or now is None or not start <= scheduled_at < end):
            raise ValueError('Check the missed reminder identity and reason.')
        fresh = await self.get_settings()
        from utils.war_reminder_health import settings_identity
        updated = timestamp(config.get('updated_at'))
        if (not fresh or not fresh.get('enabled') or updated is None or updated > scheduled_at
                or settings_identity(fresh.get('updated_at'), fresh.get('version'))
                != settings_identity(config.get('updated_at'), config.get('version'))
                or now < scheduled_at + timedelta(minutes=5)
                or tag in await self.own_reminders_enabled([tag])):
            return False
        return await self.claim_delivery(
            occurrence_key(tag, war['start'], event), clan_tag=tag, clan_name=clan_name,
            at=now, scheduled_at=scheduled_at, war_start=start, war_end=end,
            event=event, channel_id=config['channel_id'], test=False, status='missed',
            reason=reason, detail=reason,
        )

    async def own_reminders_enabled(self, tags):
        if not tags:
            return set()
        rows = await collection(self.db).find(
            {'_id': {'$in': list(tags)}, 'enabled': True}, {'_id': 1, 'enabled': 1},
        ).to_list(length=None)
        return {row['_id'] for row in rows}


def occurrence_key(clan_tag, war_start, event):
    return f'lazy:{clan_tag}:{int(war_start.timestamp())}:{event}'
