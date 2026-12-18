"""Durable, per-clan health for the automatic strike war monitor."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid
import asyncio
import logging

import pymongo
from pymongo.errors import DuplicateKeyError

from utils.strike_store import tag, utc, war_key, StrikeConflict, NOTICE_METADATA_TIMEOUT, notice_causal_fence
from utils.strike_retention import snapshot_purge_after
from utils.strike_retention_policy import SNAPSHOT_DAYS

RECENT = timedelta(minutes=25)
# Mirrors POLL_SECONDS in extensions/commands/strikes.py (utils/ cannot import it).
SCAN_INTERVAL = timedelta(minutes=10)
ERROR_LIMIT = 5
FINAL_GRACE = timedelta(seconds=60)

DEFERRED_LIMIT = 20
DEFERRED_REASONS = {
    'Discord roles unavailable': 'roles_unavailable',
    'Link conflict · several owners': 'multiple_provider_owners',
    'Earlier captured war pending': 'earlier_war',
    'Account link providers unavailable': 'links_unavailable',
    'Account links unavailable': 'links_unavailable',
}


def deferred_summary(accounts):
    """Persist bounded public facts and count only recognized reason categories."""
    details, counts = [], {}
    for account in accounts or ():
        if not isinstance(account, dict):
            continue
        raw_reason = account.get('reason')
        raw_reason = raw_reason if isinstance(raw_reason, str) else ''
        reason = (raw_reason if raw_reason in DEFERRED_REASONS.values() else
                  DEFERRED_REASONS.get(raw_reason, 'unresolved'))
        counts[reason] = counts.get(reason, 0) + 1
        if len(details) >= DEFERRED_LIMIT:
            continue
        try:
            player = tag(account.get('player_tag'))
            ended = account.get('war_end')
            ended = utc(ended) if isinstance(ended, datetime) else None
        except (TypeError, ValueError):
            continue
        name = account.get('player_name')
        name = ''.join(c for c in name if c.isprintable())[:120] if isinstance(name, str) else player
        details.append({'player_tag': player, 'player_name': name or player,
                        'reason': reason, 'war_end': ended})
    return details, counts


def deferred_log(accounts):
    """A monitor line contains safe aggregate reason codes, never player identities."""
    _, counts = deferred_summary(accounts)
    return ' '.join(f'{reason}={counts[reason]}' for reason in sorted(counts))


def resolved_summary(accounts):
    """Keep the most recent twenty chooser facts without provider or Discord IDs."""
    unique = {}
    for account in accounts or ():
        if not isinstance(account, dict) or account.get('link_reason') not in ('in_server', 'clashperk_preferred'):
            continue
        try:
            player = tag(account.get('player_tag'))
            ended = utc(account['war_end'])
        except (KeyError, TypeError, ValueError):
            continue
        name = account.get('player_name')
        name = ''.join(c for c in name if c.isprintable())[:120] if isinstance(name, str) else player
        owner = account.get('link_owner_name')
        owner = ''.join(c for c in owner if c.isprintable()).strip()[:120] if isinstance(owner, str) else ''
        if not owner or (owner.isascii() and owner.isdigit() and 15 <= len(owner) <= 22):
            owner = 'Owner unavailable'
        unique[player, ended] = {'player_tag': player, 'player_name': name or player,
                                 'war_end': ended, 'link_owner_name': owner,
                                 'link_reason': account['link_reason']}
    return sorted(unique.values(), key=lambda account: (account['war_end'], account['player_tag']),
                  reverse=True)[:DEFERRED_LIMIT]


def catching_up_count(row):
    """Only a progressing earlier-war hold has the catch-up label."""
    remaining = row.get('backlog_remaining', 0)
    reasons = row.get('deferred_reasons') or {}
    if (type(remaining) is int and remaining > 0
            and row.get('error') in (None, 'Unresolved accounts', 'Earlier captured war pending')
            and set(reasons) <= {'earlier_war'}
            and any(row.get('backlog_progress') or ())):
        return remaining
    return 0


def safe_error(error: Exception | str) -> str:
    """Do not persist upstream exception bodies, URLs, or credentials."""
    if isinstance(error, str):
        return error if error in {'War source unavailable', 'Clan roster unavailable',
                                  'Account links unavailable', 'War processing failed',
                                  'Incomplete war data', 'Unresolved accounts',
                                  'War log private', 'Clash API key/IP rejected'} else 'Tracking check failed'
    name = type(error).__name__
    if name in {'ClientError', 'ClientConnectorError', 'ClientResponseError', 'TimeoutError'}:
        return 'War source unavailable'
    if name in {'ProviderUnavailable'}:
        return 'Account links unavailable'
    return 'Tracking check failed'


async def regular_before_prep(collection, guild_id: int, clan_tag: str, before):
    """Select newest possible regular prep; unknown evidence blocks fallback.

    Explicit CWL and friendly observations are safe to skip. The caller
    validates regular classification and completeness after selection.
    """
    row = await collection.find_one(
        {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
         'war.type': {'$nin': ['cwl', 'friendly']}, 'war.preparation_start_time': {'$lt': utc(before)}},
        sort=[('war.preparation_start_time', -1), ('_id', -1)])
    if row is None:
        return None
    war = dict(row.get('war') or {})
    # BSON datetimes are UTC, and default PyMongo reads return them naive.
    for field in ('preparation_start_time', 'start_time', 'end_time'):
        if isinstance(war.get(field), datetime):
            war[field] = utc(war[field])
    return war


def preparation_identity(war):
    """Only a validated regular-war preparation can survive an end-time move."""
    if war.get('type') != 'regular':
        return None
    try:
        preparation = utc(war['preparation_start_time'])
        if preparation >= utc(war['end_time']):
            return None
        return tag(war['clan_tag']), tag(war['opponent_tag']), preparation
    except (KeyError, TypeError, ValueError):
        return None


class StrikeTracking:
    def __init__(self, mongo):
        self.mongo = mongo

    @staticmethod
    def key(guild_id: int, clan_tag: str) -> str:
        return f'{int(guild_id)}:{tag(clan_tag)}'

    @staticmethod
    def snapshot_key(guild_id: int, war: dict) -> str:
        identity = preparation_identity(war)
        if identity is not None:
            clan, opponent, preparation = identity
            return f'{int(guild_id)}:{clan}:{opponent}:prep:{preparation.isoformat()}'
        return f'{int(guild_id)}:{war_key(war)}'

    async def snapshot(self, guild_id: int, war: dict):
        collection = self.mongo.strike_war_snapshots
        # Existing exact end-time keys retain priority, including terminal rows.
        legacy = f'{int(guild_id)}:{war_key(war)}'
        row = await collection.find_one({'_id': legacy})
        identity = preparation_identity(war)
        if row is not None and (identity is None
                or preparation_identity(row.get('war') or {}) in (None, identity)):
            return row
        key = self.snapshot_key(guild_id, war)
        if key != legacy:
            row = await collection.find_one({'_id': key})
            if row is not None:
                return row
            identity = preparation_identity(war)
            with pymongo.timeout(30):
                candidates = await collection.find({
                    'guild_id': int(guild_id), 'clan_tag': identity[0],
                    'war.opponent_tag': identity[1],
                    'war.preparation_start_time': identity[2],
                }).to_list(length=None)
            matches = [item for item in candidates
                       if preparation_identity(item.get('war') or {}) == identity]
            if len(matches) > 1:
                raise StrikeConflict('Several snapshots have the same preparation.')
            return matches[0] if matches else None
        return None

    async def snapshot_guard(self, guild_id, war):
        """Resolve legacy storage identity while guarding the current payload."""
        row = await self.snapshot(guild_id, war)
        return {'_id': row['_id'] if row else self.snapshot_key(guild_id, war),
                'end_time': war['end_time']}

    async def activity_history(self, guild_id: int, clan_tag: str, *, since, before):
        """Read local observations including individual incomplete-war barriers."""
        return await self.mongo.strike_war_snapshots.find({
            'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
            'end_time': {'$gte': utc(since), '$lte': utc(before)},
            'war.type': {'$ne': 'cwl'},
        }).sort('end_time', -1).to_list(length=None)

    async def latest_ended_regular(self, guild_id: int, clan_tag: str, *, before=None):
        """Newest possible regular observation, including unusable evidence.

        Callers validate usability after selection. Filtering completeness here
        would silently substitute an older war when the latest final is missing.
        Only an explicitly classified CWL observation is safe to skip. Unknown
        or absent types must block an older regular observation.
        """
        cutoff = utc(before or datetime.now(timezone.utc))
        return await self.mongo.strike_war_snapshots.find_one(
            {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
             'war.type': {'$ne': 'cwl'}, 'end_time': {'$lte': cutoff}},
            sort=[('end_time', -1)])

    async def ensure_indexes(self):
        with pymongo.timeout(30):
            await self.mongo.strike_war_snapshots.create_index(
                [('guild_id', 1), ('clan_tag', 1), ('end_time', -1)],
                name='strike_official_clan_wars')
        with pymongo.timeout(30):
            await self.mongo.strike_war_snapshots.create_index(
                [('status', 1), ('next_check_at', 1)], name='strike_official_due')

    async def observe(self, guild_id: int, war: dict, *, now=None):
        """Persist an official observation before any strike processing."""
        now = utc(now or datetime.now(timezone.utc))
        key = self.snapshot_key(guild_id, war)
        existing = await self.snapshot(guild_id, war)
        if existing and existing.get('status') in ('finalized', 'incomplete', 'abandoned', 'resolved'):
            return existing
        if existing is not None:
            key = existing['_id']
            if (existing.get('strike_processing_end_time') is not None
                    or utc(existing.get('updated_at', now)) > now
                    or existing['war'].get('state') == 'warEnded' and war['state'] != 'warEnded'):
                return existing
        active = war['state'] in ('preparation', 'inWar')
        ended = utc(war['end_time'])
        attempts = (int(existing.get('final_check_attempts') or 0) + 1
                    if existing and now >= ended else 0)
        next_check = (ended + FINAL_GRACE if now < ended else
                      now + timedelta(seconds=min(900, 60 * 2 ** min(attempts, 4))))
        fields = {'guild_id': int(guild_id), 'clan_tag': war['clan_tag'],
                  'war_key': war_key(war), 'war': war, 'end_time': war['end_time'],
                  'updated_at': now, 'status': 'observing',
                  'next_check_at': next_check,
                  'final_check_attempts': attempts}
        if existing is None:
            try:
                await self.mongo.strike_war_snapshots.insert_one(
                    {'_id': key, 'first_seen_at': now, 'seen_active': active, **fields})
            except DuplicateKeyError:
                if active:
                    # A final can win the first insert while an already-read
                    # active capture is in flight. Preserve that capture proof
                    # without replacing the winning final payload.
                    await self.mongo.strike_war_snapshots.update_one(
                        {'_id': key, 'status': 'observing'},
                        {'$set': {'seen_active': True}})
        else:
            shifted = utc(existing['end_time']) != ended
            history = list(existing.get('end_time_history') or [])
            if shifted and utc(existing['end_time']) not in [utc(item) for item in history]:
                history.append(existing['end_time'])
            if shifted:
                fields['end_time_history'] = history
            guard = {'_id': key, 'status': 'observing', 'end_time': existing['end_time'],
                     'updated_at': existing.get('updated_at')}
            if shifted:
                # Once final ledger processing starts, its saved end owns the
                # event through restart. The retained complete final can resume.
                guard['strike_processing_end_time'] = {'$exists': False}
            unset = {'purge_after': ''}
            if shifted:
                unset['strike_rule_context'] = ''
            result = await self.mongo.strike_war_snapshots.update_one(
                guard,
                {'$set': {**fields, 'seen_active': bool(existing.get('seen_active')) or active},
                 '$unset': unset})
            if shifted and result.matched_count:
                old_rows = await self.mongo.strike_records.find({
                    'guild_id': int(guild_id), 'war_key': existing['war_key'],
                    'source': 'war',
                }, {'_id': 1}).to_list(length=None)
                logging.getLogger(__name__).info(
                    'War end moved; preserved old-key strike records count=%d', len(old_rows))
        return await self.mongo.strike_war_snapshots.find_one({'_id': key})

    async def finalized(self, guild_id: int, war: dict, *, now=None, notice_enrolled=False):
        if notice_enrolled:
            await notice_causal_fence()
        now = utc(now or datetime.now(timezone.utc))
        token = uuid.uuid4().hex
        enrollment = ({'strike_notice_enrolled': True, 'strike_notice_done': False,
                       'finalization_token': token, 'finalization_confirmed_at': None}
                      if notice_enrolled else {})
        purge = snapshot_purge_after({'end_time': war['end_time'], 'status': 'finalized'})
        if notice_enrolled:
            purge = max(purge, now + timedelta(days=SNAPSHOT_DAYS))
        result = await self.mongo.strike_war_snapshots.update_one(
            {**await self.snapshot_guard(guild_id, war), 'status': 'observing'},
            {'$set': {**enrollment, 'war': war, 'status': 'finalized', 'finalized_at': now,
                      'next_check_at': None, 'updated_at': now,
                      'purge_after': purge}})
        if notice_enrolled and result.matched_count:
            await notice_causal_fence()
            confirmed = datetime.now(timezone.utc)
            try:
                async with asyncio.timeout(NOTICE_METADATA_TIMEOUT):
                    await self.mongo.strike_war_snapshots.update_one({
                        **await self.snapshot_guard(guild_id, war), 'status': 'finalized',
                        'finalization_token': token, 'finalization_confirmed_at': None},
                        {'$set': {'finalization_confirmed_at': confirmed}})
            except Exception:
                # Finalization/enrollment already committed. Its uncertain time
                # bounds become a notice review, never a strike rollback.
                pass
            await notice_causal_fence()
        return bool(result.matched_count)

    async def prepare_notice(self, guild_id, war, notice, *, finalized=False, confirmed=False):
        """Freeze an envelope only on a fresh observation or an explicitly enrolled final."""
        guard = {'strike_notice_enrolled': True, 'strike_notice_done': False} if finalized else {'seen_active': True}
        await self.mongo.strike_war_snapshots.update_one({
            **await self.snapshot_guard(guild_id, war), 'status': 'finalized' if finalized else 'observing',
            **guard, 'strike_notice': {'$exists': False}},
            {'$set': {'strike_notice': notice, 'strike_notice_done': False,
                      'strike_notice_confirmed': bool(confirmed)}})

    async def confirm_notice(self, guild_id, war, notice):
        await self.mongo.strike_war_snapshots.update_one({
            **await self.snapshot_guard(guild_id, war), 'status': 'finalized',
            'strike_notice_enrolled': True, 'strike_notice_done': False,
            'strike_notice_confirmed': {'$ne': True}},
            {'$set': {'strike_notice': notice, 'strike_notice_confirmed': True}})

    async def pending_notices(self, guild_id, clan_tag, *, after_key=None, limit=100):
        query = {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag), 'status': 'finalized',
                 'strike_notice_done': False, 'strike_notice_enrolled': True}
        if after_key is not None:
            query['_id'] = {'$gt': after_key}
        # Stable pagination survives completed rows leaving the pending set and
        # does not depend on malformed or equal historical timestamps.
        limit = min(100, max(1, int(limit)))
        return await self.mongo.strike_war_snapshots.find(query).sort('_id', 1).limit(limit).to_list(length=limit)

    async def notice_done(self, key):
        await self.mongo.strike_war_snapshots.update_one({'_id': key, 'status': 'finalized'},
            {'$set': {'strike_notice_done': True}})

    async def prepare_dm(self, guild_id, war, envelope):
        """Enroll the full cohort before finalization without replacing an earlier enrollment."""
        result = await self.mongo.strike_war_snapshots.update_one(
            {**await self.snapshot_guard(guild_id, war), 'guild_id': int(guild_id),
             'status': 'observing', 'seen_active': True, 'strike_dm': {'$exists': False},
             'strike_dm_done': {'$exists': False}},
            {'$set': {'strike_dm': envelope}},
        )
        return bool(result.matched_count)

    async def pending_dms(self, guild_id, *, after_key=None, limit=20):
        """Page enrolled, finalized war envelopes without reopening historic wars."""
        query = {'guild_id': int(guild_id), 'status': 'finalized', 'strike_dm': {'$exists': True},
                 'strike_dm_done': {'$ne': True}}
        if after_key is not None:
            query['_id'] = {'$gt': after_key}
        limit = min(20, max(1, int(limit)))
        return await self.mongo.strike_war_snapshots.find(
            query, {'_id': 1, 'strike_dm': 1},
        ).sort('_id', 1).limit(limit).to_list(length=limit)

    async def dm_done(self, snapshot_id):
        """Remove the expansion payload once member claims are durable."""
        result = await self.mongo.strike_war_snapshots.update_one(
            {'_id': snapshot_id, 'status': 'finalized', 'strike_dm': {'$exists': True},
             'strike_dm_done': {'$ne': True}},
            {'$set': {'strike_dm_done': True}, '$unset': {'strike_dm': ''}},
        )
        return bool(result.matched_count)

    async def incomplete(self, guild_id: int, war: dict, reason: str, *, now=None):
        now = utc(now or datetime.now(timezone.utc))
        purge = snapshot_purge_after({'end_time': war['end_time'], 'status': 'incomplete'})
        if purge <= now:
            return await self.quarantine_old(guild_id, war, now=now, reason=reason)
        result = await self.mongo.strike_war_snapshots.update_one(
            {**await self.snapshot_guard(guild_id, war), 'status': 'observing'},
            {'$set': {'war': war, 'status': 'incomplete', 'incomplete_at': now,
                      'incomplete_reason': reason, 'next_check_at': None,
                      'purge_after': purge, 'updated_at': now}})
        return bool(result.matched_count)

    async def quarantine_old(self, guild_id, war, *, now=None, reason=None):
        """Keep unresolved evidence visible and held until an audited staff action."""
        now = utc(now or datetime.now(timezone.utc))
        result = await self.mongo.strike_war_snapshots.update_one(
            {**await self.snapshot_guard(guild_id, war), 'status': 'observing'},
            {'$set': {'status': 'incomplete', 'manual_review_required': True,
                      'incomplete_reason': reason or 'Outside retention window: staff review required',
                      'next_check_at': None, 'updated_at': now},
             '$unset': {'purge_after': ''}, '$inc': {'review_revision': 1}})
        return bool(result.matched_count)

    async def review(self, guild_id, key):
        if not isinstance(key, str) or not 1 <= len(key) <= 256:
            raise ValueError('Choose a quarantined war.')
        row = await self.mongo.strike_war_snapshots.find_one({'guild_id': int(guild_id), 'war_key': key})
        if row is None:
            return None
        return {field: row.get(field) for field in ('war_key', 'clan_tag', 'manual_review_required',
                'review_revision', 'incomplete_reason', 'review_resolution')}

    async def resolve_review(self, guild_id, key, revision, reason, actor_id, *, now=None):
        """Resolve the hold, not the missing strike; preserve a bounded audit receipt."""
        if (not isinstance(key, str) or not 1 <= len(key) <= 256
                or any(ord(char) < 32 for char in key)):
            raise ValueError('Choose a quarantined war.')
        if type(revision) is not int or revision < 0:
            raise ValueError('Refresh the review revision.')
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise ValueError('Enter a review reason (1–500 characters).')
        now = utc(now or datetime.now(timezone.utc))
        receipt = {'actor_id': int(actor_id), 'reason': reason.strip(), 'resolved_at': now,
                   'revision': revision+1}
        result = await self.mongo.strike_war_snapshots.update_one(
            {'guild_id': int(guild_id), 'war_key': key, 'manual_review_required': True,
             'review_revision': revision if revision else {'$in': [None, 0]}},
            {'$set': {'manual_review_required': False, 'status': 'resolved', 'resolved_at': now,
                      'review_resolution': receipt, 'next_check_at': None, 'updated_at': now,
                      'purge_after': snapshot_purge_after({'status': 'resolved', 'resolved_at': now})},
             '$inc': {'review_revision': 1}})
        if not result.matched_count:
            raise StrikeConflict('Review changed or was already resolved. Refresh it.')
        return receipt

    async def abandon_older(self, guild_id: int, clan_tag: str, current_keys=(), *, now=None, observed_wars=()):
        now = utc(now or datetime.now(timezone.utc))
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(
                {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
                 'status': 'observing'}).to_list(length=None)
        identities = {identity for war in observed_wars
                      if (identity := preparation_identity(war)) is not None}
        count = 0
        for row in rows:
            if (row['_id'] not in current_keys
                    and preparation_identity(row.get('war') or {}) not in identities
                    and utc(row['end_time']) <= now
                    and (row['war'].get('state') != 'warEnded'
                         or not row['war'].get('complete'))):
                changed = await self.incomplete(
                    guild_id, row['war'], 'War ended before final check: review in Find war', now=now)
                count += bool(changed)
        return count

    async def abandon_untracked(self, guild_id: int, tracked_tags: set[str], *, now=None):
        """Retire open snapshots for clans removed from the tracked roster."""
        now = utc(now or datetime.now(timezone.utc))
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(
                {'guild_id': int(guild_id), 'status': 'observing'},
                {'_id': 1, 'clan_tag': 1, 'manual_review_required': 1,
                 'status': 1, 'resolved_at': 1, 'end_time': 1}).to_list(length=None)
        removed = set()
        for row in rows:
            if row['clan_tag'] in tracked_tags:
                continue
            result = await self.mongo.strike_war_snapshots.update_one(
                {'_id': row['_id'], 'status': 'observing'},
                {'$set': {'status': 'abandoned', 'abandoned_at': now,
                          'next_check_at': None, 'updated_at': now,
                          'purge_after': snapshot_purge_after({**row, 'status': 'abandoned'})}})
            if result.matched_count:
                removed.add(row['clan_tag'])
        return removed

    async def defer_due(self, guild_id: int, clan_tag: str, *, now=None):
        """Back off source failures without losing the durable final deadline."""
        now = utc(now or datetime.now(timezone.utc))
        await self.mongo.strike_tracking.update_one(
            {'_id': self.key(guild_id, clan_tag)},
            {'$set': {'retry_not_before': now + timedelta(minutes=2)}})
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(
                {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
                 'status': 'observing'}).to_list(length=None)
        for row in rows:
            due = row.get('next_check_at')
            if due is None or utc(due) > now:
                continue
            attempts = int(row.get('final_check_attempts') or 0) + 1
            await self.mongo.strike_war_snapshots.update_one(
                {'_id': row['_id'], 'status': 'observing'},
                {'$set': {'next_check_at': now + timedelta(
                    seconds=min(900, 60 * 2 ** min(attempts, 4))),
                          'final_check_attempts': attempts}})

    async def pending_finals(self, guild_id: int, clan_tag: str):
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(
                {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
                 'status': 'observing'}).to_list(length=None)
        pending = [row for row in rows if row['war'].get('state') == 'warEnded'
                   and row['war'].get('complete') and row.get('seen_active')]
        return sorted(pending, key=lambda row: (utc(row['war']['end_time']), row['_id']))

    async def due_selection(self, guild_id: int, clan_tags: set[str] | None = None):
        """Read active deadlines and final payloads without loading retained history."""
        now = datetime.now(timezone.utc)
        query = {'guild_id': int(guild_id), 'status': 'observing',
                 'end_time': {'$lte': now}}
        if clan_tags is not None:
            query['clan_tag'] = {'$in': sorted(clan_tags)}
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(query, {
                '_id': 1, 'clan_tag': 1, 'end_time': 1, 'status': 1,
                'next_check_at': 1, 'seen_active': 1, 'war': 1,
            }).to_list(length=None)
        result = {clan_tag: {'due': False, 'pending': [], 'newest': None, 'blocked': False}
                  for clan_tag in clan_tags or ()}
        observed_clans = set()
        for row in rows:
            try:
                clan_tag, ended = tag(row['clan_tag']), utc(row['end_time'])
                item = result.setdefault(clan_tag, {
                    'due': False, 'pending': [], 'newest': None, 'blocked': False})
                observed_clans.add(clan_tag)
                newest = item['newest']
                if newest is None or ended > utc(newest['end_time']):
                    item['newest'] = row
                if row.get('status') != 'observing':
                    continue
                deadline = row.get('next_check_at')
                if deadline is not None and utc(deadline) <= now:
                    item['due'] = True
                war = row.get('war') or {}
                if (row.get('seen_active') and war.get('state') == 'warEnded' and war.get('complete')
                        and isinstance(row.get('_id'), str)):
                    utc(war['end_time'])
                    item['pending'].append(row)
            except (KeyError, TypeError, ValueError):
                continue
        async def newest_end(clan_tag):
            with pymongo.timeout(30):
                newest = await self.mongo.strike_war_snapshots.find(
                    {'guild_id': int(guild_id), 'clan_tag': clan_tag,
                     'end_time': {'$lte': now}},
                    {'_id': 0, 'end_time': 1},
                ).sort([('end_time', -1)]).limit(1).to_list(length=1)
            return newest[0] if newest else None

        # Observing and explicitly requested clans need a retained-history boundary.
        # Each query returns one timestamp through the existing clan/end index.
        observed_clans.update(clan_tags or ())
        async with asyncio.TaskGroup() as lookups:
            tasks = {clan: lookups.create_task(newest_end(clan))
                     for clan in sorted(observed_clans)}
        for clan, task in tasks.items():
            newest = task.result()
            if newest is not None and clan in result:
                result[clan]['newest'] = newest
        for item in result.values():
            item['pending'].sort(key=lambda row: (utc(row['war']['end_time']), row['_id']))
            newest = item['newest']
            item['blocked'] = newest is not None and any(
                utc(row['war']['end_time']) < utc(newest['end_time']) for row in item['pending'])
        return result

    async def newest_ended(self, guild_id: int, clan_tag: str):
        """Keep finalized newer wars in the backlog boundary."""
        return await self.mongo.strike_war_snapshots.find_one(
            {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
             'end_time': {'$lte': datetime.now(timezone.utc)}},
            sort=[('end_time', -1), ('_id', -1)])

    async def catching_up(self, guild_id: int, clan_tag: str):
        row = await self.mongo.strike_tracking.find_one(
            {'_id': self.key(guild_id, clan_tag)}) or {}
        return catching_up_count(row)

    async def due_clans(self, guild_id: int, *, now=None):
        now = utc(now or datetime.now(timezone.utc))
        with pymongo.timeout(30):
            rows = await self.mongo.strike_war_snapshots.find(
                {'guild_id': int(guild_id), 'status': 'observing',
                 'next_check_at': {'$lte': now}}, {'clan_tag': 1}).to_list(length=None)
        return {row['clan_tag'] for row in rows}

    async def incomplete_wars(self, guild_id: int, *, clan_tag=None):
        query = {'guild_id': int(guild_id), 'status': 'incomplete'}
        if clan_tag:
            query['clan_tag'] = tag(clan_tag)
        rows = await self.mongo.strike_war_snapshots.find(query).to_list(length=None)
        return [{'war_key': row['war_key'], 'clan_tag': row['clan_tag'],
                 'clan_name': row['war'].get('clan_name'),
                 'opponent_tag': row['war'].get('opponent_tag'),
                 'opponent_name': row['war'].get('opponent_name'),
                 'war_end': row['end_time'], 'war_type': row['war'].get('type'),
                 'missed_accounts': 0, 'strikes': 0, 'one_missed': 0,
                 'cwl_missed': 0, 'incomplete': True,
                 'manual_review_required': bool(row.get('manual_review_required')),
                 'review_revision': row.get('review_revision', 0),
                 'review_message': row.get('incomplete_reason') or
                    'War ended before final check: review in Find war',
                 'source_label': 'Clash API'} for row in rows]

    async def begin(self, guild_id: int, clan_tag: str, *, token=None):
        now = datetime.now(timezone.utc)
        token = token or uuid.uuid4().hex
        await self.mongo.strike_tracking.update_one(
            {'_id': self.key(guild_id, clan_tag)},
            {'$set': {'guild_id': guild_id, 'clan_tag': tag(clan_tag),
                      'last_started_at': now, 'scan_token': token},
             '$setOnInsert': {'error_history': []}}, upsert=True)
        return token

    async def failed_begin(self, guild_id: int, clan_tag: str, attempted_at, *, token=None):
        """Record startup failure without replacing a newer overlapping scan."""
        key = self.key(guild_id, clan_tag)
        previous = await self.mongo.strike_tracking.find_one({'_id': key})
        if (previous and previous.get('scan_token') != token
                and previous.get('last_started_at')
                and utc(previous['last_started_at']) > utc(attempted_at)):
            return
        changes = {'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
                   'last_checked_at': datetime.now(timezone.utc),
                   'last_scan_status': 'needs_review', 'error': 'War processing failed'}
        if previous is None:
            try:
                await self.mongo.strike_tracking.insert_one({'_id': key, **changes})
            except DuplicateKeyError:
                return
        else:
            await self.mongo.strike_tracking.update_one(
                {'_id': key, 'scan_token': previous.get('scan_token')}, {'$set': changes})

    async def finish(self, guild_id: int, clan_tag: str, *, started_at: str,
                     regular_wars=0, cwl_wars=0, deferred_accounts=0,
                     skipped_wars=0, error: str | None = None,
                     current_war_state='unknown', private=False, deferred_details=None, resolved_conflicts=None,
                     backlog_remaining=0, backlog_finalized=0, backlog_hold=False, count_pass=True,
                     catchup_budget_exhausted=False):
        now = datetime.now(timezone.utc)
        details, reasons = deferred_summary(deferred_details)
        partial = bool(error or deferred_accounts or skipped_wars or private or backlog_hold or backlog_remaining or
                       current_war_state == 'unknown')
        status = 'needs_review' if partial else 'healthy'
        update = {'last_checked_at': now, 'last_scan_status': status,
                  'completed_scan_token': started_at,
                  'regular_wars': regular_wars, 'cwl_wars': cwl_wars,
                  'deferred_accounts': deferred_accounts, 'skipped_wars': skipped_wars,
                  'deferred_details': details, 'deferred_reasons': reasons,
                  'current_war_state': 'private' if private else current_war_state,
                  'error': safe_error(error) if error else ('Unresolved accounts' if deferred_accounts else
                           'Incomplete war data' if skipped_wars else
                           'War log private' if private else
                           'Earlier captured war pending' if backlog_hold or backlog_remaining else None)}
        if not partial:
            update['last_success_at'] = now
        key = self.key(guild_id, clan_tag)
        # The token keeps an older overlapping attempt from replacing a newer check.
        previous = await self.mongo.strike_tracking.find_one(
            {'_id': key}, {'error_history': 1, 'resolved_conflicts': 1, 'backlog_progress': 1}) or {}
        progress = list(previous.get('backlog_progress') or [])[-2:]
        if count_pass:
            progress = (progress + [bool(backlog_finalized or catchup_budget_exhausted)])[-2:]
        update['backlog_remaining'] = max(0, int(backlog_remaining))
        update['backlog_hold'] = bool(backlog_hold)
        update['backlog_progress'] = progress
        update['resolved_conflicts'] = resolved_summary(
            list(previous.get('resolved_conflicts') or []) + list(resolved_conflicts or []))
        if partial and update['error']:
            history = list(previous.get('error_history') or [])[-(ERROR_LIMIT - 1):]
            history.append({'at': now, 'error': update['error']})
            update['error_history'] = history
        await self.mongo.strike_tracking.update_one({'_id': key, 'scan_token': started_at}, {'$set': update})

    async def queue_retry(self, guild_id: int, clan_tag: str, actor_id: int):
        key = self.key(guild_id, clan_tag)
        await self.mongo.strike_tracking.update_one(
            {'_id': key}, {'$setOnInsert': {'guild_id': guild_id,
            'clan_tag': tag(clan_tag), 'error_history': []}}, upsert=True)
        now = datetime.now(timezone.utc)
        await self.mongo.strike_tracking.update_one(
            {'_id': key, 'retry_requested_at': None},
            {'$set': {'retry_requested_at': now, 'retry_requested_by': actor_id}})
        return await self.mongo.strike_tracking.find_one({'_id': key})

    async def pending(self, guild_id: int):
        with pymongo.timeout(30):
            rows = await self.mongo.strike_tracking.find(
                {'guild_id': guild_id, 'retry_requested_at': {'$ne': None}},
                {'clan_tag': 1, 'retry_requested_at': 1, 'retry_not_before': 1}).to_list(length=None)
        now = datetime.now(timezone.utc)
        return [row for row in rows if not row.get('retry_not_before')
                or utc(row['retry_not_before']) <= now]

    async def consume_retry(self, guild_id: int, clan_tag: str, requested_at):
        await self.mongo.strike_tracking.update_one(
            {'_id': self.key(guild_id, clan_tag), 'retry_requested_at': requested_at},
            {'$set': {'retry_requested_at': None, 'retry_requested_by': None}})

    async def rows(self, guild_id: int, clans: list[dict]):
        now = datetime.now(timezone.utc)
        with pymongo.timeout(30):
            saved = await self.mongo.strike_tracking.find({'guild_id': guild_id}).to_list(length=None)
        indexed = {row.get('clan_tag'): row for row in saved}
        snapshots = getattr(self.mongo, 'strike_war_snapshots', None)
        with pymongo.timeout(30):
            ended = (await snapshots.find(
                {'guild_id': guild_id, 'status': {'$in': ['incomplete', 'finalized']}},
                {'clan_tag': 1, 'end_time': 1, 'status': 1}).to_list(length=None)) if snapshots is not None else []
        latest_ended = {}
        for row in ended:
            prior = latest_ended.get(row['clan_tag'])
            if prior is None or utc(row['end_time']) > utc(prior['end_time']):
                latest_ended[row['clan_tag']] = row
        with pymongo.timeout(30):
            review_rows = (await snapshots.find({'guild_id': guild_id, 'manual_review_required': True}, {'clan_tag': 1}).to_list(length=None)) if snapshots is not None else []
        review_clans = {row['clan_tag'] for row in review_rows}
        result = []
        for clan in clans:
            clan_tag = tag(clan['tag'])
            item = indexed.get(clan_tag, {})
            success = item.get('last_success_at')
            checked = item.get('last_checked_at')
            started = item.get('last_started_at')
            unfinished = bool(item.get('scan_token') and
                              item.get('scan_token') != item.get('completed_scan_token'))
            state = item.get('current_war_state') or 'unknown'
            latest = await self.mongo.strike_records.find_one(
                {'guild_id': guild_id, 'clan_tag': clan_tag,
                 'source': {'$in': ['war', 'cwl']}},
                {'occurred_at': 1}, sort=[('occurred_at', -1)])
            recorded = latest.get('occurred_at') if latest else None
            latest_snapshot = latest_ended.get(clan_tag)
            latest_incomplete = bool(latest_snapshot and latest_snapshot['status'] == 'incomplete'
                                     and (recorded is None or
                                          utc(latest_snapshot['end_time']) >= utc(recorded)))
            check_stale = not checked or now - utc(checked) > RECENT
            slow = not checked or now - utc(checked) > 2 * SCAN_INTERVAL
            failure = item.get('error')
            hard_error = failure and failure not in ('War log private', 'Incomplete war data',
                                                      'Unresolved accounts', 'Earlier captured war pending')
            # Only clans in or near a war can be behind; others are idle.
            active = (state in ('preparation', 'inWar', 'warEnded') or latest_incomplete
                      or item.get('backlog_remaining') or clan_tag in review_clans)
            status = ('error' if hard_error else
                      'private' if state == 'private' else
                      ('behind' if unfinished or check_stale or latest_incomplete or
                        item.get('backlog_remaining') or clan_tag in review_clans or item.get('skipped_wars') or
                        item.get('deferred_accounts') or item.get('backlog_hold') or
                        (state != 'notInWar' and not recorded) else 'healthy') if active else
                      'behind' if state == 'unknown' else 'idle')
            result.append({'clan_tag': clan_tag, 'clan_name': clan.get('name') or clan_tag,
                           'status': status, 'slow': slow, 'last_started_at': started,
                           'current_war_state': state,
                           'last_checked_at': checked,
                           'last_success_at': success,
                           'latest_recorded_war_at': recorded,
                           'regular_wars': item.get('regular_wars', 0),
                           'cwl_wars': item.get('cwl_wars', 0),
                           'deferred_accounts': item.get('deferred_accounts', 0),
                           'deferred_details': deferred_summary(
                               (item.get('deferred_details') or [])[:DEFERRED_LIMIT])[0],
                           'resolved_conflicts': resolved_summary(item.get('resolved_conflicts')),
                           'skipped_wars': item.get('skipped_wars', 0),
                           'error': (f'Catching up: {catching_up_count(item)} older wars'
                                     if catching_up_count(item) else item.get('error')),
                           'error_history': list(item.get('error_history') or [])[-ERROR_LIMIT:],
                           'retry_pending': bool(item.get('retry_requested_at')),
                           'retry_requested_at': item.get('retry_requested_at')})
        return result
