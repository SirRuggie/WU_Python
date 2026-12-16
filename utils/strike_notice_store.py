"""Single owner for opt-in strike notices and permanent delivery claims.

No startup indexes or expiry: the built-in unique _id is the duplicate guard.
Status shares the settings document; scheduled/test receipts stay separate.
"""
from utils.clan_directory import clan_rows, active_clan_query
from datetime import datetime, timezone
import hashlib
import asyncio
import re
from uuid import UUID

from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils.mongo_routes import collection_from
from utils.strike_store import tag, utc, NOTICE_METADATA_TIMEOUT
from utils.ints import strict_int

DEFAULTS = {'enabled': False, 'channel_id': ''}


class SettingsConflict(Exception):
    """The caller edited an obsolete version."""


def settings(row=None):
    return {key: (row or {}).get(key, value) for key, value in DEFAULTS.items()}


def revision(row=None):
    value = (row or {}).get('version', 0)
    if not strict_int(value) or value < 0:
        raise ValueError('Strike notice revision is unavailable.')
    return str(int(value))


def validate(values):
    if not isinstance(values, dict) or set(values) != set(DEFAULTS):
        raise ValueError('Check the strike notice settings.')
    if type(values['enabled']) is not bool:
        raise ValueError('Select whether strike notices are on.')
    channel = values['channel_id']
    if not isinstance(channel, str) or (channel and not re.fullmatch(r'[0-9]{15,22}', channel)):
        raise ValueError('Select a Discord channel.')
    if values['enabled'] and not channel:
        raise ValueError('Select a channel before turning strike notices on.')
    return dict(values)


def health(config, status, delivery, now):
    if delivery and delivery.get('state') in ('claimed', 'uncertain'):
        return 'attention', 'Needs review', 'Delivery was not confirmed. Check the channel; it will not be sent again.'
    if delivery and delivery.get('review_required'):
        return 'attention', 'Needs review', delivery.get('detail') or 'Notice eligibility could not be established.'
    if delivery and delivery.get('state') == 'failed':
        return 'attention', 'Delivery failed', 'The notice could not be posted. Check the destination.'
    if (status or {}).get('delivery_problem'):
        return 'attention', 'Needs review', status['delivery_problem']
    if not (config or {}).get('channel_id'):
        return 'not_configured', 'Not set up', 'Select a strike notice channel.'
    if not config.get('enabled'):
        return 'off', 'Off', 'Strike notices are off.'
    if (status or {}).get('error'):
        return 'attention', 'Check failed', status['error']
    checked = (status or {}).get('checked_at')
    if not checked or not -60 <= (utc(now) - utc(checked)).total_seconds() <= 1500:
        return 'pending', 'Awaiting check', 'Waiting for the automatic strike monitor.'
    catching_up = (status or {}).get('catching_up')
    if type(catching_up) is int and catching_up > 0:
        return 'tracking', f'Catching up: {catching_up} older wars', 'Older captured wars are being finalized in order.'
    return 'tracking', 'Monitoring', (status or {}).get('detail') or 'No new strikes to post.'


