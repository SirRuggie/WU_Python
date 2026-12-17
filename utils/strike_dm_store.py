"""Only storage owner for guild DM preferences and permanent event receipts.

The unique built-in _id is the claim guard. Receipts have no TTL: removing one
would allow a replay. No historical strike scan or automatic send retry exists.
"""
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils.ints import strict_int
from utils.mongo_routes import collection_from


class SettingsConflict(ValueError):
    """The caller's preference revision is obsolete."""


class StrikeDMStore:
    def __init__(self, db, *, settings_collection=None, deliveries_collection=None):
        self.db = db
        self.settings = settings_collection if settings_collection is not None else collection_from(
            db.bot_config, 'strike_dm_settings', write_concern=WriteConcern(w='majority'))
        self.deliveries = deliveries_collection if deliveries_collection is not None else collection_from(
            db.bot_config, 'strike_dm_deliveries', write_concern=WriteConcern(w='majority'))

    async def get_settings(self, guild_id):
        row = await self.settings.find_one({'_id': str(int(guild_id))}) or {}
        return {'enabled': row.get('enabled') is True, 'revision': row.get('revision', 0)}

    async def update_settings(self, guild_id, enabled, expected_revision, actor_id):
        if type(enabled) is not bool or not strict_int(expected_revision) or expected_revision < 0:
            raise ValueError('Check the Strike DMs settings.')
        key = str(int(guild_id))
        query = {'_id': key, 'revision': expected_revision if expected_revision else {'$exists': False}}
        try:
            result = await self.settings.update_one(query, {'$set': {
                'enabled': enabled, 'updated_by': int(actor_id), 'updated_at': datetime.now(timezone.utc)},
                '$inc': {'revision': 1}}, upsert=expected_revision == 0)
        except DuplicateKeyError:
            raise SettingsConflict('Strike DMs settings changed. Refresh and try again.') from None
        if not result.matched_count and getattr(result, 'upserted_id', None) is None:
            raise SettingsConflict('Strike DMs settings changed. Refresh and try again.')
        return await self.get_settings(guild_id)

    @staticmethod
    def key(guild_id, member_id, event):
        return f'{int(guild_id)}:{member_id}:{event}'

    async def finish(self, key, state, reason=None):
        if state not in ('sent', 'uncertain', 'not_delivered', 'skipped_unlinked'):
            raise ValueError('Invalid DM receipt state.')
        await self.deliveries.update_one({'_id': key, 'state': 'claimed'}, {'$set': {
            'state': state, 'reason': reason, 'finished_at': datetime.now(timezone.utc)}})
        return await self.deliveries.find_one({'_id': key})

    async def existing(self, key):
        row = await self.deliveries.find_one({'_id': key})
        # An abandoned claim may have reached Discord. Reading never resumes it.
        return {**row, 'state': 'uncertain'} if row and row['state'] == 'claimed' else row

    async def status_for_strikes(self, guild_id, rows):
        ids = [str(row['_id']) for row in rows]
        receipts = await self.deliveries.find({'guild_id': int(guild_id),
            'strike_ids': {'$in': ids}}).to_list(length=None)
        return {identity: {'state': 'not_delivered' if identity in receipt.get('omitted_strike_ids', []) else
                           'uncertain' if receipt['state'] == 'claimed' else receipt['state'],
                           'reason': 'strike_no_longer_active' if identity in receipt.get('omitted_strike_ids', []) else receipt.get('reason')}
                for receipt in receipts for identity in receipt['strike_ids'] if identity in ids}

    async def enqueue(self, guild_id, member_id, event, rows, envelope):
        """Persist post-commit intent; a queued item has never attempted Discord."""
        row = {'_id': self.key(guild_id, member_id, event), 'guild_id': int(guild_id),
               'member_id': member_id, 'event': str(event), 'strike_ids': [str(r['_id']) for r in rows],
               'state': 'queued', 'queued_at': datetime.now(timezone.utc),
               'rows': rows, 'envelope': envelope}
        try:
            await self.deliveries.insert_one(row)
        except DuplicateKeyError:
            return await self.deliveries.find_one({'_id': row['_id']})
        return row

    async def claim_queued(self, key, *, listed_strike_ids=None, omitted_strike_ids=None):
        values = {'state': 'claimed', 'attempt_at': datetime.now(timezone.utc)}
        if listed_strike_ids is not None:
            values['listed_strike_ids'] = list(listed_strike_ids)
            values['omitted_strike_ids'] = list(omitted_strike_ids or [])
        result = await self.deliveries.update_one({'_id': key, 'state': 'queued'}, {'$set': values, '$unset': {'rows': '', 'envelope': ''}})
        if not result.matched_count:
            return None
        return await self.deliveries.find_one({'_id': key})

    async def pending(self, guild_id, limit=100, *, after_key=None, event=None):
        query = {'guild_id': int(guild_id), 'state': 'queued'}
        if after_key:
            query['_id'] = {'$gt': after_key}
        if event is not None:
            query['event'] = event
        return await self.deliveries.find(query).sort('_id', 1).limit(limit).to_list(length=limit)

    async def discard_queued(self, key, reason='settings_changed', *, omitted_strike_ids=None):
        # A stale-settings observer must never overwrite a sender's active claim.
        values = {'state': 'not_delivered', 'reason': reason, 'finished_at': datetime.now(timezone.utc)}
        if omitted_strike_ids is not None:
            values['omitted_strike_ids'] = list(omitted_strike_ids)
            values['listed_strike_ids'] = []
        await self.deliveries.update_one({'_id': key, 'state': 'queued'},
            {'$set': values, '$unset': {'rows': '', 'envelope': ''}})
        return await self.existing(key)

    async def recovery_cursor(self, guild_id, lane):
        row = await self.settings.find_one({'_id': str(int(guild_id))}) or {}
        return row.get('recovery_' + lane)

    async def advance_recovery(self, guild_id, lane, key):
        # Existing opt-in settings only; recovery never creates a preference row.
        await self.settings.update_one({'_id': str(int(guild_id))},
            {'$set': {'recovery_' + lane: key}})