class StrikeNoticeStore:
    def __init__(self, db, *, settings_collection=None, deliveries_collection=None):
        self.db = db
        self.settings = (settings_collection if settings_collection is not None else
            collection_from(db.bot_config, 'strike_notice_settings', write_concern=WriteConcern(w='majority')))
        self.deliveries = (deliveries_collection if deliveries_collection is not None else
            collection_from(db.bot_config, 'strike_notice_deliveries', write_concern=WriteConcern(w='majority')))

    async def clan_exists(self, clan_tag):
        return await self.db.clans.find_one({'tag': tag(clan_tag)}, {'_id': 1}) is not None

    async def clan(self, clan_tag):
        return await self.db.clans.find_one({'tag': tag(clan_tag)})

    async def get_settings(self, clan_tag):
        return await self.settings.find_one({'_id': tag(clan_tag)})

    async def save_settings(self, clan_tag, before, values, actor, **_history):
        values = validate(values)
        clan_tag = tag(clan_tag)
        now = datetime.now(timezone.utc)
        epoch = (before or {}).get('enabled_since')
        if values['enabled'] and not (before or {}).get('enabled'):
            epoch = now
        revision(before)
        query = {'_id': clan_tag, 'version': (before['version'] if before and 'version' in before
                                               else {'$exists': False})}
        try:
            result = await self.settings.update_one(query, {'$set': {
                **values, 'enabled_since': epoch, 'updated_by': int(actor), 'updated_at': now,
                'confirmed_at': None},
                '$inc': {'version': 1}}, upsert=before is None)
        except DuplicateKeyError:
            raise SettingsConflict from None
        if not result.matched_count and getattr(result, 'upserted_id', None) is None:
            raise SettingsConflict
        confirmed_at = datetime.now(timezone.utc)
        try:
            async with asyncio.timeout(NOTICE_METADATA_TIMEOUT):
                await self.settings.update_one({'_id': clan_tag, 'version': int(revision(before)) + 1,
                                               'confirmed_at': None}, {'$set': {'confirmed_at': confirmed_at}})
        except Exception:
            # The settings CAS succeeded. Its missing proof is a notice review,
            # not permission to retry the user's settings mutation.
            pass
        return await self.get_settings(clan_tag)

    async def record_check(self, clan_tag, *, detail='No new strikes to post.', error=None, now=None, catching_up=0):
        await self.settings.update_one({'_id': tag(clan_tag)}, {'$set': {
            'checked_at': now or datetime.now(timezone.utc), 'detail': detail, 'error': error,
            'catching_up': max(0, int(catching_up))}}, upsert=True)

    @staticmethod
    def problem_key(event_key):
        return hashlib.sha256(str(event_key or 'channel').encode()).hexdigest()[:24]

    async def record_delivery_problem(self, clan_tag, event_key=None, *, preparation=False, attempt_unknown=False):
        detail = ('Notice recovery was not confirmed. Check delivery history and the channel before any manual post.'
                  if attempt_unknown else 'Notice delivery preparation is unavailable. No message was attempted.'
                  if preparation else 'Notice channel check failed. No message was attempted.')
        await self.settings.update_one({'_id': tag(clan_tag)}, {'$set': {
            'delivery_problems.' + self.problem_key(event_key): detail,
            'delivery_problem_at': datetime.now(timezone.utc)}}, upsert=True)

    async def clear_delivery_problem(self, clan_tag, event_key=None):
        await self.settings.update_one({'_id': tag(clan_tag)}, {'$unset': {
            'delivery_problems.' + self.problem_key(event_key): ''}})

    async def get_status(self, clan_tag):
        row = await self.get_settings(clan_tag) or {}
        result = {key: row.get(key) for key in ('checked_at', 'detail', 'error', 'last_posted_at', 'catching_up')}
        problems = row.get('delivery_problems') or {}
        result['delivery_problem'] = next(iter(problems.values()), row.get('delivery_problem'))
        return result

    async def get_recovery_cursor(self, clan_tag):
        value = (await self.get_settings(clan_tag) or {}).get('recovery_cursor')
        return value if isinstance(value, str) and len(value) <= 400 else None

    async def set_recovery_cursor(self, clan_tag, value):
        await self.settings.update_one({'_id': tag(clan_tag)},
            {'$set': {'recovery_cursor': value}}, upsert=True)

    async def recent_deliveries(self, clan_tag, limit=15, *, test=False):
        return await self.deliveries.find({'clan_tag': tag(clan_tag), 'test': bool(test)}).sort(
            [('attempt_at', -1), ('_id', -1)]).limit(min(100, max(1, limit))).to_list(length=min(100, max(1, limit)))

    async def latest_delivery(self, clan_tag):
        base = {'clan_tag': tag(clan_tag), 'test': False}
        issues = await self.deliveries.find({**base, 'state': {'$in': ['claimed', 'uncertain', 'failed']}}).sort(
            [('attempt_at', -1), ('_id', -1)]).limit(1).to_list(length=1)
        if issues:
            return issues[0]
        rows = await self.recent_deliveries(clan_tag, 1)
        return rows[0] if rows else None

    async def copy_targets(self):
        clans = await clan_rows(self.db.clans)
        configs = {row['_id']: row for row in await self.settings.find({}).to_list(length=None)}
        return [(clan, configs.get(clan['tag'])) for clan in clans]

    async def family_overview(self, *, clan_tag=None):
        clans = await clan_rows(self.db.clans, exact_tag=clan_tag)
        configs = {row['_id']: row for row in await self.settings.find({}).to_list(length=None)}
        latest = {}
        tags = [clan['tag'] for clan in clans]
        for attention in (False, True):
            match = {'test': False, 'clan_tag': {'$in': tags}}
            if attention:
                match['state'] = {'$in': ['claimed', 'uncertain', 'failed']}
            cursor = await self.deliveries.aggregate([
                {'$match': match}, {'$sort': {'attempt_at': -1, '_id': -1}},
                {'$group': {'_id': '$clan_tag', 'latest': {'$first': '$$ROOT'}}},
            ], maxTimeMS=10000)
            for row in await cursor.to_list(length=None):
                latest[row['_id']] = row['latest']
        return [(clan, configs.get(clan['tag']), {**(configs.get(clan['tag']) or {}),
                 'delivery_problem': next(iter(((configs.get(clan['tag']) or {}).get('delivery_problems') or {}).values()),
                                          (configs.get(clan['tag']) or {}).get('delivery_problem'))},
                 latest.get(clan['tag'])) for clan in clans]

    @staticmethod
    def key(guild_id, war_key):
        return f'{int(guild_id)}:{war_key}'

    @staticmethod
    def nonce(key, part):
        return 's' + hashlib.sha256(f'{key}:{part}'.encode()).hexdigest()[:24]

    async def claim(self, event, rows, *, test=False, request_id=None, actor_id=None):
        key = ('test:' + str(UUID(str(request_id))) if test else self.key(event['guild_id'], event['war_key']))
        row = {'_id': key, 'clan_tag': tag(event['clan_tag']), 'guild_id': int(event['guild_id']),
               'war_key': event.get('war_key'), 'channel_id': str(event['channel_id']),
               'state': 'claimed', 'message_ids': [], 'listed_player_tags': [item['player_tag'] for item in rows],
               'rows': rows, 'event': event, 'test': bool(test), 'actor_id': actor_id,
               'attempt_at': datetime.now(timezone.utc)}
        try:
            await self.deliveries.insert_one(row)
        except DuplicateKeyError:
            return None
        return row

    async def skip(self, event, *, detail):
        """Record an unsent terminal outcome without replacing an existing claim."""
        now = datetime.now(timezone.utc)
        key = self.key(event['guild_id'], event['war_key'])
        row = {'_id': key, 'clan_tag': tag(event['clan_tag']), 'guild_id': int(event['guild_id']),
               'war_key': event['war_key'], 'channel_id': str(event.get('channel_id') or ''),
               'state': 'skipped', 'message_ids': [], 'listed_player_tags': [], 'rows': [],
               'event': event, 'test': False, 'actor_id': None, 'detail': detail, 'reason': detail,
               'attempt_at': now, 'finished_at': now}
        try:
            await self.deliveries.insert_one(row)
        except DuplicateKeyError:
            return await self.get_delivery(key)
        return row

    async def needs_review(self, event, rows, detail):
        receipt = await self.claim(event, rows)
        key = self.key(event['guild_id'], event['war_key'])
        if receipt is not None:
            await self.deliveries.update_one({'_id': key, 'state': 'claimed'}, {'$set': {
                'state': 'failed', 'review_required': True, 'detail': detail,
                'finished_at': datetime.now(timezone.utc)}})
        return await self.get_delivery(key)

    async def get_delivery(self, key):
        return await self.deliveries.find_one({'_id': key})

    async def progress(self, key, ids):
        result = await self.deliveries.update_one({'_id': key, 'state': 'claimed'}, {'$set': {'message_ids': list(ids)}})
        if not result.matched_count:
            raise RuntimeError('Strike notice receipt could not be recorded.')

    async def finish(self, key, state, ids, *, detail=None):
        if state not in ('sent', 'uncertain', 'failed'):
            raise ValueError('Invalid strike notice receipt state.')
        await self.deliveries.update_one({'_id': key, 'state': 'claimed'}, {'$set': {
            'state': state, 'message_ids': list(ids), 'detail': detail,
            'finished_at': datetime.now(timezone.utc)}})
        receipt = await self.get_delivery(key)
        if receipt and receipt.get('state') == 'sent' and not receipt.get('test'):
            await self.settings.update_one({'_id': receipt['clan_tag']}, {'$set': {
                'last_posted_at': receipt['finished_at']}})
        return receipt
