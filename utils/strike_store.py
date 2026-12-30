"""Durable account strike ledger. War inputs are normalized by strike_wars.

Expiry affects active counts. Backup-gated retention removes history after90 days. Automatic
writes use a deterministic primary key, so concurrent scans cannot double count.
"""

from __future__ import annotations
from utils.clan_directory import active_clan_query

from utils.strike_dm_rules import REMOVE_ONE_WARS, REMOVE_ALL_WARS

import asyncio
from copy import deepcopy
from time import monotonic
import weakref

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import pymongo
from pymongo.errors import AutoReconnect, DuplicateKeyError, ExecutionTimeout, NetworkTimeout, WTimeoutError

from utils.strike_retention_policy import RECORD_DAYS
from utils.constants import FWA_REP_ROLE_ID
from utils import recruit_links
from utils.fwa_war_plan_store import WarPlanStore
from utils.clash_tags import normalize
from utils.ints import strict_int
from utils.strike_links import StrikeOwner, choose_owner
from utils.cwl_strike_rollout import cwl_strikes_enabled_for
from utils.cwl_dashboard_state import read_cwl_hosting_pools, DashboardDurabilityError

DEFAULT_EXEMPT_ROLES = (FWA_REP_ROLE_ID,)
NEUTRAL_KINDS = ('no_attack', 'mismatch', 'plan_neutral')
NOTICE_METADATA_TIMEOUT = 1.0
STRIKE_LIMIT = 4
REPLACEMENT_GRACE = timedelta(hours=48)
REPLACEMENT_PROFILE_FIELDS = {name: 1 for name in (
    'player_tag', 'player_name', 'guild_id', 'member_id', 'discord_name', 'town_hall',
    'weight', 'current_clan_tag', 'departed_clan_tag', 'departed_last_seen_at',
    'roster_seen_at', 'replacement_listed', 'replacement_clan_tag',
    'replacement_priority', 'replacement_note', 'filler', 'filler_clan_tag', 'revision')}
REPLACEMENT_PROFILE_FIELDS['_id'] = 0
STRIKE_DAYS = 60
IMPORT_DAYS = 60
ACTIVITY_CLAN_CACHE_SECONDS = 600
_ACTIVITY_CLAN_ROWS = weakref.WeakKeyDictionary()


def _activity_clan_rows(mongo, guild_id, *, rows=None):
    """Retain display metadata for this pool and guild on its owning event loop."""
    cache = _ACTIVITY_CLAN_ROWS.setdefault(asyncio.get_running_loop(), {})
    now = monotonic()
    for key, (owner, saved_at, _) in list(cache.items()):
        if owner() is None or now - saved_at > ACTIVITY_CLAN_CACHE_SECONDS:
            cache.pop(key)
    key = (id(mongo), int(guild_id))
    if rows is not None:
        try:
            owner = weakref.ref(mongo)
        except TypeError:
            # Small fixture adapters may not support weak references.
            owner = lambda: mongo
        cache[key] = (owner, now, deepcopy(rows))
    saved = cache.get(key)
    return deepcopy(saved[2]) if saved is not None and saved[0]() is mongo else None


class StrikeConflict(RuntimeError):
    """The edit was based on an older durable revision."""


def revision_match(revision: int) -> dict:
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError('Use a non-negative revision.')
    return ({'$or': [{'revision': 0}, {'revision': {'$exists': False}}]}
            if revision == 0 else {'revision': revision})


def utc(value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise ValueError('A valid war end time is required.')
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def tag(value: str) -> str:
    cleaned = normalize(value).lstrip('#')
    if not 3 <= len(cleaned) <= 15 or any(char not in '0289PYLQGRJCUV' for char in cleaned):
        raise ValueError('Enter a valid Clash player or clan tag.')
    return '#' + cleaned


def stamp(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return utc(value)


def status_of(row: dict, now: datetime | None = None) -> str:
    if row.get('revoked_at'):
        return 'removed'
    if row.get('kind') in NEUTRAL_KINDS:
        return row['kind']
    if row.get('kind') == 'cwl':
        return 'recorded'
    if row.get('kind') == 'missed':
        return 'missed'
    if row.get('kind') == 'exempt':
        return 'exempt'
    if row.get('kind') == 'completed':
        return 'completed'
    if utc(row['expires_at']) <= utc(now or datetime.now(timezone.utc)):
        return 'expired'
    return 'active'


def war_key(war: dict) -> str:
    # Normalizer requires both tags and an actual end time. No array index,
    # state, or API response ordering enters the identity.
    clan = tag(war['clan_tag'])
    opponent = tag(war['opponent_tag'])
    ended = stamp(war['end_time']).isoformat()
    return f'{clan}:{opponent}:{ended}'



def import_war_key(war: dict) -> str:
    return cwl_war_key(war) if war.get('type') == 'cwl' else war_key(war)


def import_entry_visible(row: dict) -> bool:
    return bool(row.get('missed_attacks') or row.get('kind') == 'cwl'
                or (row.get('kind') == 'completed' and row.get('link_status') == 'resolved_conflict'))


def validate_war(war: dict, *, now: datetime | None = None) -> None:
    if war.get('type') != 'regular' or war.get('state') != 'warEnded':
        raise ValueError('Only ended regular wars are eligible.')
    if war.get('attacks_per_member') != 2:
        raise ValueError('Only two-attack wars are eligible.')
    if war.get('complete') is not True:
        raise ValueError('War data is incomplete.')
    end = stamp(war['end_time'])
    if end > utc(now or datetime.now(timezone.utc)):
        raise ValueError('War has not ended.')
    war_key(war)
    members = war.get('members')
    if not isinstance(members, list) or not members:
        raise ValueError('War roster is incomplete.')
    tags = set()
    for member in members:
        player = tag(member['tag'])
        if player in tags:
            raise ValueError('War roster has duplicate accounts.')
        tags.add(player)
        attacks = member.get('attacks')
        if not isinstance(attacks, int) or not 0 <= attacks <= 2:
            raise ValueError('Attack count is incomplete.')


def validate_cwl_war(war: dict, *, now: datetime | None = None) -> None:
    """Require a complete, ended one-attack CWL roster."""
    if war.get('type') != 'cwl' or war.get('state') != 'warEnded':
        raise ValueError('Only ended CWL wars are eligible for CWL history.')
    if war.get('attacks_per_member') != 1 or war.get('complete') is not True:
        raise ValueError('Complete one-attack CWL data is required.')
    tag(war['clan_tag'])
    tag(war['opponent_tag'])
    tag(war['war_tag'])
    if stamp(war['end_time']) > utc(now or datetime.now(timezone.utc)):
        raise ValueError('CWL war has not ended.')
    members = war.get('members')
    if not isinstance(members, list) or not members:
        raise ValueError('CWL roster is incomplete.')
    seen = set()
    for member in members:
        player = tag(member['tag'])
        if player in seen:
            raise ValueError('CWL roster has duplicate accounts.')
        seen.add(player)
        attacks = member.get('attacks')
        if not isinstance(attacks, int) or isinstance(attacks, bool) or attacks not in (0, 1):
            raise ValueError('CWL attack count is incomplete.')


def cwl_war_key(war: dict) -> str:
    validate_cwl_war(war)
    return f"cwl:{tag(war['clan_tag'])}:{tag(war['war_tag'])}:{stamp(war['end_time']).isoformat()}"


def notice_instant(value):
    """Ordering proof uses BSON's actual millisecond precision, including fixtures."""
    value = utc(value)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


async def notice_causal_fence():
    """Bounded real scheduling gap; never fabricate a future timestamp or loop."""
    await asyncio.sleep(0.002)


class StrikeNoticeTotalsUnavailable(RuntimeError):
    """Retained intake history cannot establish an exact finalization-time total."""


IMPORT_CAPTURE_SOURCES = ('clashking_import', 'clashperk_import')


def import_source_label(row):
    if row.get('capture_source') == 'clashperk_import':
        return 'ClashPerk (import)'
    if row.get('capture_source') in IMPORT_CAPTURE_SOURCES or row.get('import_id'):
        return 'ClashKing (import)'
    return None


class StrikeService:
    def __init__(self, mongo, *, link_resolver=None, role_resolver=None, cwl_pool_resolver=None):
        self.mongo = mongo
        self.link_resolver = link_resolver or recruit_links.resolve_players
        self.cwl_pool_resolver = cwl_pool_resolver or read_cwl_hosting_pools
        self._cwl_pools = {}
        # role_resolver(guild_id, member_id) -> iterable of role IDs or None.
        # Unknown roles defer automatic strikes rather than bypass exclusions.
        self.role_resolver = role_resolver
        self._notice_timing_available = True

    async def imported_war_records(self, guild_id: int, clan_tag: str, war: dict) -> list:
        """Read one exact imported war using the existing guild/war-key index."""
        return await self.mongo.strike_records.find({
            'guild_id': int(guild_id), 'clan_tag': tag(clan_tag),
            'war_key': war_key(war), 'capture_source': {'$in': list(IMPORT_CAPTURE_SOURCES)},
        }).to_list(length=None)

    async def ensure_indexes(self):
        with pymongo.timeout(30):
            await self.mongo.strike_records.create_index([('guild_id', 1), ('player_tag', 1), ('occurred_at', -1)])
        with pymongo.timeout(30):
            await self.mongo.strike_records.create_index([('guild_id', 1), ('member_id', 1), ('occurred_at', -1)])
        with pymongo.timeout(30):
            await self.mongo.strike_records.create_index([('guild_id', 1), ('clan_tag', 1), ('occurred_at', -1)])
        # Stable history pages and exact-war dedup probes used by Find war.
        with pymongo.timeout(30):
            await self.mongo.strike_records.create_index([('guild_id', 1), ('kind', 1), ('occurred_at', -1), ('_id', 1)])
        with pymongo.timeout(30):
            await self.mongo.strike_records.create_index([('guild_id', 1), ('war_key', 1)])
        with pymongo.timeout(30):
            await self.mongo.strike_profiles.create_index([('guild_id', 1), ('player_tag', 1)])
        with pymongo.timeout(30):
            await self.mongo.strike_profiles.create_index([('guild_id', 1), ('current_clan_tag', 1)])
        with pymongo.timeout(30):
            await self.mongo.strike_profiles.create_index([('guild_id', 1), ('departed_last_seen_at', 1)])
        with pymongo.timeout(30):
            await self.mongo.strike_imports.create_index('expires_at', expireAfterSeconds=0)
        with pymongo.timeout(30):
            await self.mongo.strike_leave_history.create_index(
                [('guild_id', 1), ('member_id', 1), ('starts_at', -1)])

    async def settings(self, guild_id: int) -> dict:
        saved = await self.mongo.strike_settings.find_one({'_id': str(int(guild_id))})
        saved = {key: value for key, value in (saved or {}).items() if key != 'no_attack_opponents'}
        return {'guild_id': int(guild_id), 'exempt_role_ids': list(DEFAULT_EXEMPT_ROLES),
                'strike_limit': STRIKE_LIMIT, 'revision': 0,
                **(saved or {}), 'retention_days': STRIKE_DAYS}

    async def monitor_activation(self, guild_id: int) -> datetime:
        """Persist the live-monitor launch boundary before reading any wars."""
        key = str(int(guild_id))
        now = datetime.now(timezone.utc)
        await self.mongo.strike_settings.update_one({'_id': key},
            {'$setOnInsert': {'guild_id': int(guild_id),
                              'exempt_role_ids': list(DEFAULT_EXEMPT_ROLES)}}, upsert=True)
        await self.mongo.strike_settings.update_one(
            {'_id': key, 'monitoring_started_at': {'$exists': False}},
            {'$set': {'monitoring_started_at': now}})
        row = await self.mongo.strike_settings.find_one({'_id': key}, {'monitoring_started_at': 1})
        return utc(row['monitoring_started_at'])

    async def _compare_write(self, collection, key, previous, changes, revision):
        """No upsert on an existing row: a legacy revision-zero race cannot win."""
        expected = previous.get('revision', 0) if previous else 0
        if revision is not None and revision != expected:
            raise StrikeConflict('Changed by someone else · Reload')
        match = revision_match(expected)
        changes = {**changes, 'revision': expected + 1}
        if previous is None:
            try:
                await collection.insert_one({'_id': key, **changes})
            except DuplicateKeyError as exc:
                raise StrikeConflict('Changed by someone else · Reload') from exc
        else:
            result = await collection.update_one({'_id': key, **match}, {'$set': changes})
            if not result.matched_count:
                raise StrikeConflict('Changed by someone else · Reload')
        return changes

    async def set_exempt_roles(self, guild_id: int, role_ids, actor_id: int,
                               *, expected_revision=None, strike_limit=None) -> dict:
        if expected_revision is not None:
            revision_match(expected_revision)
        roles = sorted({int(role) for role in role_ids})
        if any(role <= 0 for role in roles):
            raise ValueError('Role IDs must be positive.')
        if strike_limit is not None and (type(strike_limit) is not int or not 1 <= strike_limit <= 20):
            raise ValueError('Strike limit must be from 1 to 20.')
        key = str(int(guild_id))
        previous = await self.mongo.strike_settings.find_one({'_id': key})
        changes = {'guild_id': int(guild_id), 'exempt_role_ids': roles,
                   'updated_at': datetime.now(timezone.utc), 'updated_by': int(actor_id)}
        if strike_limit is not None:
            changes['strike_limit'] = strike_limit
        # Retire legacy settings on any settings write; release clears old rows too.
        changes['no_attack_opponents'] = []
        saved = await self._compare_write(self.mongo.strike_settings, key, previous,
                                          changes, expected_revision)
        # Return this successful write's receipt, not a later editor's revision.
        # Otherwise the caller could pair its old draft with that newer revision.
        return {'_id': key, 'guild_id': int(guild_id), 'exempt_role_ids': list(DEFAULT_EXEMPT_ROLES),
                'strike_limit': STRIKE_LIMIT,
                **(previous or {}), **saved,
                'retention_days': STRIKE_DAYS}

    async def _finish_leave_history(self, key, row):
        """Finish the atomic leave transition's durable archive receipt, idempotently.

        Readers finish this before testing exemptions. A failed archive remains
        on the owner document, so a crash cannot silently erase an old interval.
        """
        pending = (row or {}).get('pending_history')
        if pending:
            await self.mongo.strike_leave_history.update_one(
                {'_id': pending['_id']}, {'$setOnInsert': pending}, upsert=True)
            await self.mongo.strike_leaves.update_one(
                {'_id': key, 'revision': row['revision']}, {'$unset': {'pending_history': ''}})
        return row

    async def _write_leave(self, guild_id, member_id, changes, expected_revision):
        if expected_revision is not None:
            revision_match(expected_revision)
        key = f'{int(guild_id)}:{int(member_id)}'
        previous = await self.mongo.strike_leaves.find_one({'_id': key})
        # Check the user's revision before doing even idempotent archive recovery.
        if expected_revision is not None and expected_revision != (previous or {}).get('revision', 0):
            raise StrikeConflict('Changed by someone else · Reload')
        await self._finish_leave_history(key, previous)
        now = changes['updated_at']
        if previous and not previous.get('cleared'):
            history = {field: value for field, value in previous.items()
                       if field not in ('_id', 'pending_history')}
            history['until'] = min(utc(previous['until']), now)
            history['starts_at'] = previous.get('starts_at', previous['updated_at'])
            history['_id'] = f'{key}:{utc(history["starts_at"]).isoformat()}'
            changes['pending_history'] = history
        saved = await self._compare_write(self.mongo.strike_leaves, key, previous,
                                           changes, expected_revision)
        await self._finish_leave_history(key, saved)
        return {key: value for key, value in saved.items() if key != 'pending_history'}

    async def set_leave(self, guild_id: int, member_id: int, until_date: date | str,
                        actor_id: int, *, account_tags=None, expected_revision=None) -> dict:
        # Resume at 00:00 UTC on the chosen date. None selects all linked accounts.
        if isinstance(until_date, str):
            until_date = date.fromisoformat(until_date)
        if not isinstance(until_date, date):
            raise ValueError('Use YYYY-MM-DD for the return date.')
        until = datetime.combine(until_date, time.min, timezone.utc)
        now = datetime.now(timezone.utc)
        if until <= now:
            raise ValueError('Return date must be in the future.')
        selected = None if account_tags is None else sorted({tag(item) for item in account_tags})
        row = {'guild_id': int(guild_id), 'member_id': int(member_id),
               'starts_at': now, 'until': until, 'cleared': False,
               'account_tags': selected, 'updated_by': int(actor_id), 'updated_at': now}
        return await self._write_leave(guild_id, member_id, row, expected_revision)

    async def clear_leave(self, guild_id: int, member_id: int, *, expected_revision=None):
        # Keep an empty interval and revision tombstone to prevent delete/recreate ABA.
        now = datetime.now(timezone.utc)
        row = {'guild_id': int(guild_id), 'member_id': int(member_id), 'starts_at': now,
               'until': now, 'updated_at': now, 'account_tags': [], 'cleared': True}
        return await self._write_leave(guild_id, member_id, row, expected_revision)

    async def set_filler(self, guild_id: int, player_tag: str, preferred: bool,
                         actor_id: int, *, clan_tag=None, weight=None) -> dict:
        player = tag(player_tag)
        changes = {'guild_id': int(guild_id), 'player_tag': player,
                   'filler': bool(preferred), 'updated_by': int(actor_id),
                   'updated_at': datetime.now(timezone.utc)}
        if preferred and clan_tag is None:
            current = await self.mongo.strike_profiles.find_one({'_id': f'{int(guild_id)}:{player}'})
            clan_tag = (current or {}).get('current_clan_tag')
            if not clan_tag:
                raise ValueError('Current clan is unknown; select a clan for this filler.')
        if clan_tag is not None:
            changes['filler_clan_tag'] = tag(clan_tag)
        if weight is not None:
            if not isinstance(weight, int) or weight <= 0:
                raise ValueError('Weight must be a positive whole number.')
            changes['weight'] = weight
        await self.mongo.strike_profiles.update_one(
            {'_id': f'{int(guild_id)}:{player}'}, {'$set': changes}, upsert=True)
        return changes

    async def expire_departed_replacements(self, guild_id: int, *, now=None):
        """Clear old clan marks only after confirmed absence and a 48h grace.

        CAS the roster evidence and preference revision so a rejoin or staff edit
        racing this pass wins. The audit reason remains on the profile forever.
        """
        now = utc(now or datetime.now(timezone.utc))
        with pymongo.timeout(30):
            profiles = await self.mongo.strike_profiles.find(
                {'guild_id': int(guild_id), 'departed_last_seen_at': {'$lt': now - REPLACEMENT_GRACE}}
            ).to_list(length=None)
        for profile in profiles:
            clan = profile.get('departed_clan_tag')
            if not clan or profile.get('current_clan_tag') == clan:
                continue
            if not (profile.get('replacement_clan_tag') == clan or profile.get('filler_clan_tag') == clan):
                continue
            await self.mongo.strike_profiles.update_one(
                {'_id': profile['_id'], 'current_clan_tag': profile.get('current_clan_tag'),
                 'departed_clan_tag': clan, 'departed_last_seen_at': profile['departed_last_seen_at'],
                 'replacement_updated_at': profile.get('replacement_updated_at'),
                 'updated_at': profile.get('updated_at')},
                {'$unset': {'replacement_listed': '', 'replacement_priority': '',
                            'replacement_note': '', 'replacement_clan_tag': '', 'filler_clan_tag': ''},
                 '$set': {'filler': False, 'replacement_updated_by': 'system',
                          'replacement_updated_at': now, 'replacement_clear_reason': 'Left clan (48h)'},
             '$inc': {'revision': 1}})

    async def sync_roster(self, guild_id: int, clan_tag: str, members: list[dict], *, observed_at=None):
        clan = tag(clan_tag)
        now = utc(observed_at or datetime.now(timezone.utc))
        current_tags = [tag(member['tag']) for member in members]
        with pymongo.timeout(30):
            missing = await self.mongo.strike_profiles.find(
                {'guild_id': int(guild_id), 'current_clan_tag': clan,
                 'player_tag': {'$nin': current_tags}}).to_list(length=None)
        for profile in missing:
            if utc(profile.get('roster_observed_at') or profile.get('roster_seen_at') or now) > now:
                continue
            departed = profile.get('departed_clan_tag')
            preserve_departure = departed and departed in (
                profile.get('replacement_clan_tag'), profile.get('filler_clan_tag'))
            await self.mongo.strike_profiles.update_one(
                {'_id': profile['_id'], 'current_clan_tag': clan,
                 'roster_seen_at': profile.get('roster_seen_at'),
                 'roster_observed_at': profile.get('roster_observed_at')},
                {'$unset': {'current_clan_tag': ''},
                 '$set': {'departed_clan_tag': departed if preserve_departure else clan,
                          'roster_observed_at': now,
                          'departed_last_seen_at': (profile.get('departed_last_seen_at')
                              if preserve_departure else profile.get('roster_seen_at')) or now}})
        # Includes profiles that are returning now, before refreshing their clock.
        await self.expire_departed_replacements(guild_id, now=now)
        for member in members:
            player = tag(member['tag'])
            identity = f'{int(guild_id)}:{player}'
            prior = await self.mongo.strike_profiles.find_one({'_id': identity}) or {}
            if utc(prior.get('roster_observed_at') or prior.get('roster_seen_at') or now) > now:
                continue
            changes = {'guild_id': int(guild_id), 'player_tag': player,
                       'current_clan_tag': clan, 'player_name': member.get('name') or player,
                       'roster_seen_at': now, 'roster_observed_at': now}
            update = {'$set': changes}
            if prior.get('departed_clan_tag') == clan:
                update['$unset'] = {'departed_clan_tag': '', 'departed_last_seen_at': ''}
            elif (prior.get('current_clan_tag') and prior['current_clan_tag'] != clan
                  and (not prior.get('departed_clan_tag') or prior.get('departed_clan_tag') not in (
                      prior.get('replacement_clan_tag'), prior.get('filler_clan_tag')))):
                changes.update({'departed_clan_tag': prior['current_clan_tag'],
                                'departed_last_seen_at': prior.get('roster_seen_at') or now})
            if isinstance(member.get('weight'), int) and not isinstance(member['weight'], bool) and member['weight'] > 0:
                changes['weight'] = member['weight']
            th = member.get('town_hall', member.get('townHallLevel'))
            if isinstance(th, int) and not isinstance(th, bool) and 0 < th < 100:
                changes['town_hall'] = th
            if member.get('member_id'):
                changes['member_id'] = int(member['member_id'])
            try:
                await self.mongo.strike_profiles.update_one(
                    {'_id': identity, 'roster_observed_at': prior.get('roster_observed_at')},
                    update, upsert=True)
            except DuplicateKeyError:
                # A newer roster observation won while this response was in flight.
                continue
        await self.expire_departed_replacements(guild_id, now=now)

    async def _notice_metadata_update(self, query, values):
        if not self._notice_timing_available:
            return False
        try:
            async with asyncio.timeout(NOTICE_METADATA_TIMEOUT):
                result = await self.mongo.strike_records.update_one(query, values)
            return bool(result.matched_count)
        except Exception:
            # At most one failed optional timing wait per service instance/scan.
            self._notice_timing_available = False
            return False

    async def _insert_record(self, row):
        """New-row intake bounds; never stamp a pre-existing duplicate or legacy row."""
        if row.get('kind') != 'strike':
            await self.mongo.strike_records.insert_one(row)
            return
        row.update(recorded_version=1, recording_started_at=datetime.now(timezone.utc), recorded_at=None)
        await self.mongo.strike_records.insert_one(row)
        recorded_at = datetime.now(timezone.utc)
        stamped = await self._notice_metadata_update({
            '_id': row['_id'], 'recorded_version': 1, 'recorded_at': None},
            {'$set': {'recorded_at': recorded_at}})
        if stamped:
            row['recorded_at'] = recorded_at

    async def add_manual(self, guild_id: int, player_tag: str, reason: str, actor_id: int,
                         *, member_id=None, clan_tag=None, player_name=None, request_id=None) -> dict:
        reason = str(reason or '').strip()
        if not 1 <= len(reason) <= 500:
            raise ValueError('Enter a reason of 500 characters or fewer.')
        player = tag(player_tag)
        now = datetime.now(timezone.utc)
        from uuid import uuid4
        import re
        if request_id is not None and not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', str(request_id)):
            raise ValueError('Invalid request ID.')
        identity = str(request_id) if request_id else uuid4().hex
        row = {'_id': f'manual:{int(guild_id)}:{int(actor_id)}:{identity}', 'guild_id': int(guild_id),
               'player_tag': player, 'member_id': int(member_id) if member_id else None,
               'player_name': player_name or player, 'clan_tag': tag(clan_tag) if clan_tag else None,
               'kind': 'strike', 'source': 'manual', 'reason': reason,
               'missed_attacks': None, 'occurred_at': now,
               'purge_after': now + timedelta(days=RECORD_DAYS),
               'expires_at': now + timedelta(days=STRIKE_DAYS), 'created_by': int(actor_id)}
        try:
            await self._insert_record(row)
        except DuplicateKeyError:
            previous = await self.mongo.strike_records.find_one({'_id': row['_id']})
            if (previous is None or previous['player_tag'] != player
                    or previous['reason'] != reason or previous.get('member_id') != row['member_id']):
                raise ValueError('This request ID was already used for a different strike.')
            return {**previous, 'status': status_of(previous), 'existing': True}
        return {**row, 'status': 'active'}

    @staticmethod
    def _cwl_flag_id(guild_id, cycle, player_tag, flag):
        import re
        if not isinstance(cycle, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', cycle):
            raise ValueError('Use a valid CWL month.')
        if flag not in ('missed_sync', 'lingering'):
            raise ValueError('Use a valid CWL infraction flag.')
        return f'cwl_flag:{int(guild_id)}:{cycle}:{tag(player_tag)}:{flag}'

    async def cwl_flag_saved(self, guild_id, cycle, player_tag, flag, enabled, *, occurred_at):
        """Check whether the reviewed flag requires an explicit ledger retry."""
        row_id = self._cwl_flag_id(guild_id, cycle, player_tag, flag)
        if utc(occurred_at) + timedelta(days=RECORD_DAYS) <= datetime.now(timezone.utc):
            return True
        saved = await self.mongo.strike_records.find_one({'_id': row_id}, {'revoked_at': 1})
        # An existing staff removal stands even while the eligibility box is set.
        # A missing clear needs a tombstone until an uncertain set ages out.
        return saved is not None and (enabled or bool(saved.get('revoked_at')))

    async def cwl_final_round_after_activation(self, guild_id, cycle, clan_tag, final_round_war_tags):
        """Check the existing official snapshot for one validated final-round war."""
        clan = tag(clan_tag)
        war_tags = sorted({tag(value) for value in final_round_war_tags})
        if not 1 <= len(war_tags) <= 8:
            return False
        matches = await self.mongo.strike_war_snapshots.find({
            'guild_id': int(guild_id), 'clan_tag': clan,
            'war.type': 'cwl', 'war.cwl_cycle': cycle,
            'war.war_tag': {'$in': war_tags},
        }, {'war': 1, 'end_time': 1}).limit(2).to_list(length=2)
        if len(matches) != 1:
            return False
        snapshot, = matches
        try:
            war = snapshot['war']
            validate_cwl_war(war)
            ended = stamp(war['end_time'])
            return (war['clan_tag'] == clan and war['war_tag'] in war_tags
                    and war.get('cwl_cycle') == cycle and stamp(snapshot['end_time']) == ended
                    and cwl_strikes_enabled_for(ended))
        except (KeyError, TypeError, ValueError):
            return False

    async def set_cwl_flag(self, guild_id: int, cycle: str, player_tag: str, flag: str,
                           enabled: bool, actor_id: int, *, occurred_at: datetime,
                           player_name=None, clan_tag=None, known_set_intent=False):
        """Reconcile one authoritative Lazy flag without reviving a removed strike.

        A clear with proven post-release set intent may reserve the removed ID,
        preventing an uncertain earlier insert from becoming an active strike.
        """
        if not isinstance(enabled, bool):
            raise ValueError('Use a valid CWL infraction flag.')
        labels = {'missed_sync': 'Missed sync', 'lingering': 'Lingering'}
        player = tag(player_tag)
        row_id = self._cwl_flag_id(guild_id, cycle, player, flag)

        async def clear_saved():
            try:
                return await self.revoke(guild_id, row_id, actor_id, 'Infraction cleared')
            except ValueError:
                saved = await self.mongo.strike_records.find_one({'_id': row_id})
                if saved and saved.get('revoked_at'):
                    return saved
                raise

        previous = await self.mongo.strike_records.find_one({'_id': row_id})
        if previous is not None:
            if enabled or previous.get('revoked_at'):
                return previous
            return await clear_saved()
        if not enabled and not known_set_intent:
            return None
        occurred = utc(occurred_at)
        if (not cwl_strikes_enabled_for(occurred)
                or occurred + timedelta(days=RECORD_DAYS) <= datetime.now(timezone.utc)):
            return None
        month = datetime.strptime(cycle, '%Y-%m').strftime('%b %Y')
        row = {'_id': row_id, 'guild_id': int(guild_id), 'player_tag': player,
               'player_name': player_name or player,
               'clan_tag': tag(clan_tag) if clan_tag else None,
               'member_id': None, 'kind': 'strike', 'source': 'cwl_flag',
               'reason': f'CWL · {labels[flag]} · {month}', 'cycle': cycle,
               'flag': flag, 'created_by': int(actor_id), 'missed_attacks': None,
               'occurred_at': occurred, 'expires_at': occurred + timedelta(days=STRIKE_DAYS),
               'purge_after': occurred + timedelta(days=RECORD_DAYS)}
        if not enabled:
            row.update(revoked_at=datetime.now(timezone.utc), revoked_by=int(actor_id),
                       revoke_reason='Infraction cleared')
        try:
            await self._insert_record(row)
        except DuplicateKeyError:
            saved = await self.mongo.strike_records.find_one({'_id': row_id})
            if not enabled and saved and not saved.get('revoked_at'):
                return await clear_saved()
            return saved
        return row

    async def no_attack_correction(self, guild_id: int, *, reviewed_fingerprint=None):
        """Dry-run by default; apply only the exact reviewed, streak-neutral plan.

        The release runner stops the scanner before applying and compares all
        unrelated row hashes. A partial application is safe to review and resume.
        """
        from utils.strike_no_attack import correction_plan, WAR_KEYS, CORRECTION, REASON, ACTOR
        rows = await self.mongo.strike_records.find({'guild_id': int(guild_id)}).to_list(length=None)
        profiles = await self.mongo.strike_profiles.find({'guild_id': int(guild_id)}).to_list(length=None)
        plan = correction_plan(rows, profiles)
        if reviewed_fingerprint is None:
            return plan
        if plan['fingerprint'] != reviewed_fingerprint:
            raise StrikeConflict('Correction records changed; review a fresh dry run.')
        if plan['streak_review_accounts']:
            raise StrikeConflict('Affected streaks require explicit review; no records changed.')
        now = datetime.now(timezone.utc)
        changed = []
        for row in plan['records']:
            if row['_id'] not in plan['changes']:
                continue
            fields = {'no_attack_correction': CORRECTION,
                      'no_attack_corrected_at': now, 'no_attack_corrected_by': ACTOR}
            if row['kind'] == 'strike':
                fields.update(revoked_at=now, revoked_by=ACTOR, revoke_reason=REASON)
            else:
                fields.update(kind='no_attack', original_kind='missed', reason=REASON)
            match = {'_id': row['_id'], 'guild_id': int(guild_id),
                     'war_key': {'$in': list(WAR_KEYS)}, 'kind': row['kind'],
                     'revoked_at': row.get('revoked_at')}
            result = await self.mongo.strike_records.update_one(match, {'$set': fields})
            if not result.matched_count:
                raise StrikeConflict('Correction changed during apply; review remaining records.')
            changed.append(row['_id'])
        after = await self.no_attack_correction(guild_id)
        if after['unrelated_hash'] != plan['unrelated_hash']:
            raise StrikeConflict('Unrelated records changed during correction; stop for review.')
        return {**after, 'applied': len(changed), 'changed_ids': changed}

    async def fwa_non_win_cleanup_plan(self, *, target, now=None):
        """Read-only, all-guild plan. Unknown evidence is reported, never guessed."""
        from utils.strike_fwa_cleanup import active, creation_time, make_plan, CUTOFF
        now = utc(now or datetime.now(timezone.utc))
        rows = await self.mongo.strike_records.find({}).to_list(length=None)
        snapshots = await self.mongo.strike_war_snapshots.find({}).to_list(length=None)
        snapshot_by_war = {(row.get('guild_id'), row.get('war_key')): row for row in snapshots}
        clan_types = {}
        selected, skipped, outcomes, created_after = [], [], {}, []
        for row in sorted(rows, key=lambda row: str(row['_id'])):
            if (not active(row, now) or row.get('source') != 'war'
                    or row.get('capture_source') not in ('clash_api', *IMPORT_CAPTURE_SOURCES)):
                continue
            identity = (row.get('guild_id'), row.get('war_key'))
            snapshot = snapshot_by_war.get(identity, {})
            context = row.get('strike_rule_context') or snapshot.get('strike_rule_context') or {}
            clan_type = row.get('clan_type') or context.get('clan_type')
            if not clan_type:
                try:
                    clan_tag = tag(row.get('clan_tag'))
                except (TypeError, ValueError) as error:
                    skipped.append({'guild_id': row.get('guild_id'), 'war_key': row.get('war_key'),
                                    'row_id': row['_id'], 'reason': str(error)})
                    continue
                if clan_tag not in clan_types:
                    # Exact identity fallback for historical records, not a
                    # directory of current choices. Preserve archived/removed
                    # clans' persisted type without inferring a historical type.
                    clan = await self.mongo.clans.find_one({'tag': clan_tag}, {'type': 1})
                    clan_types[clan_tag] = (clan or {}).get('type')
                clan_type = clan_types[clan_tag]
            if not clan_type:
                skipped.append({'guild_id': row.get('guild_id'), 'war_key': row.get('war_key'),
                                'row_id': row['_id'], 'reason': 'Clan type unknown'})
                continue
            if clan_type != 'FWA':
                continue
            try:
                if stamp(row['occurred_at']) > CUTOFF:
                    continue
                if creation_time(row) is not None and creation_time(row) > CUTOFF:
                    created_after.append({'row_id': row['_id'], 'war_key': row.get('war_key'),
                                          'reason': 'created after the rule change'})
                    continue
                if 'revoked_at' in row:
                    raise ValueError('revoked_at is present but false; requires manual review')
                if any(key in row for key in ('rule_cleanup', 'rule_cleanup_plan', 'rule_cleanup_receipt')):
                    raise ValueError('Existing cleanup metadata; requires manual review')
                war = snapshot.get('war')
                if not war:
                    clan, opponent, ended = row['war_key'].split(':', 2)
                    war = {'clan_tag': clan, 'opponent_tag': opponent, 'end_time': stamp(ended)}
                if (war_key(war) != row['war_key'] or tag(war['clan_tag']) != row['clan_tag']
                        or tag(war['opponent_tag']) != row['opponent_tag']
                        or stamp(war['end_time']) != stamp(row['occurred_at'])):
                    raise ValueError('Inconsistent war identity')
                if identity not in outcomes:
                    outcome, reason = await WarPlanStore(self.mongo).outcome(row['guild_id'], war, ignore_late=True)
                    if reason in ('War plan check failed', 'War plan unclear'):
                        raise ValueError(reason)
                    if outcome is None and reason not in ('War plan not found', 'War plan unclear'):
                        raise ValueError('Unknown war plan result: ' + str(reason))
                    if outcome not in (None, 'win', 'lose', 'blacklisted', 'mismatch'):
                        raise ValueError('Unknown war plan outcome')
                    outcomes[identity] = (outcome or 'no_plan', reason)
                outcome, reason = outcomes[identity]
                if outcome != 'win':
                    selected.append({'before': row, 'outcome': outcome, 'plan_reason': reason})
            except Exception as error:
                skipped.append({'guild_id': row.get('guild_id'), 'war_key': row.get('war_key'),
                                'row_id': row['_id'], 'reason': str(error)})
        limits = {guild: (await self.settings(guild))['strike_limit']
                  for guild in {row['guild_id'] for row in rows if active(row, now)}}
        return make_plan(rows, selected, skipped, created_after=created_after,
                         limits=limits, now=now, target=target)

    async def fwa_non_win_cleanup_prepare(self, plan, *, target, now=None):
        """Reconcile the reviewed writes before backup verification or mutation."""
        from utils.strike_fwa_cleanup import validate_plan, reconcile_plan
        validate_plan(plan)
        now = utc(now or datetime.now(timezone.utc))
        if target != plan['target']:
            raise ValueError('Apply target does not match plan')
        fresh = await self.fwa_non_win_cleanup_plan(target=target, now=now)
        rows = await self.mongo.strike_records.find({}).to_list(length=None)
        return reconcile_plan(plan, fresh, rows, now=now)

    async def fwa_non_win_cleanup_apply(self, plan, *, target, now=None, backed_applicable_ids=None):
        """Revalidate writes; tolerate live intake, expiry and staff revocations.

        A CLI backup gate freezes backed_applicable_ids. Revalidation may shrink
        that set but can never introduce a write omitted from backup checking.
        No notification/profile writes or ambiguous-write retries occur here.
        """
        from utils.strike_fwa_cleanup import revoked_row, FIELDS, digest, CLEANUP
        reviewed = await self.fwa_non_win_cleanup_prepare(plan, target=target, now=now)
        if reviewed['status'] != 'ready':
            return reviewed
        applicable = reviewed['applicable']
        if backed_applicable_ids is not None and not {item['row_id'] for item in applicable} <= set(backed_applicable_ids):
            return {'status': 'blocked', 'reason': 'Applicable rows expanded after backup verification; no writes',
                    'changed_ids': [], 'remaining_ids': plan['row_ids']}
        skipped = {key: reviewed[key] for key in ('expired_since_plan', 'revoked_since_plan')}
        remaining_ids = [item['row_id'] for item in applicable]
        if not applicable:
            return {'status': 'noop', 'reason': 'No applicable plan rows; no writes',
                    'changed_ids': [], 'remaining_ids': [], **skipped}
        changed = []
        for index, item in enumerate(applicable):
            try:
                before = await self.mongo.strike_records.find_one({'_id': item['row_id']})
                if before is None or digest(before) != item['before_hash']:
                    return {'status': 'blocked', 'reason': 'Selected row changed before apply',
                            'changed_ids': changed, 'remaining_ids': remaining_ids[index:], **skipped}
                # Expiry can cross while earlier rows are acknowledged. Check
                # the clock again immediately before this unchanged-row CAS.
                if stamp(before['expires_at']) <= utc(now or datetime.now(timezone.utc)):
                    skipped['expired_since_plan'].append(item['row_id'])
                    skipped['expired_since_plan'].sort()
                    continue
                after = revoked_row({**item, 'before': before}, plan['plan_hash'], notice_instant(datetime.now(timezone.utc)))
                # Keep full-document equality and check expiry at Mongo's
                # query clock, closing client-to-server submission delay.
                clock = utc(now) if now is not None else '$$NOW'
                expiry = {'$convert': {'input': '$expires_at', 'to': 'date',
                                       'onError': None, 'onNull': None}}
                unchanged = {'$eq': ['$$ROOT', {'$literal': before}]}
                result = await self.mongo.strike_records.update_one(
                    {'_id': before['_id'], 'revoked_at': {'$exists': False},
                     '$expr': {'$and': [unchanged, {'$gt': [expiry, clock]}]}},
                    {'$set': {key: after[key] for key in FIELDS}})
                if not result.matched_count:
                    expired = await self.mongo.strike_records.find_one(
                        {'_id': before['_id'], 'revoked_at': {'$exists': False},
                         '$expr': {'$and': [unchanged, {'$lte': [expiry, clock]}]}})
                    if expired == before and digest(expired) == item['before_hash']:
                        skipped['expired_since_plan'].append(item['row_id'])
                        skipped['expired_since_plan'].sort()
                        continue
                    raise StrikeConflict('Selected row changed during apply')
                changed.append(before['_id'])
                # Bound the network write: the confirmation clock is sampled
                # only after the revoke has been acknowledged, as in revoke().
                stored = await self.mongo.strike_records.find_one({'_id': before['_id']})
                if stored != after:
                    raise StrikeConflict('Revoked row changed before confirmation')
                confirmed = revoked_row({**item, 'before': before}, plan['plan_hash'],
                    after['revoked_at'], notice_instant(datetime.now(timezone.utc)))
                result = await self.mongo.strike_records.update_one(
                    {'_id': before['_id'], '$expr': {'$eq': ['$$ROOT', {'$literal': stored}]}},
                    {'$set': {'revocation_recorded_at': confirmed['revocation_recorded_at'],
                              'rule_cleanup_receipt': confirmed['rule_cleanup_receipt']}})
                if not result.matched_count:
                    raise StrikeConflict('Revocation confirmation changed; review receipt')
            except Exception as error:
                return {'status': 'blocked', 'reason': str(error), 'changed_ids': changed,
                        'remaining_ids': remaining_ids[index:], 'uncertain_id': item['row_id'], **skipped}
        try:
            rows = await self.mongo.strike_records.find({}).to_list(length=None)
            same_plan = sorted(row['_id'] for row in rows if row.get('rule_cleanup_plan') == plan['plan_hash'])
            outside = sorted(row['_id'] for row in rows if 'rule_cleanup' in row
                             and row['_id'] not in set(plan['row_ids']))
        except Exception as error:
            return {'status': 'blocked', 'reason': 'Cleanup-write audit unavailable: ' + str(error),
                    'changed_ids': changed, 'remaining_ids': [], **skipped}
        audit_ok = same_plan == sorted(changed) and not outside
        return {'status': 'applied' if audit_ok else 'blocked',
                'reason': 'Only reviewed cleanup rows touched' if audit_ok else 'Cleanup receipt audit mismatch; review',
                'changed_ids': changed, 'remaining_ids': [], 'same_plan_receipt_ids': same_plan,
                'outside_plan_cleanup_ids': outside, **skipped}

    async def fwa_non_win_cleanup_undo(self, plan, *, target):
        """Undo only unchanged durable receipts belonging to this reviewed plan."""
        from utils.strike_fwa_cleanup import validate_plan, revoked_row, FIELDS, digest, CLEANUP, external_revocation_matches
        validate_plan(plan)
        if target != plan['target']:
            raise ValueError('Undo target does not match plan')
        changed, remaining, untouched = [], [], []
        for index, item in enumerate(plan['selected']):
            try:
                row = await self.mongo.strike_records.find_one({'_id': item['row_id']})
                if row is not None and digest(row) == item['before_hash']:
                    continue  # Never applied, or already undone.
                if (row is not None and not any(key in row for key in
                        ('rule_cleanup', 'rule_cleanup_plan', 'rule_cleanup_receipt'))
                        and external_revocation_matches(row, item)):
                    untouched.append(item['row_id'])
                    continue
                receipt = (row or {}).get('rule_cleanup_receipt') or {}
                before = {key: deepcopy(value) for key, value in (row or {}).items() if key not in FIELDS}
                before.update(deepcopy(receipt.get('previous', {})))
                if (row is None or row.get('rule_cleanup') != CLEANUP
                        or row.get('rule_cleanup_plan') != plan['plan_hash']
                        or receipt.get('before_hash') != item['before_hash']
                        or digest(before) != item['before_hash']
                        or row != revoked_row({**item, 'before': before}, plan['plan_hash'], receipt.get('applied_at'), receipt.get('recorded_at'))):
                    remaining = plan['row_ids'][index:]
                    return {'status': 'blocked', 'reason': 'Undo row changed; no overwrite',
                            'changed_ids': changed, 'remaining_ids': remaining, 'untouched_ids': untouched}
                result = await self.mongo.strike_records.update_one(
                    {'_id': row['_id'], '$expr': {'$eq': ['$$ROOT', {'$literal': row}]}},
                    {'$set': {key: before[key] for key in FIELDS if key in before},
                     '$unset': {key: '' for key in FIELDS if key not in before}})
                if not result.matched_count:
                    raise StrikeConflict('Row changed during undo')
            except Exception as error:
                return {'status': 'blocked', 'reason': str(error), 'changed_ids': changed,
                        'remaining_ids': plan['row_ids'][index:], 'uncertain_id': item['row_id'], 'untouched_ids': untouched}
            changed.append(before['_id'])
        return {'status': 'undone', 'changed_ids': changed, 'remaining_ids': [], 'untouched_ids': untouched}

    async def _confirm_revocation(self, strike_id, started):
        await self._notice_metadata_update({
            '_id': strike_id, 'revocation_version': 1, 'revocation_started_at': started,
            'revocation_recorded_at': None}, {'$set': {'revocation_recorded_at': datetime.now(timezone.utc)}})

    async def revoke(self, guild_id: int, strike_id: str, actor_id: int, reason: str) -> dict:
        reason = str(reason or '').strip()
        if not 1 <= len(reason) <= 500:
            raise ValueError('Enter a reason of 500 characters or fewer.')
        now = datetime.now(timezone.utc)
        result = await self.mongo.strike_records.find_one_and_update(
            {'_id': str(strike_id), 'guild_id': int(guild_id), 'kind': 'strike',
             'revoked_at': {'$exists': False}},
            {'$set': {'revoked_at': now, 'revoked_by': int(actor_id), 'revoke_reason': reason,
                      'revocation_version': 1, 'revocation_started_at': now, 'revocation_recorded_at': None}},
            return_document=True)
        if result is None:
            raise ValueError('Strike not found or already removed.')
        await self._confirm_revocation(str(strike_id), now)
        return {**result, 'status': 'removed'}

    async def _preferred_cwl_history(self, query):
        """Exclude an imported CWL history row only when its official strike is visible."""
        companions = await self.mongo.strike_records.find(
            {**query, 'replaces_import_history_id': {'$exists': True}},
            {'replaces_import_history_id': 1},
        ).to_list(length=None)
        replaced = [row['replaces_import_history_id'] for row in companions]
        return {**query, '_id': {'$nin': replaced}} if replaced else query

    async def history(self, guild_id: int, *, player_tag=None, member_id=None,
                      clan_tag=None, status='strikes', limit=50, skip=0, now=None,
                      query=None, war_key=None) -> dict:
        search = str(query or '').strip()
        query: dict[str, Any] = {'guild_id': int(guild_id)}
        if player_tag:
            query['player_tag'] = tag(player_tag)
        if member_id:
            linked = await recruit_links.resolve(int(member_id))
            if linked.unavailable:
                raise RuntimeError('The account links are not available. The member history is not complete.')
            linked_tags = [tag(value) for value in linked.sources if value not in linked.conflicts]
            query['$or'] = [{'member_id': int(member_id)}, {'player_tag': {'$in': linked_tags}}]
        if clan_tag:
            query['clan_tag'] = tag(clan_tag)
        if war_key is not None:
            if not isinstance(war_key, str) or not 8 <= len(war_key) <= 160:
                raise ValueError('Select a saved war.')
            query['war_key'] = war_key
        if search:
            import re
            expression = re.escape(search[:80])
            terms = [{'player_name': {'$regex': expression, '$options': 'i'}},
                     {'reason': {'$regex': expression, '$options': 'i'}}]
            if search.startswith('#'):
                try:
                    terms.append({'player_tag': tag(search)})
                except ValueError:
                    pass
            query.setdefault('$and', []).append({'$or': terms})
        unrevoked = {'revoked_at': {'$in': [None, False, 0, '']}}
        if status == 'strikes':
            query['kind'] = 'strike'
        elif status in (None, 'all'):
            query['kind'] = {'$ne': 'completed'}
            query = await self._preferred_cwl_history(query)
        elif status == 'removed':
            query['revoked_at'] = {'$nin': [None, False, 0, '']}
        elif status in ('active', 'expired'):
            query.update(unrevoked)
            query.update(kind='strike', expires_at={
                '$gt' if status == 'active' else '$lte': utc(now or datetime.now(timezone.utc))})
        elif status in ('cwl', 'missed', 'exempt', 'completed', 'no_attack', 'mismatch', 'plan_neutral'):
            query.update(unrevoked)
            query['kind'] = status
        else:
            raise ValueError('Unknown history status.')
        limit = max(1, min(100, int(limit)))
        skip = max(0, int(skip))
        total = await self.mongo.strike_records.count_documents(query)
        rows = await self.mongo.strike_records.find(query).sort(
            [('occurred_at', -1), ('_id', 1)]).skip(skip).limit(limit).to_list(length=limit)
        return {'items': [{**row, 'status': status_of(row, now)} for row in rows], 'total': total}

    async def known_targets(self, guild_id: int, query: str, *, limit=25):
        """Bounded suggestions from saved profiles and ledger names, never global names."""
        import re
        limit = max(1, min(25, int(limit)))
        query = str(query).strip()
        if not 2 <= len(query) <= 80:
            return []
        name_match = {'$regex': re.escape(query), '$options': 'i'}
        profiles = await self.mongo.strike_profiles.find({
            'guild_id': int(guild_id), 'player_name': name_match}).sort(
                [('player_name', 1), ('player_tag', 1)]).limit(limit).to_list(length=limit)
        cursor = await self.mongo.strike_records.aggregate([
            {'$match': {'guild_id': int(guild_id)}},
            {'$sort': {'occurred_at': -1, '_id': 1}},
            {'$group': {'_id': '$player_tag', 'player_name': {'$first': '$player_name'}}},
            {'$match': {'player_name': name_match}},
            {'$sort': {'player_name': 1, '_id': 1}}, {'$limit': limit},
        ])
        records = await cursor.to_list(length=limit)
        found = {row['_id']: {'player_tag': row['_id'], 'player_name': row.get('player_name')}
                 for row in records}
        found.update({row['player_tag']: row for row in profiles})
        return sorted(found.values(), key=lambda row: (
            str(row.get('player_name') or '').casefold(), row['player_tag']))[:limit]

    async def saved_target_accounts(self, guild_id: int, players) -> list[dict]:
        """Display saved identities without one upstream request per suggestion."""
        players = list(dict.fromkeys(tag(player) for player in players))[:25]
        profiles = await self.mongo.strike_profiles.find({
            'guild_id': int(guild_id), 'player_tag': {'$in': players}}).to_list(length=25)
        by_tag = {row['player_tag']: row for row in profiles}
        # Exact saved-account identity lookups preserve kept clan labels in history.
        clan_names = {}
        for clan_tag in {row.get('current_clan_tag') for row in profiles if row.get('current_clan_tag')}:
            clan = await self.mongo.clans.find_one({'tag': clan_tag})
            if clan:
                clan_names[clan_tag] = clan.get('name')
        result = []
        for player in players:
            profile = by_tag.get(player, {})
            name = profile.get('player_name')
            if not name:
                latest = await self.mongo.strike_records.find({
                    'guild_id': int(guild_id), 'player_tag': player}).sort(
                    [('occurred_at', -1), ('_id', 1)]).limit(1).to_list(length=1)
                name = latest[0].get('player_name') if latest else None
            clan = profile.get('current_clan_tag')
            result.append({'tag': player, 'name': name or player,
                           'town_hall': profile.get('town_hall'),
                           'current_clan_tag': clan, 'current_clan_name': clan_names.get(clan)})
        return result

    async def leave_revision(self, guild_id: int, member_id: int) -> int:
        row = await self.mongo.strike_leaves.find_one({'_id': f'{int(guild_id)}:{int(member_id)}'})
        return (row or {}).get('revision', 0)

    async def history_exclusions(self, guild_id, players):
        """Neutral dispositions must survive later expiry of the ledger row."""
        rows = await self.mongo.strike_records.find(
            {
                "guild_id": int(guild_id),
                "player_tag": {"$in": list(players)},
                "source": "war",
            },
            {"player_tag": 1, "war_key": 1, "kind": 1, "exemption": 1, "revoked_at": 1},
        ).to_list(length=None)
        excluded = {}
        for row in rows:
            if row.get("war_key") and (
                row.get("kind") in ("mismatch", "exempt", "no_attack", "plan_neutral")
                or row.get("exemption")
                or row.get("revoked_at")
            ):
                excluded.setdefault(row["player_tag"], set()).add(row["war_key"])
        return excluded


    async def activity_observations(self, guild_id):
        """Fresh optional war dispositions; never reuse across ledger edits."""
        from utils.strike_activity_summary import record_query, observation_query
        from utils.strike_activity_projection import observation_pipeline, decode_observations
        query = observation_query(record_query(guild_id, None, datetime.now(timezone.utc)))
        data = await (await self.mongo.strike_records.aggregate(observation_pipeline(query))).to_list(length=1)
        return decode_observations(data[0]) if data else []

    async def activity_memberships_for(self, guild_id, players):
        """Read only the rejoin receipts for at most one live clan's tags."""
        players = sorted({tag(player) for player in players})
        if len(players) > 50:
            raise ValueError('A clan has at most 50 members')
        if not players:
            return []
        return await self.mongo.strike_profiles.find(
            {'guild_id': int(guild_id), 'player_tag': {'$in': players}},
            {'_id': 0, 'player_tag': 1, 'current_clan_tag': 1, 'roster_seen_at': 1,
             'departed_clan_tag': 1, 'departed_last_seen_at': 1},
        ).to_list(length=50)

    async def activity_clans_for(self, clans):
        """Check only the at most 100 clan tags named by 50 account receipts."""
        from utils.player_activity_polling import active_clan
        clans = sorted(set(clans))
        if len(clans) > 100 or any(not isinstance(value, str) for value in clans):
            raise ValueError('At most 100 clan tags are required')
        if not clans:
            return set()
        fields = {name: 1 for name in ('tag', 'archived', 'removed', 'deleted',
            'removed_at', 'deleted_at', 'active', 'status', 'type')}
        fields['_id'] = 0
        rows = await self.mongo.clans.find(active_clan_query({'tag': {'$in': clans}}), fields).to_list(length=100)
        return {row['tag'] for row in rows if row.get('tag') in clans and active_clan(row)}

    async def activity_observations_for(self, guild_id, players, *, now=None):
        """Read projected war dispositions for at most one live clan's tags."""
        from utils.strike_activity_summary import record_query, observation_query
        from utils.strike_activity_projection import FIELDS
        players = sorted({tag(player) for player in players})
        if len(players) > 50:
            raise ValueError('A clan has at most 50 members')
        if not players:
            return []
        now = utc(now or datetime.now(timezone.utc))
        query = observation_query(record_query(guild_id, players, now))
        return await self.mongo.strike_records.find(
            query, {'_id': 0, **{name: 1 for name in FIELDS}},
        ).to_list(length=None)

    async def activity_core(self, guild_id):
        """Fresh counts/profiles/settings; only clan display metadata is optional."""
        import asyncio
        from pymongo.errors import PyMongoError, NetworkTimeout
        from utils.player_activity_polling import active_clan
        from utils.player_activity_store import PlayerActivityStore
        from utils.strike_activity_summary import record_query, count_pipeline, decode_counts
        now = datetime.now(timezone.utc)
        profile_fields = {name: 1 for name in (
            'player_tag', 'player_name', 'member_id', 'discord_name', 'town_hall', 'weight',
            'current_clan_tag', 'departed_clan_tag', 'departed_last_seen_at', 'roster_seen_at',
            'replacement_listed', 'replacement_clan_tag', 'replacement_priority', 'replacement_note',
            'filler', 'filler_clan_tag', 'revision')}
        profile_fields['_id'] = 0
        clan_fields = {name: 1 for name in ('tag', 'name', 'archived', 'removed', 'deleted',
            'removed_at', 'deleted_at', 'active', 'status', 'type')}
        clan_fields['_id'] = 0
        async def counts():
            return decode_counts(await (await self.mongo.strike_records.aggregate(
                count_pipeline(record_query(guild_id, None, now), now))).to_list(length=None), validate=False)
        async def clans():
            # Awaiting allowlist: retained metadata classifies stored left-history; current choices filter below.
            try:
                rows = await asyncio.wait_for(
                    self.mongo.clans.find({}, clan_fields).to_list(length=None), timeout=.75)
            except (PyMongoError, TimeoutError):
                rows = _activity_clan_rows(self.mongo, guild_id)
                if rows is None:
                    raise
                return rows
            return _activity_clan_rows(self.mongo, guild_id, rows=rows)
        tasks = [asyncio.create_task(self.mongo.strike_profiles.find(
                    {'guild_id': int(guild_id)}, profile_fields).to_list(length=None)),
                 asyncio.create_task(counts()), asyncio.create_task(self.settings(guild_id)),
                 asyncio.create_task(clans()),
                 asyncio.create_task(PlayerActivityStore(self.mongo).headers())]
        try:
            values = await asyncio.gather(*tasks, return_exceptions=True)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        for value in values[:3]:
            if isinstance(value, BaseException):
                raise value  # Missing core data is an error, never zero strikes.
        profiles, totals, settings, clan_rows, headers = values
        if isinstance(headers, TimeoutError):
            raise NetworkTimeout('Strike account scope read timed out') from headers
        if isinstance(headers, BaseException):
            raise headers
        clan_warning = isinstance(clan_rows, (PyMongoError, TimeoutError))
        if isinstance(clan_rows, BaseException) and not clan_warning:
            raise clan_rows
        if clan_warning:
            raise NetworkTimeout('Family clans could not be checked') from clan_rows
        all_tags = {row['tag'] for row in clan_rows if row.get('tag') and active_clan(row)}
        replacement_profiles = [profile for profile in profiles
            if profile.get('current_clan_tag') in all_tags or (
                profile.get('departed_clan_tag') in all_tags
                and isinstance(profile.get('departed_last_seen_at'), datetime)
                and utc(profile['departed_last_seen_at']) >= now-REPLACEMENT_GRACE)]
        replacements = self._replacement_rows(replacement_profiles,
            {player: value['replacement_active'] for player, value in totals.items()},
            now=now, limit=None)
        return {'profiles': profiles, 'record_totals': totals,
                'clans': [row for row in clan_rows if active_clan(row) and row.get('tag')],
                'all_clan_types': {row['tag']: row.get('type') for row in clan_rows if row.get('tag')},
                'replacements': replacements, 'strike_limit': settings['strike_limit'],
                'clan_warning': clan_warning, 'read_at': now,
                'activity_headers': headers}

    async def account_list(self, guild_id: int, *, query=None, clan_tag=None,
                           status='active', limit=25, skip=0, action='all') -> dict:
        """One row per account, with active and retained 90-day strike counts."""
        if status not in ('active', 'all'):
            raise ValueError('Select active or all accounts.')
        if action not in ('all', 'over_limit', 'new_this_week'):
            raise ValueError('Select an action filter.')
        config = await self.settings(guild_id)
        threshold = config['strike_limit']
        summary = {'over_limit': 0, 'new_this_week': 0}
        search = str(query or '').strip()
        if len(search) > 80:
            raise ValueError('Use a shorter account search.')
        match: dict[str, Any] = {'guild_id': int(guild_id),
            'kind': 'strike' if status == 'active' else {'$in': ['strike', 'missed', 'exempt', 'cwl', 'no_attack', 'mismatch', 'plan_neutral']}}
        searched_member = None
        if search.startswith('#'):
            match['player_tag'] = tag(search)
        elif search.isascii() and search.isdigit():
            searched_member = int(search)
            linked = await recruit_links.resolve(searched_member)
            if linked.unavailable or linked.conflicts:
                raise RuntimeError('The account links are not available. The member history is not complete.')
            linked_tags = {tag(value) for value in linked.sources}
            saved_tags = await self.mongo.strike_records.distinct(
                'player_tag', {'guild_id': int(guild_id), 'member_id': searched_member})
            linked_tags.update(tag(value) for value in saved_tags)
            if not linked_tags:
                return {'items': [], 'total': 0, 'summary': summary, 'strike_limit': threshold}
            match['player_tag'] = {'$in': sorted(linked_tags)}
        now = datetime.now(timezone.utc)
        pipeline = [
            {'$match': match},
            {'$sort': {'occurred_at': -1, '_id': 1}},
            {'$group': {
                '_id': '$player_tag', 'player_name': {'$first': '$player_name'},
                'member_id': {'$first': '$member_id'},
                'link_status': {'$first': '$link_status'},
                'total_strikes': {'$sum': {'$cond': [
                    {'$eq': ['$kind', 'strike']}, 1, 0]}},
                'last_strike_at': {'$max': {'$cond': [
                    {'$eq': ['$kind', 'strike']}, '$occurred_at', None]}},
                'last_record_at': {'$first': '$occurred_at'},
                'new_this_week': {'$max': {'$cond': [{'$and': [
                    {'$eq': ['$kind', 'strike']}, {'$gt': ['$expires_at', now]},
                    {'$eq': [{'$ifNull': ['$revoked_at', None]}, None]},
                    {'$gte': ['$occurred_at', now - timedelta(days=7)]},
                    {'$lte': ['$occurred_at', now]},
                ]}, 1, 0]}},
                'active_strikes': {'$sum': {'$cond': [{'$and': [
                    {'$eq': ['$kind', 'strike']},
                    {'$gt': ['$expires_at', now]},
                    {'$eq': [{'$ifNull': ['$revoked_at', None]}, None]},
                ]}, 1, 0]}},
            }},
            {'$sort': {'active_strikes': -1, 'last_strike_at': -1,
                       'last_record_at': -1, '_id': 1}},
        ]
        grouped_cursor = await self.mongo.strike_records.aggregate(pipeline)
        # Configurable routes can place profiles in another database. Join bounded
        # batches in the storage owner; keep only the requested page in memory.
        limit = max(1, min(100, int(limit)))
        skip = max(0, int(skip))
        total = 0
        wanted_clan = tag(clan_tag) if clan_tag else None
        rows = []
        async def accept_batch(grouped):
            nonlocal total
            tags = [row['_id'] for row in grouped]
            profiles = await self.mongo.strike_profiles.find(
                {'guild_id': int(guild_id), 'player_tag': {'$in': tags}}).to_list(length=len(tags))
            profile_by_tag = {row['player_tag']: row for row in profiles}
            for row in grouped:
                if status == 'active' and row['active_strikes'] <= 0:
                    continue
                profile = profile_by_tag.get(row['_id']) or {}
                display_name = profile.get('player_name') or row.get('player_name') or row['_id']
                if search and not search.startswith('#') and searched_member is None:
                    if search.casefold() not in str(display_name).casefold():
                        continue
                seen = profile.get('roster_seen_at')
                fresh = isinstance(seen, datetime) and utc(seen) > now - timedelta(minutes=30)
                current_clan = profile.get('current_clan_tag')
                if wanted_clan and current_clan != wanted_clan:
                    continue
                over_limit = row['active_strikes'] >= threshold
                new_week = bool(row.get('new_this_week'))
                summary['over_limit'] += over_limit
                summary['new_this_week'] += new_week
                if action == 'over_limit' and not over_limit or action == 'new_this_week' and not new_week:
                    continue
                total += 1
                if not skip < total <= skip + limit:
                    continue
                display_owner = searched_member or profile.get('member_id') or row.get('member_id')
                rows.append({'player_tag': row['_id'],
                             'player_name': display_name, 'over_limit': over_limit, 'new_this_week': new_week,
                             'member_id': display_owner,
                             'link_status': 'linked' if display_owner else 'unlinked',
                             'current_clan_tag': current_clan,
                             'clan_seen_at': seen, 'clan_is_current': fresh,
                             'active_strikes': int(row['active_strikes']),
                             'total_strikes': int(row['total_strikes']),
                             'last_strike_at': row.get('last_strike_at'),
                             'last_record_at': row.get('last_record_at')})
        batch = []
        async for row in grouped_cursor:
            batch.append(row)
            if len(batch) == 200:
                await accept_batch(batch)
                batch = []
        if batch:
            await accept_batch(batch)
        return {'items': rows, 'total': total, 'summary': summary, 'strike_limit': threshold}

    async def _war_cursor(self, guild_id: int, *, clan_tag=None):
        """Group saved missed-attack incidents by exact war, without API rescans."""
        match = {'guild_id': int(guild_id), 'source': {'$in': ['war', 'cwl']},
                 'war_key': {'$exists': True},
                 'kind': {'$in': ['strike', 'missed', 'exempt', 'cwl', 'no_attack', 'mismatch', 'plan_neutral']}}
        if clan_tag:
            match['clan_tag'] = tag(clan_tag)
        match = await self._preferred_cwl_history(match)
        pipeline = [
            {'$match': match},
            {'$sort': {'occurred_at': -1, '_id': 1}},
            {'$group': {
                '_id': '$war_key',
                'clan_tag': {'$first': '$clan_tag'},
                'clan_name': {'$first': '$clan_name'},
                'opponent_tag': {'$first': '$opponent_tag'},
                'opponent_name': {'$first': '$opponent_name'},
                'war_end': {'$first': '$occurred_at'},
                'war_type': {'$first': '$war_type'},
                'capture_source': {'$first': '$capture_source'},
                'import_id': {'$first': '$import_id'},
                'war_plan_reason': {'$first': '$war_plan_reason'},
                'neutral_reasons': {'$addToSet': '$neutral_reason'},
                'plan_neutral': {'$max': {'$cond': [{'$eq': ['$kind', 'plan_neutral']}, 1, 0]}},
                'mismatch': {'$max': {'$cond': [{'$eq': ['$kind', 'mismatch']}, 1, 0]}},
                'no_attack': {'$max': {'$cond': [{'$eq': ['$kind', 'no_attack']}, 1, 0]}},
                'missed_accounts': {'$sum': {'$cond': [{'$gt': ['$missed_attacks', 0]}, 1, 0]}},
                'strikes': {'$sum': {'$cond': [{'$eq': ['$kind', 'strike']}, 1, 0]}},
                'one_missed': {'$sum': {'$cond': [{'$and': [
                    {'$ne': ['$source', 'cwl']}, {'$eq': ['$missed_attacks', 1]}]}, 1, 0]}},
                'cwl_missed': {'$sum': {'$cond': [{'$and': [
                    {'$eq': ['$source', 'cwl']}, {'$eq': ['$missed_attacks', 1]}]}, 1, 0]}},
            }},
            {'$sort': {'war_end': -1, '_id': 1}},
        ]
        return await self.mongo.strike_records.aggregate(pipeline)

    @staticmethod
    def _war_entry(row):
        reasons = sorted(reason for reason in (row.get('neutral_reasons') or []) if reason)
        return {'war_key': row['_id'], **{key: value for key, value in row.items() if key != '_id'},
                'neutral_reason': reasons[0] if len(reasons) == 1 else None,
                'war_type': row.get('war_type') or 'regular',
                'source_label': ('Clash API' if row.get('capture_source') == 'clash_api' else
                                 import_source_label(row) if import_source_label(row) else
                                 'ClashKing (legacy)')}

    async def war_list(self, guild_id: int, *, clan_tag=None, query=None, limit=1000) -> list[dict]:
        # Legacy internal callers retain the list contract. The HTTP path uses war_page.
        result = await self.war_page(guild_id, clan_tag=clan_tag, query=query,
                                     limit=limit, include_incomplete=False)
        return result['items']

    async def war_page(self, guild_id: int, *, clan_tag=None, query=None, limit=25,
                       skip=0, clan_names=None, include_incomplete=True, enrich_names=None) -> dict:
        """Filter the entire stored population, retaining only the requested prefix.

        An optional public name resolver enriches bounded batches before search.
        Storage remains independent of HTTP/provider adapters and Mongo routing.
        """
        import heapq
        search = str(query or '').strip().casefold()
        if len(search) > 80:
            raise ValueError('Use a shorter clan, opponent, or date.')
        limit, skip = max(1, min(100, int(limit))), max(0, int(skip))
        names = clan_names or {}
        retained, total = [], 0
        review_query = {'guild_id': int(guild_id), 'manual_review_required': True}
        if clan_tag:
            review_query['clan_tag'] = tag(clan_tag)
        reviews = {row['war_key']: row for row in await self.mongo.strike_war_snapshots.find(
            review_query).to_list(length=None)} if include_incomplete else {}
        def accept(row):
            nonlocal total
            if row['war_key'] in reviews:
                review = reviews[row['war_key']]
                row.update(incomplete=True, manual_review_required=True,
                           review_revision=review.get('review_revision', 0),
                           review_message=review.get('incomplete_reason') or 'Staff review required')
            row['clan_name'] = names.get(row.get('clan_tag')) or row.get('clan_name') or row.get('clan_tag')
            if search and search not in ' '.join(str(value or '') for value in (
                    row.get('clan_tag'), row.get('clan_name'), row.get('opponent_tag'),
                    row.get('opponent_name'), utc(row['war_end']).date().isoformat())).casefold():
                return
            total += 1
            # Ascending tuple is newest first, with deterministic war-key ties.
            order = (-utc(row['war_end']).timestamp(), row['war_key'])
            retained.append((order, row))
            if len(retained) > 2 * (skip + limit):
                retained[:] = heapq.nsmallest(skip + limit, retained, key=lambda item: item[0])
        batch = []
        async def flush():
            if enrich_names and search:
                await enrich_names(batch)
            for row in batch:
                accept(row)
            batch.clear()
        cursor = await self._war_cursor(guild_id, clan_tag=clan_tag)
        async for row in cursor:
            batch.append(self._war_entry(row))
            if len(batch) == 100:
                await flush()
        if include_incomplete:
            match = {'guild_id': int(guild_id), 'status': 'incomplete'}
            if clan_tag:
                match['clan_tag'] = tag(clan_tag)
            async for snapshot in self.mongo.strike_war_snapshots.find(match):
                # A saved incident takes precedence over the diagnostic placeholder.
                saved = await self.mongo.strike_records.find_one({
                    'guild_id': int(guild_id), 'war_key': snapshot['war_key'],
                    'source': {'$in': ['war', 'cwl']},
                    'kind': {'$in': ['strike', 'missed', 'exempt', 'cwl', 'no_attack', 'mismatch', 'plan_neutral']}}, {'_id': 1})
                if saved:
                    continue
                war = snapshot['war']
                batch.append({'war_key': snapshot['war_key'], 'clan_tag': snapshot['clan_tag'],
                        'clan_name': war.get('clan_name'), 'opponent_tag': war.get('opponent_tag'),
                        'opponent_name': war.get('opponent_name'), 'war_end': snapshot['end_time'],
                        'war_type': war.get('type'), 'missed_accounts': 0, 'strikes': 0,
                        'one_missed': 0, 'cwl_missed': 0, 'incomplete': True,
                        'review_message': snapshot.get('incomplete_reason') or
                            'War ended before final check: review in Find war',
                        'source_label': 'Clash API'})
                if len(batch) == 100:
                    await flush()
        await flush()
        ordered = heapq.nsmallest(skip + limit, retained, key=lambda item: item[0])
        return {'items': [item[1] for item in ordered[skip:]], 'total': total}

    async def replacement_preference(self, guild_id: int, player_tag: str) -> dict:
        player = tag(player_tag)
        row = await self.mongo.strike_profiles.find_one({'_id': f'{int(guild_id)}:{player}'}) or {}
        clan = row.get('current_clan_tag')
        marked = bool(row.get('replacement_listed') and row.get('replacement_clan_tag') == clan)
        filler = bool(row.get('filler') and row.get('filler_clan_tag') == clan)
        priority = row.get('replacement_priority') if marked else 'replace_first' if filler else None
        return {'player_tag': player, 'revision': row.get('revision', 0),
                'priority': priority, 'note': row.get('replacement_note', '') if marked else '',
                'clan_tag': clan, 'is_manual': marked or filler}

    async def set_replacement_preference(self, guild_id: int, player_tag: str,
                                         priority: str, note: str, actor_id: int,
                                         *, clan_tag: str, player_name=None, town_hall=None,
                                         only_if_unmarked=False, expected_revision=None) -> dict | None:
        """Mark one account for replacement in its verified current family clan."""
        player, clan = tag(player_tag), tag(clan_tag)
        if priority not in ('replace_first', 'high', 'normal'):
            raise ValueError('Select a replacement priority.')
        if not isinstance(note, str) or len(note.strip()) > 500:
            raise ValueError('Keep the note under 500 characters.')
        if not await self.mongo.clans.find_one({'tag': clan}, {'_id': 1}):
            raise ValueError('This account is not in a registered family clan.')
        now = datetime.now(timezone.utc)
        changes = {'guild_id': int(guild_id), 'player_tag': player,
                   'current_clan_tag': clan, 'roster_seen_at': now,
                   'replacement_listed': True, 'replacement_priority': priority,
                   'replacement_note': note.strip(), 'replacement_clan_tag': clan,
                   'replacement_updated_by': int(actor_id), 'replacement_updated_at': now,
                   'filler': priority == 'replace_first', 'filler_clan_tag': clan}
        if player_name:
            changes['player_name'] = str(player_name)
        if isinstance(town_hall, int) and not isinstance(town_hall, bool) and 0 < town_hall < 100:
            changes['town_hall'] = town_hall
        query = {'_id': f'{int(guild_id)}:{player}'}
        if expected_revision is not None:
            revision_match(expected_revision)
            previous = await self.mongo.strike_profiles.find_one(query)
            return await self._compare_write(self.mongo.strike_profiles, query['_id'],
                                             previous, changes, expected_revision)
        if only_if_unmarked:
            # A mark in another clan is inactive and may be replaced after transfer.
            # A current-clan mark wins even when two staff members submit together.
            query['$nor'] = [
                {'replacement_listed': True, 'replacement_clan_tag': clan},
                {'filler': True, 'filler_clan_tag': clan},
            ]
        try:
            await self.mongo.strike_profiles.update_one(
                query, {'$set': changes, '$inc': {'revision': 1}}, upsert=True)
        except DuplicateKeyError:
            if only_if_unmarked:
                return None
            raise
        return changes

    async def clear_replacement_preference(self, guild_id: int, player_tag: str,
                                           actor_id: int, *, expected_revision=None) -> dict | None:
        player = tag(player_tag)
        if expected_revision is not None:
            revision_match(expected_revision)
            key = f'{int(guild_id)}:{player}'
            previous = await self.mongo.strike_profiles.find_one({'_id': key})
            changes = {'guild_id': int(guild_id), 'player_tag': player,
                       'replacement_listed': False, 'replacement_priority': None,
                       'replacement_note': '', 'replacement_clan_tag': None,
                       'filler': False, 'filler_clan_tag': None,
                       'replacement_updated_by': int(actor_id),
                       'replacement_updated_at': datetime.now(timezone.utc)}
            return await self._compare_write(self.mongo.strike_profiles, key,
                                             previous, changes, expected_revision)
        await self.mongo.strike_profiles.update_one(
            {'_id': f'{int(guild_id)}:{player}'},
            {'$unset': {'replacement_listed': '', 'replacement_priority': '',
                        'replacement_note': '', 'replacement_clan_tag': '',
                        'filler_clan_tag': ''},
             '$set': {'filler': False, 'replacement_updated_by': int(actor_id),
                      'replacement_updated_at': datetime.now(timezone.utc)}})

    async def replacement_profiles(self, guild_id, clans):
        """One projected family snapshot, reusable by weight and ledger reads."""
        allowed = [row['tag'] for row in clans]
        return await self.mongo.strike_profiles.find({
            'guild_id': int(guild_id), '$or': [
                {'current_clan_tag': {'$in': allowed}},
                {'departed_clan_tag': {'$in': allowed},
                 'departed_last_seen_at': {'$gte': datetime.now(timezone.utc) - REPLACEMENT_GRACE}},
            ]}, REPLACEMENT_PROFILE_FIELDS).to_list(length=None)

    async def replacement(self, guild_id: int, recruit_weight: int | None = None, *,
                          clan_tag=None, limit=100, weights=None, browse_all=False,
                          family_scope='fwa', town_hall=None, profiles=None, clans=None) -> list[dict]:
        """Family list or weight matching across FWA/all registered clans."""
        matching = recruit_weight is not None
        if family_scope not in ('fwa', 'all'):
            raise ValueError('Select FWA or all clans.')
        if town_hall is not None and (not isinstance(town_hall, int) or isinstance(town_hall, bool)
                                      or not 1 <= town_hall < 100):
            raise ValueError('Select a valid Town Hall level.')
        if matching and (not isinstance(recruit_weight, int) or isinstance(recruit_weight, bool)
                         or not 0 < recruit_weight <= 500000):
            raise ValueError('Enter a positive recruit weight.')
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(minutes=30)
        query = {'guild_id': int(guild_id)}
        if town_hall is not None:
            query['town_hall'] = town_hall
        if matching:
            query['roster_seen_at'] = {'$gt': cutoff}
        if clan_tag:
            chosen = tag(clan_tag)
            clan = (next((row for row in clans if row.get('tag') == chosen), None)
                    if clans is not None else
                    await self.mongo.clans.find_one({'tag': chosen}, {'_id': 1, 'type': 1}))
            if not clan or (matching and family_scope == 'fwa' and clan.get('type') != 'FWA'):
                raise ValueError('Select a registered FWA clan.' if matching else 'Select a registered family clan.')
            query['current_clan_tag'] = chosen
        else:
            allowed = {'type': 'FWA'} if matching and family_scope == 'fwa' else {}
            if clans is None:
                clans = await self.mongo.clans.find(active_clan_query(allowed), {'tag': 1, 'type': 1}).to_list(length=None)
            query['current_clan_tag'] = {'$in': [tag(row['tag']) for row in clans
                if not allowed or row.get('type') == 'FWA']}
        if not matching:
            clan_filter = query.pop('current_clan_tag')
            query['$or'] = [
                {'current_clan_tag': clan_filter},
                {'departed_clan_tag': clan_filter,
                 'departed_last_seen_at': {'$gte': now - REPLACEMENT_GRACE}},
            ]
        if profiles is None:
            profiles = await self.mongo.strike_profiles.find(
                query, REPLACEMENT_PROFILE_FIELDS).to_list(length=None)
        if clans is not None:
            family = {row['tag'] for row in clans}
            profiles = [row for row in profiles if row.get('current_clan_tag') in family or (
                row.get('departed_clan_tag') in family and
                isinstance(row.get('departed_last_seen_at'), datetime) and
                utc(row['departed_last_seen_at']) >= now - REPLACEMENT_GRACE)]
        player_tags = [profile['player_tag'] for profile in profiles]
        counts = {}
        if player_tags:
            cursor = await self.mongo.strike_records.aggregate([
                {'$match': {'guild_id': int(guild_id), 'player_tag': {'$in': player_tags},
                            'kind': 'strike', 'revoked_at': {'$exists': False},
                            'expires_at': {'$gt': now}}},
                {'$group': {'_id': '$player_tag', 'count': {'$sum': 1}}},
            ])
            counts = {row['_id']: row['count'] for row in await cursor.to_list(length=None)}
        return self._replacement_rows(profiles, counts, now=now, recruit_weight=recruit_weight,
                                      clan_tag=clan_tag, limit=limit, weights=weights, browse_all=browse_all)

    @staticmethod
    def _replacement_rows(profiles, counts, *, now, recruit_weight=None,
                          clan_tag=None, limit=100, weights=None, browse_all=False):
        """Same eligibility rules for live reads and the activity snapshot."""
        rows = []
        matching = recruit_weight is not None
        chosen = tag(clan_tag) if clan_tag else None
        for profile in profiles:
            old_clan = profile.get('departed_clan_tag')
            departed = bool(not matching and old_clan and not profile.get('current_clan_tag'))
            # Reads must not expose an overdue original-clan mark merely because
            # the current family clan matched. Durable cleanup remains sync-owned.
            if (departed and isinstance(profile.get('departed_last_seen_at'), datetime)
                    and utc(profile['departed_last_seen_at']) < now - REPLACEMENT_GRACE):
                continue
            current_clan = old_clan if departed else profile.get('current_clan_tag')
            if clan_tag and current_clan != chosen:
                continue
            marked_clan = profile.get('replacement_clan_tag')
            marked = bool(profile.get('replacement_listed') and marked_clan == current_clan)
            legacy_filler = bool(profile.get('filler') and profile.get('filler_clan_tag') == current_clan)
            priority = profile.get('replacement_priority') if marked else None
            if priority not in ('replace_first', 'high', 'normal'):
                priority = 'replace_first' if legacy_filler else 'normal'
            weight = (weights or {}).get(profile['player_tag'], profile.get('weight'))
            if not strict_int(weight) or weight <= 0:
                weight = None
            else:
                weight = int(weight)
            count = counts.get(profile['player_tag'], 0)
            if not matching and not browse_all and not (marked or legacy_filler or count):
                continue
            seen = profile.get('roster_seen_at')
            last_seen = profile.get('departed_last_seen_at') if departed else seen
            age = max(0, int((now - utc(last_seen)).total_seconds())) if isinstance(last_seen, datetime) else None
            ago = (f'{age // 86400} d ago' if age is not None and age >= 86400 else
                   f'{age // 3600} h ago' if age is not None and age >= 3600 else
                   f'{age // 60} min ago' if age is not None else 'time unknown')
            stale = not isinstance(seen, datetime) or utc(seen) < now - timedelta(hours=24)
            rows.append({**profile, 'weight': weight, 'clan_seen_at': seen,
                         'stale': stale, 'left_label': f'Left clan · {ago}' if departed else '',
                         'last_seen_label': f'Last seen {ago}' if stale and not departed else '',
                         'departed': departed, 'last_seen_clan_tag': current_clan,
                         'last_seen_at': profile.get('departed_last_seen_at') if departed else seen,
                         'clan_is_current': bool(not departed and not stale),
                         'filler': priority == 'replace_first' and (marked or legacy_filler),
                         'replacement_listed': marked or legacy_filler, 'is_manual': marked or legacy_filler,
                         'replacement_priority': priority,
                         'replacement_note': profile.get('replacement_note', '') if marked else '',
                         'active_strikes': count,
                         'weight_difference': abs(weight - recruit_weight) if matching and weight is not None else None})
        priority_rank = {'replace_first': 2, 'high': 1, 'normal': 0}
        rows.sort(key=lambda row: (row['weight_difference'] is None if matching else False,
                                   -priority_rank[row['replacement_priority']],
                                   -row['active_strikes'],
                                   row['weight'] is None,
                                   row['weight_difference'] if matching and row['weight_difference'] is not None else 0,
                                   row['player_tag']))
        return rows if limit is None else rows[:max(1, min(5000, int(limit)))]

    async def _exemption(self, guild_id: int, player: str, member_id: int | None,
                         occurred_at: datetime, roles: set[int], *, leave_cache=None,
                         fwa_rep_allowed=True, resolved_roles=None) -> str | None:
        if member_id is None:
            return None
        if roles:
            found = resolved_roles
            if found is None:
                if self.role_resolver is None:
                    return 'pending_role_check'
                try:
                    found = await self.role_resolver(int(guild_id), int(member_id))
                except Exception:
                    return 'pending_role_check'
            if found is None:
                return 'pending_role_check'
            matched = {int(item) for item in found} & roles
            if not fwa_rep_allowed:
                matched.discard(FWA_REP_ROLE_ID)
            if matched:
                return 'role'
        if leave_cache is not None:
            if member_id not in leave_cache:
                current = await self.mongo.strike_leaves.find_one({'_id': f'{int(guild_id)}:{int(member_id)}'})
                await self._finish_leave_history(f'{int(guild_id)}:{int(member_id)}', current)
                with pymongo.timeout(30):
                    history = await self.mongo.strike_leave_history.find({
                        'guild_id': int(guild_id), 'member_id': int(member_id)}).to_list(length=None)
                leave_cache[member_id] = ([current] if current else []) + history
            for leave in leave_cache[member_id]:
                selected = leave.get('account_tags')
                if (utc(leave.get('starts_at', leave['updated_at'])) <= occurred_at < utc(leave['until'])
                        and (selected is None or player in selected)):
                    return 'leave'
            return None
        leave = await self.mongo.strike_leaves.find_one({'_id': f'{int(guild_id)}:{int(member_id)}'})
        await self._finish_leave_history(f'{int(guild_id)}:{int(member_id)}', leave)
        if leave and utc(leave.get('starts_at', leave['updated_at'])) <= occurred_at < utc(leave['until']):
            selected = leave.get('account_tags')
            if selected is None or player in selected:
                return 'leave'
        prior = await self.mongo.strike_leave_history.find_one({
            'guild_id': int(guild_id), 'member_id': int(member_id),
            'starts_at': {'$lte': occurred_at}, 'until': {'$gt': occurred_at},
            '$or': [{'account_tags': None}, {'account_tags': player}]})
        if prior:
            return 'leave'
        return None

    async def _resolve_members(self, guild_id: int, tags: list[str]):
        found = await self.link_resolver(tags)
        owners = getattr(found, 'owners', None)
        if owners is None:
            raise RuntimeError('Account links unavailable; war scan deferred.')
        if getattr(found, 'unavailable', ()):
            # A partial link result may hide a role-exempt owner.
            raise RuntimeError('Account links unavailable; war scan deferred.')
        normalized = recruit_links.PlayerOwners(
            owners={tag(key): value for key, value in owners.items()},
            conflicts=tuple(tag(item) for item in getattr(found, 'conflicts', ())),
            provider_owners={tag(key): value for key, value in getattr(found, 'provider_owners', {}).items()},
            multiple_provider_owners=tuple(tag(player) for player in getattr(found, 'multiple_provider_owners', ())))
        return {player: await choose_owner(guild_id, player, normalized, self.role_resolver)
                for player in tags}

    async def preview_import(self, guild_id: int, wars: list[dict], actor_id: int = 0,
                             *, cwl_wars=()) -> dict:
        from uuid import uuid4
        now = datetime.now(timezone.utc)
        report = {'wars': 0, 'strikes': 0, 'missed': 0, 'exempt': 0,
                  'cwl_wars': 0, 'cwl_records': 0, 'cwl_missed': 0,
                  'existing': 0, 'skipped': [], 'items': [], 'deferred_accounts': [], 'war_list': []}
        accepted, accepted_cwl = [], []
        seen_rows = set()
        owner_cache = {}
        leave_cache = {}
        seen_wars = set()

        def war_summary(war, rows, existing_ids):
            key = import_war_key(war)
            counts = {'strikes': 0, 'exempt': 0, 'history_only': 0, 'duplicates': 0,
                      'records': 0, 'grouped_records': 0}
            for row in rows:
                if row['_id'] in existing_ids or row['_id'] in seen_rows:
                    counts['duplicates'] += 1
                    continue
                counts['records'] += 1
                category = 'strikes' if row['kind'] == 'strike' else 'exempt' if row['kind'] == 'exempt' else 'history_only'
                counts[category] += 1
                counts['grouped_records'] += not import_entry_visible(row)
            report['war_list'].append({
                'war_key': key, 'war_type': war['type'],
                'clan_name': war.get('clan_name') or war['clan_tag'],
                'opponent_name': war.get('opponent_name') or war['opponent_tag'],
                'war_end': stamp(war['end_time']), **counts,
            })
            return key

        for war in wars:
            try:
                validate_war(war, now=now)
                if stamp(war['end_time']) < now - timedelta(days=IMPORT_DAYS):
                    raise ValueError('Outside the 60-day import window.')
                rows = await self._war_rows(guild_id, war, owner_cache=owner_cache,
                                            leave_cache=leave_cache, deferred=report['deferred_accounts'])
                for row in rows:
                    row['capture_source'] = 'clashperk_import'
            except (ValueError, RuntimeError, KeyError, TypeError) as error:
                report['skipped'].append({'war': str(war.get('clan_tag', '?')), 'reason': str(error)})
                continue
            key = import_war_key(war)
            if key in seen_wars:
                continue
            seen_wars.add(key)
            report['wars'] += 1
            accepted.append(war)
            missed_rows = [row for row in rows
                           if row['kind'] != 'completed' or row.get('link_status') == 'resolved_conflict']
            existing_ids = set()
            if missed_rows:
                existing = await self.mongo.strike_records.find(
                    {'_id': {'$in': [row['_id'] for row in missed_rows]}},
                    {'_id': 1},
                ).to_list(length=None)
                existing_ids = {row['_id'] for row in existing}
            key = war_summary(war, missed_rows, existing_ids)
            for row in missed_rows:
                row['war_key'] = key
                if row['_id'] in existing_ids or row['_id'] in seen_rows:
                    report['existing'] += 1
                    continue
                seen_rows.add(row['_id'])
                report['items'].append({**row, 'status': status_of(row)})
                if row['kind'] == 'strike':
                    report['strikes'] += 1
                elif row['kind'] == 'missed':
                    report['missed'] += 1
                elif row['kind'] == 'exempt':
                    report['exempt'] += 1
        cwl_owner_cache = {}
        for war in cwl_wars:
            try:
                validate_cwl_war(war, now=now)
                if stamp(war['end_time']) < now - timedelta(days=IMPORT_DAYS):
                    raise ValueError('Outside the 60-day import window.')
                rows = await self._cwl_rows(guild_id, war, owner_cache=cwl_owner_cache)
                for row in rows:
                    row['capture_source'] = 'clashperk_import'
            except (ValueError, RuntimeError, KeyError, TypeError) as error:
                report['skipped'].append({'war': str(war.get('clan_tag', '?')),
                                          'reason': str(error), 'war_type': 'cwl'})
                continue
            key = import_war_key(war)
            if key in seen_wars:
                continue
            seen_wars.add(key)
            report['cwl_wars'] += 1
            accepted_cwl.append(war)
            existing = await self.mongo.strike_records.find(
                {'_id': {'$in': [row['_id'] for row in rows]}}, {'_id': 1}).to_list(length=None)
            existing_ids = {row['_id'] for row in existing}
            key = war_summary(war, rows, existing_ids)
            for row in rows:
                row['war_key'] = key
                if row['_id'] in existing_ids or row['_id'] in seen_rows:
                    report['existing'] += 1
                    continue
                seen_rows.add(row['_id'])
                report['items'].append({**row, 'status': 'recorded'})
                report['cwl_records'] += 1
                report['cwl_missed'] += row['missed_attacks']
        report['war_list'].sort(key=lambda row: (row['war_end'], row['war_key']), reverse=True)
        preview_id = uuid4().hex
        preview = {
            '_id': preview_id, 'guild_id': int(guild_id), 'actor_id': int(actor_id),
            'created_at': now, 'expires_at': now + timedelta(hours=24),
            'wars': accepted, 'cwl_wars': accepted_cwl,
            'war_keys': [row['war_key'] for row in report['war_list']],
            'approved_row_wars': {row['_id']: row['war_key'] for row in report['items']},
            'approved_rows': {item['_id']: item['kind'] for item in report['items']},
            'approved_neutral_reasons': {item['_id']: item.get('neutral_reason') for item in report['items']},
            'deferred_rows': {item['row_id']: item['reason'] for item in report['deferred_accounts']},
        }
        try:
            with pymongo.timeout(90):
                await self.mongo.strike_imports.insert_one(preview)
        except (NetworkTimeout, ExecutionTimeout, WTimeoutError, AutoReconnect) as error:
            try:
                with pymongo.timeout(30):
                    saved = await self.mongo.strike_imports.find_one({'_id': preview_id}, {'_id': 1})
            except Exception:
                raise error
            if saved is None:
                raise
        return {**report, 'deferred_count': len(report['deferred_accounts']), 'preview_id': preview_id,
                'summary': {'strikes': report['strikes'],
                            'accounts': len({row['player_tag'] for row in report['items'] if row['kind'] == 'strike'}),
                            'history_only': len(report['items']) - report['strikes']}}

    async def _war_rows(self, guild_id: int, war: dict, *, owner_cache=None, leave_cache=None,
                        deferred=None, check_all=False, rules334=True, rule_context=None) -> list[dict]:
        validate_war(war)
        if stamp(war['end_time']) < datetime.now(timezone.utc) - timedelta(days=RECORD_DAYS):
            raise ValueError('War is outside the retention window.')
        clan = tag(war['clan_tag'])
        registered = await self.mongo.clans.find_one({'tag': clan}, {'_id': 1, 'type': 1})
        if not registered:
            raise ValueError('Clan is not registered.')
        if rule_context is not None:
            registered = {**registered, 'type': rule_context['clan_type']}
        outcome, plan_reason = None, None
        if rule_context is not None:
            outcome, plan_reason = rule_context['outcome'], rule_context['plan_reason']
        elif registered.get('type') == 'FWA':
            try:
                outcome, plan_reason = await WarPlanStore(self.mongo).outcome(guild_id, war)
            except Exception:
                plan_reason = 'War plan check failed'
        mismatch = outcome == 'mismatch'
        neutral_reason = ('lazy_clan' if registered.get('type') == 'CWL' else
                          (outcome if outcome in ('lose', 'blacklisted') else 'no_plan')
                          if registered.get('type') == 'FWA' and outcome not in ('win', 'mismatch')
                          else None)
        if not rules334:
            neutral_reason = None
        neutral = mismatch or neutral_reason is not None
        settings = await self.settings(guild_id)
        members = war['members']
        tags = [tag(member['tag']) for member in members]
        resolved = {} if owner_cache is None else owner_cache
        missing = [player for player in tags if player not in resolved]
        if missing:
            resolved.update(await self._resolve_members(guild_id, missing))

        exempt_roles = {int(item) for item in settings['exempt_role_ids']}
        ended = stamp(war['end_time'])
        key = war_key(war)
        rows = []
        for member in members:
            player = tag(member['tag'])
            missed = 2 - member['attacks']
            row_id = f'war:{int(guild_id)}:{key}:{player}'
            identity = resolved[player]
            reason = (('multiple_provider_owners' if identity.reason == 'multiple_provider_owners'
                       else 'Discord roles unavailable') if identity.pending else None)
            owner = identity.member_id
            exemption = None
            if not neutral and reason is None and (missed or check_all):
                exemption = await self._exemption(
                    guild_id, player, owner, ended, exempt_roles, leave_cache=leave_cache,
                    fwa_rep_allowed=not rules334 or registered.get('type') == 'FWA',
                    resolved_roles=identity.roles)
                if exemption == 'pending_role_check':
                    reason = 'Discord roles unavailable'
            if reason is not None:
                if deferred is not None:
                    deferred.append({'row_id': row_id, 'player_tag': player,
                                     'player_name': member.get('name') or player,
                                     'clan_tag': clan, 'clan_name': war.get('clan_name'),
                                     'war_end': ended, 'missed_attacks': missed,
                                     'reason': reason})
                continue
            kind = 'exempt' if missed and exemption else ('strike' if missed == 2 else ('missed' if missed == 1 else 'completed'))
            if mismatch:
                kind = 'mismatch'
            elif neutral_reason:
                kind = 'plan_neutral'
            rows.append({'_id': row_id,
                         'guild_id': int(guild_id), 'player_tag': player,
                         'member_id': owner,
                         'link_status': identity.status, 'link_reason': identity.reason,
                         'link_candidates': identity.candidates,
                         'link_owner_name': identity.display_name,
                         'player_name': member.get('name') or player,
                         'clan_tag': clan, 'clan_name': war.get('clan_name'),
                         'opponent_tag': tag(war['opponent_tag']),
                         'opponent_name': war.get('opponent_name'),
                         'war_plan_reason': plan_reason, 'neutral_reason': neutral_reason,
                         'war_key': key, 'kind': kind, 'source': 'war',
                         'capture_source': 'clash_api',
                         'reason': ('Both attacks missed' if missed == 2 else ('One attack missed' if missed else 'Both attacks used')),
                         'missed_attacks': missed, 'exemption': exemption,
                         'occurred_at': ended, 'purge_after': ended + timedelta(days=RECORD_DAYS),
                         'expires_at': ended + timedelta(days=STRIKE_DAYS)})
        return rows

    async def _cwl_rows(self, guild_id: int, war: dict, *, owner_cache=None,
                        automatic=False, deferred=None) -> list[dict]:
        validate_cwl_war(war)
        if stamp(war['end_time']) < datetime.now(timezone.utc) - timedelta(days=RECORD_DAYS):
            raise ValueError('War is outside the retention window.')
        clan = tag(war['clan_tag'])
        registered = await self.mongo.clans.find_one({'tag': clan}, {'_id': 1})
        if not registered:
            raise ValueError('Clan is not registered.')
        ended = stamp(war['end_time'])
        pool = None
        pool_unavailable = False
        if automatic and cwl_strikes_enabled_for(ended):
            import re
            cycle = war.get('cwl_cycle')
            if not isinstance(cycle, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', cycle):
                pool_unavailable = True
            else:
                try:
                    if cycle not in self._cwl_pools:
                        self._cwl_pools[cycle] = await self.cwl_pool_resolver(self.mongo, cycle)
                    pool = self._cwl_pools[cycle].get(clan)
                except DashboardDurabilityError:
                    pool_unavailable = True
        main_strikes = pool == 'main'
        settings = await self.settings(guild_id) if main_strikes else None
        exempt_roles = {int(item) for item in settings['exempt_role_ids']} if settings else set()
        tags = [tag(member['tag']) for member in war['members']]
        resolved = {} if owner_cache is None else owner_cache
        missing = [player for player in tags if player not in resolved]
        if missing:
            try:
                decisions = await self._resolve_members(guild_id, missing)
            except Exception:
                decisions = {player: StrikeOwner(None, 'unknown', 'link_unavailable')
                             for player in missing}
            resolved.update(decisions)
        # Preview caches may contain decisions from a regular war for the same account.
        if not main_strikes and any(resolved[player].reason == 'multiple_provider_owners' for player in tags):
            raise RuntimeError('Link conflict · several owners; war scan deferred.')
        if not main_strikes and any(resolved[player].pending for player in tags):
            raise RuntimeError('Discord roles unavailable; war scan deferred.')
        key = cwl_war_key(war)
        rows = []
        for member in war['members']:
            player = tag(member['tag'])
            identity = resolved[player]
            used = member['attacks']
            exemption = None
            if pool_unavailable and used == 0:
                if deferred is not None:
                    deferred.append({'row_id': f'cwl:{int(guild_id)}:{key}:{player}',
                                     'player_tag': player, 'player_name': member.get('name') or player,
                                     'clan_tag': clan, 'clan_name': war.get('clan_name'),
                                     'war_end': ended, 'missed_attacks': 1,
                                     'reason': 'CWL hosting pool unavailable'})
                continue
            if main_strikes and used == 0:
                reason = identity.reason if identity.pending or identity.status == 'unknown' else None
                if reason is None:
                    exemption = await self._exemption(
                        guild_id, player, identity.member_id, ended, exempt_roles,
                        fwa_rep_allowed=False, resolved_roles=identity.roles)
                    if exemption == 'pending_role_check':
                        reason = 'Discord roles unavailable'
                if reason is not None:
                    if deferred is not None:
                        deferred.append({'row_id': f'cwl:{int(guild_id)}:{key}:{player}',
                                         'player_tag': player, 'player_name': member.get('name') or player,
                                         'clan_tag': clan, 'clan_name': war.get('clan_name'),
                                         'war_end': ended, 'missed_attacks': 1, 'reason': reason})
                    continue
            kind = ('exempt' if exemption else 'strike') if main_strikes and used == 0 else 'cwl'
            row = {'_id': f'cwl:{int(guild_id)}:{key}:{player}',
                         'guild_id': int(guild_id), 'player_tag': player,
                         'member_id': identity.member_id, 'link_status': identity.status,
                         'link_reason': identity.reason, 'link_candidates': identity.candidates,
                         'link_owner_name': identity.display_name,
                         'player_name': member.get('name') or player,
                         'clan_tag': clan, 'clan_name': war.get('clan_name'),
                         'opponent_tag': tag(war['opponent_tag']),
                         'opponent_name': war.get('opponent_name'),
                         'war_key': key, 'war_type': 'cwl', 'war_tag': tag(war['war_tag']),
                         'cwl_cycle': war.get('cwl_cycle'), 'cwl_day': war.get('cwl_day'),
                         'kind': kind, 'source': 'cwl', 'exemption': exemption,
                         'capture_source': 'clash_api',
                         'reason': 'CWL attack missed' if used == 0 else 'CWL attack used',
                         'attacks_used': used, 'attacks_per_member': 1,
                         'missed_attacks': 1 - used, 'occurred_at': ended,
                         'purge_after': ended + timedelta(days=RECORD_DAYS)}
            if kind == 'strike':
                row['expires_at'] = ended + timedelta(days=STRIKE_DAYS)
                row['official_capture_token'] = f'notice-v1:{int(guild_id)}:{war_key(war)}'
                row['town_hall'] = member.get('town_hall')
            rows.append(row)
        return rows

    async def process_cwl_war(self, guild_id: int, war: dict, *, owner_cache=None) -> dict:
        """Record CWL history and eligible Main missed attacks without streak events."""
        deferred = []
        rows = await self._cwl_rows(guild_id, war, owner_cache=owner_cache,
                                    automatic=True, deferred=deferred)
        added = existing = missed = strikes = 0
        token = f'notice-v1:{int(guild_id)}:{war_key(war)}'
        for row in rows:
            inserted = False
            try:
                await self._insert_record(row)
                inserted = True
            except DuplicateKeyError:
                saved = await self.mongo.strike_records.find_one({'_id': row['_id']})
                if (saved and saved.get('kind') == 'cwl'
                        and saved.get('capture_source') in IMPORT_CAPTURE_SOURCES):
                    # A history import must not reserve the official strike ID.
                    # Preserve the imported row and use a stable companion ID.
                    history_id = row['_id']
                    row = {**row, '_id': f'{history_id}:official', 'replaces_import_history_id': history_id}
                    if row['kind'] == 'strike':
                        try:
                            await self._insert_record(row)
                            inserted = True
                        except DuplicateKeyError:
                            saved = await self.mongo.strike_records.find_one({'_id': row['_id']})
                    else:
                        official = await self.mongo.strike_records.find_one({'_id': row['_id']})
                        if official is not None:
                            saved = official
            if inserted:
                added += 1
                missed += row['missed_attacks']
                strikes += row['kind'] == 'strike'
            else:
                existing += 1
                if (saved and saved.get('official_capture_token') == token
                        and saved.get('kind') == 'strike'
                        and any(saved.get(field) != row.get(field) for field in
                                ('member_id', 'link_status', 'kind', 'exemption'))):
                    await self.mongo.strike_records.update_one(
                        {'_id': row['_id'], 'official_capture_token': token,
                         'member_id': saved.get('member_id'), 'kind': 'strike'},
                        {'$set': {'notice_owner_suppressed': True}})
        return {'records': added, 'existing': existing, 'cwl_missed': missed,
                'strikes': strikes, 'war_key': cwl_war_key(war),
                'deferred_count': len(deferred), 'deferred_accounts': deferred}

    async def streak(self, guild_id: int, player_tag: str) -> dict:
        profile = await self.mongo.strike_profiles.find_one(
            {'_id': f'{int(guild_id)}:{tag(player_tag)}'}) or {}
        return {'count': int(profile.get('streak_count', 0)),
                'last_war_key': profile.get('streak_last_war_key')}

    async def _finish_streak_receipt(self, profile: dict):
        """Replay only frozen strike IDs. Concurrent helpers do the same writes."""
        receipt = profile['streak_pending']
        for strike_id in receipt['strike_ids']:
            started = datetime.now(timezone.utc)
            removed = await self.mongo.strike_records.update_one(
                {'_id': strike_id, 'guild_id': profile['guild_id'],
                 'player_tag': profile['player_tag'], 'kind': 'strike',
                 'revoked_at': {'$exists': False}},
                {'$set': {'revoked_at': receipt['applied_at'], 'revoked_by': 'system',
                          'revoke_reason': receipt['reason'],
                          'streak_receipt_id': receipt['row_id'], 'revocation_version': 1,
                          'revocation_started_at': started, 'revocation_recorded_at': None}})
            if removed.matched_count:
                await self._confirm_revocation(strike_id, started)
        await self.mongo.strike_records.update_one(
            {'_id': receipt['row_id']}, {'$set': {'streak_receipt': receipt}})
        await self.mongo.strike_profiles.update_one(
            {'_id': profile['_id'], 'streak_pending.row_id': receipt['row_id']},
            {'$set': {'streak_count': receipt['count'],
                      'streak_last_war_key': receipt['war_key'],
                      'streak_last_order': receipt['order']},
             '$unset': {'streak_pending': ''}, '$inc': {'streak_version': 1}})

    async def _count_streak(self, row: dict) -> bool:
        """Serialize per account with a durable CAS reservation, without leases.

        Older unresolved captured wars block newer account events. The reservation
        freezes both the next count and target strikes before any revoke; a crash
        or another worker may safely finish it. Completed event receipts stay on
        the retained war ledger; the permanent profile watermark rejects old replays.
        """
        if row.get('kind') in NEUTRAL_KINDS:
            return True
        guild_id, player = row['guild_id'], row['player_tag']
        profile_id = f'{guild_id}:{player}'
        order = utc(row['occurred_at']).isoformat() + ':' + row['war_key']
        with pymongo.timeout(30):
            snapshots = await self.mongo.strike_war_snapshots.find(
                {'guild_id': guild_id, 'seen_active': True,
                 '$or': [{'status': 'observing'}, {'manual_review_required': True}],
                 'end_time': {'$lte': row['occurred_at']}}).to_list(length=None)
        for snapshot in snapshots:
            other = snapshot['war']
            other_order = utc(snapshot['end_time']).isoformat() + ':' + snapshot['war_key']
            if (other_order < order and other.get('type') == 'regular'
                    and any(tag(m['tag']) == player for m in other.get('members', []))):
                older = await self.mongo.strike_records.find_one(
                    {'_id': f'war:{guild_id}:{snapshot["war_key"]}:{player}'})
                if older and older.get('kind') in NEUTRAL_KINDS:
                    continue
                if not older or not older.get('streak_receipt'):
                    return False
        await self.mongo.strike_profiles.update_one(
            {'_id': profile_id}, {'$setOnInsert': {'guild_id': guild_id,
                'player_tag': player}}, upsert=True)
        for _ in range(12):
            profile = await self.mongo.strike_profiles.find_one({'_id': profile_id})
            if profile.get('streak_pending'):
                await self._finish_streak_receipt(profile)
                continue
            if profile.get('streak_last_order', '') >= order:
                return True
            count = int(profile.get('streak_count', 0))
            reason = None
            if row['kind'] != 'exempt' and not row.get('exemption'):
                count = count + 1 if row['missed_attacks'] == 0 else 0
                if count == REMOVE_ALL_WARS:
                    reason = 'Reset by streak (6 wars played)'
                    count = 0
                elif count > 0 and count % REMOVE_ONE_WARS == 0:
                    reason = 'Cleared by streak (2 wars played)'
            now = datetime.now(timezone.utc)
            targets = []
            if reason:
                with pymongo.timeout(30):
                    targets = await self.mongo.strike_records.find(
                        {'guild_id': guild_id, 'player_tag': player, 'kind': 'strike',
                         'revoked_at': {'$exists': False}, 'expires_at': {'$gt': now}}).to_list(length=None)
                targets.sort(key=lambda item: (utc(item['occurred_at']), item['_id']))
                if count:
                    targets = targets[:1]
            receipt = {'row_id': row['_id'], 'war_key': row['war_key'],
                       'order': order, 'count': count, 'applied_at': now,
                       'reason': reason, 'strike_ids': [item['_id'] for item in targets]}
            version = ({'$exists': False} if 'streak_version' not in profile
                       else profile['streak_version'])
            won = await self.mongo.strike_profiles.update_one(
                {'_id': profile_id, 'streak_version': version,
                 'streak_pending': {'$exists': False}},
                {'$set': {'streak_pending': receipt}})
            if won.matched_count:
                await self._finish_streak_receipt({**profile, 'streak_pending': receipt})
                return True
        return False

    async def process_war(self, guild_id: int, war: dict, *, official_capture=False) -> dict:
        deferred = []
        if official_capture:
            from utils.strike_tracking import StrikeTracking
            snapshot = await StrikeTracking(self.mongo).snapshot(guild_id, war)
            if (not snapshot or utc(snapshot['end_time']) != utc(war['end_time'])
                    or not snapshot.get('seen_active')
                    or snapshot.get('status') != 'observing' or not war.get('complete')):
                return {'applied': 0, 'existing': 0, 'strikes': 0, 'deferred_count': 0,
                        'capture_deferred': True}
        rule_context = None
        if official_capture:
            validate_war(war)
            # Claim the saved final end before any player ledger write. An end
            # move and this claim compete on the same document, so an old-end
            # worker cannot race a new-end worker into two player events.
            await self.mongo.strike_war_snapshots.update_one(
                {'_id': snapshot['_id'], 'end_time': war['end_time'],
                 'status': 'observing', 'seen_active': True,
                 'strike_processing_end_time': {'$exists': False}},
                {'$set': {'strike_processing_end_time': war['end_time']}})
            snapshot = await self.mongo.strike_war_snapshots.find_one({'_id': snapshot['_id']})
            if (snapshot is None or snapshot.get('status') != 'observing'
                    or utc(snapshot['end_time']) != utc(war['end_time'])
                    or snapshot.get('strike_processing_end_time') is None
                    or utc(snapshot['strike_processing_end_time']) != utc(war['end_time'])):
                return {'applied': 0, 'existing': 0, 'strikes': 0, 'deferred_count': 0,
                        'capture_deferred': True}
            rule_context = snapshot.get('strike_rule_context')
            if rule_context is None:
                clan = await self.mongo.clans.find_one({'tag': tag(war['clan_tag'])}, {'type': 1})
                if clan is None:
                    raise ValueError('Clan is not registered.')
                outcome, plan_reason = None, None
                if clan.get('type') == 'FWA':
                    try:
                        outcome, plan_reason = await WarPlanStore(self.mongo).outcome(guild_id, war)
                    except Exception:
                        plan_reason = 'War plan check failed'
                prior_row = await self.mongo.strike_records.find_one(
                    {'guild_id': int(guild_id), 'war_key': war_key(war), 'source': 'war',
                     'capture_source': 'clash_api', 'import_id': {'$exists': False}})
                legacy = prior_row is not None
                candidate = {'clan_type': clan.get('type'), 'outcome': outcome,
                             'plan_reason': plan_reason, 'legacy': legacy}
                await self.mongo.strike_war_snapshots.update_one(
                    {'_id': snapshot['_id'], 'end_time': war['end_time'],
                     'status': 'observing', 'seen_active': True,
                     'strike_rule_context': {'$exists': False}},
                    {'$set': {'strike_rule_context': candidate}})
                saved_snapshot = await self.mongo.strike_war_snapshots.find_one({'_id': snapshot['_id']})
                if (saved_snapshot.get('status') != 'observing'
                        or utc(saved_snapshot['end_time']) != utc(war['end_time'])
                        or not saved_snapshot.get('seen_active')):
                    return {'applied': 0, 'existing': 0, 'strikes': 0, 'deferred_count': 0,
                        'capture_deferred': True}
                rule_context = saved_snapshot.get('strike_rule_context')
                if rule_context is None:
                    raise RuntimeError('Strike rule context unavailable; war scan deferred.')
        preserved_players = set()
        if official_capture and snapshot.get('end_time_history'):
            old_keys = [war_key({**war, 'end_time': old_end})
                        for old_end in snapshot['end_time_history']]
            with pymongo.timeout(30):
                preserved = await self.mongo.strike_records.find({
                    'guild_id': int(guild_id), 'war_key': {'$in': old_keys},
                    'source': 'war',
                }, {'player_tag': 1}).to_list(length=None)
            preserved_players = {item['player_tag'] for item in preserved}
        rows = await self._war_rows(guild_id, war, deferred=deferred,
                                    check_all=official_capture, rule_context=rule_context,
                                    rules334=not (rule_context or {}).get('legacy', False))
        deferred = [item for item in deferred if item['player_tag'] not in preserved_players]
        applied = strikes = 0
        existing = len(preserved_players)
        resolved_conflicts = []
        for row in rows:
            if row['player_tag'] in preserved_players:
                continue
            if official_capture and row['kind'] not in NEUTRAL_KINDS:
                row['streak_eligible'] = True
            if official_capture and row['kind'] == 'strike':
                row['official_capture_token'] = f'notice-v1:{int(guild_id)}:{war_key(war)}'
                row['town_hall'] = next((member.get('town_hall') for member in war['members']
                                          if tag(member['tag']) == row['player_tag']), None)
            try:
                await self._insert_record(row)
                applied += 1
                strikes += row['kind'] == 'strike'
            except DuplicateKeyError:
                existing += 1
                if official_capture and row.get('link_status') in ('linked', 'unlinked', 'resolved_conflict'):
                    exact_event = {
                        '_id': row['_id'], 'guild_id': int(guild_id), 'war_key': row['war_key'],
                        'kind': 'strike', 'source': 'war', 'capture_source': 'clash_api',
                        'import_id': {'$exists': False},
                        'official_capture_token': f'notice-v1:{int(guild_id)}:{war_key(war)}',
                    }
                    committed = await self.mongo.strike_records.find_one(exact_event)
                    if committed is not None and (
                            row.get('member_id') != committed.get('member_id')
                            or row.get('link_status') != committed.get('link_status')
                            or row.get('link_status') == 'resolved_conflict'
                            or row['kind'] != committed['kind']
                            or row['exemption'] != committed.get('exemption')
                            or committed.get('notice_owner_suppressed') is True):
                        # Compare the effective identity to avoid overwriting a concurrent retry.
                        prior_identity = {field: committed.get(field) for field in ('member_id', 'link_status')}
                        if row['kind'] == committed['kind'] and row['exemption'] == committed.get('exemption'):
                            identity = {field: row[field] for field in (
                                'member_id', 'link_status', 'link_reason', 'link_candidates', 'link_owner_name')}
                            if committed.get('link_status') == 'resolved_conflict' and row['link_status'] != 'resolved_conflict':
                                # Retain the prior private conflict fact without displaying it as
                                # the current effective owner or exposing candidates in notices.
                                audit = list(committed.get('link_conflict_audit') or [])
                                fact = {field: committed.get(field) for field in (
                                    'member_id', 'link_reason', 'link_candidates', 'link_owner_name')}
                                if fact not in audit:
                                    audit.append(fact)
                                identity['link_conflict_audit'] = audit
                            await self.mongo.strike_records.update_one(
                                {**exact_event, **prior_identity, 'exemption': row['exemption']},
                                {'$set': identity, '$unset': {'notice_owner_suppressed': ''}})
                        else:
                            # Preserve applied ledger/streak events, and notify neither owner.
                            await self.mongo.strike_records.update_one({**exact_event, **prior_identity}, {
                                '$set': {'notice_owner_suppressed': True}})
            if official_capture:
                saved = await self.mongo.strike_records.find_one({'_id': row['_id']})
                if saved.get('link_status') == 'resolved_conflict':
                    resolved_conflicts.append({
                        'player_tag': saved['player_tag'], 'player_name': saved['player_name'],
                        'war_end': saved['occurred_at'], 'link_owner_name': saved.get('link_owner_name') or 'Member',
                        'link_reason': saved.get('link_reason')})
                # Never convert an imported/legacy row into a new streak event.
                if saved.get('kind') not in NEUTRAL_KINDS and saved.get('streak_eligible') is True and saved.get('capture_source') == 'clash_api' and not saved.get('import_id'):
                    if not await self._count_streak(saved):
                        deferred.append({'row_id': row['_id'],
                                         'player_tag': row['player_tag'],
                                         'player_name': row['player_name'],
                                         'clan_tag': row['clan_tag'],
                                         'clan_name': row.get('clan_name'),
                                         'war_end': row['occurred_at'],
                                         'missed_attacks': row['missed_attacks'],
                                         'reason': 'Earlier captured war pending'})
        return {'applied': applied, 'existing': existing,
                'strikes': strikes, 'war_key': war_key(war),
                'deferred_accounts': deferred, 'deferred_count': len(deferred),
                'resolved_conflicts': resolved_conflicts}

    async def official_strike_rows(self, guild_id, war):
        """Exact committed rows from this official capture; no totals or history scan."""
        rows = await self.mongo.strike_records.find({
            'guild_id': int(guild_id), 'war_key': import_war_key(war), 'kind': 'strike',
            'source': 'cwl' if war.get('type') == 'cwl' else 'war', 'capture_source': 'clash_api', 'import_id': {'$exists': False},
            'official_capture_token': f'notice-v1:{int(guild_id)}:{war_key(war)}',
        }).sort('player_tag', 1).to_list(length=None)
        return [row for row in rows if row.get('notice_owner_suppressed') is not True]

    async def official_strike_cohort(self, guild_id, war, *, as_of=None, through=None, include_totals=True):
        """Only rows first inserted by this official capture, across partial retries."""
        if as_of is None and include_totals:
            await notice_causal_fence()
        rows = await self.official_strike_rows(guild_id, war)
        result = []
        for row in rows:
            if row.get('notice_owner_suppressed') is True:
                continue
            item = {key: row.get(key) for key in ('player_tag', 'player_name', 'member_id',
                                                'link_status', 'link_reason', 'link_owner_name', 'town_hall')}
            if include_totals:
                item['active_strikes'] = await self._notice_active_total(
                    guild_id, row['player_tag'], as_of or datetime.now(timezone.utc), through=through)
            result.append(item)
        return result

    async def _notice_active_total(self, guild_id, player, as_of, *, through=None):
        cutoff = notice_instant(as_of)
        upper = notice_instant(through or as_of)
        if (through is not None and upper <= cutoff) or upper < cutoff:
            raise StrikeNoticeTotalsUnavailable('Finalization timing is unavailable.')
        if datetime.now(timezone.utc) - cutoff > timedelta(days=30):
            raise StrikeNoticeTotalsUnavailable('Retained strike history is too old to reconstruct.')
        rows = await self.mongo.strike_records.find({
            'guild_id': int(guild_id), 'player_tag': player, 'kind': 'strike',
        }).to_list(length=None)
        count = 0
        for row in rows:
            occurred, expires = row.get('occurred_at'), row.get('expires_at')
            if not isinstance(occurred, datetime) or not isinstance(expires, datetime):
                raise StrikeNoticeTotalsUnavailable('A strike timestamp is unavailable.')
            if notice_instant(occurred) > upper or notice_instant(expires) < cutoff:
                continue
            if notice_instant(occurred) >= cutoff or notice_instant(expires) <= upper:
                raise StrikeNoticeTotalsUnavailable('A strike changed during finalization.')
            revoked = row.get('revoked_at')
            if revoked:
                if not isinstance(revoked, datetime):
                    raise StrikeNoticeTotalsUnavailable('A strike removal timestamp is unavailable.')
                if 'revocation_version' in row:
                    began, ended = row.get('revocation_started_at'), row.get('revocation_recorded_at')
                    if (not strict_int(row['revocation_version']) or row['revocation_version'] != 1 or
                            not isinstance(began, datetime) or not isinstance(ended, datetime) or notice_instant(ended) < notice_instant(began)):
                        raise StrikeNoticeTotalsUnavailable('Removal acknowledgement timing is unavailable.')
                    if notice_instant(ended) < cutoff:
                        continue
                    if notice_instant(began) <= upper:
                        raise StrikeNoticeTotalsUnavailable('A removal crossed finalization.')
                else:
                    if notice_instant(revoked) < cutoff:
                        continue
                    if notice_instant(revoked) <= upper:
                        raise StrikeNoticeTotalsUnavailable('A removal crossed finalization.')
            if 'recorded_version' in row:
                started, recorded = row.get('recording_started_at'), row.get('recorded_at')
                if not strict_int(row['recorded_version']) or row['recorded_version'] != 1 or not isinstance(started, datetime):
                    raise StrikeNoticeTotalsUnavailable('Strike intake timing is unavailable.')
                if notice_instant(started) > upper:
                    continue
                if (not isinstance(recorded, datetime) or notice_instant(recorded) < notice_instant(started) or
                        notice_instant(recorded) >= cutoff):
                    raise StrikeNoticeTotalsUnavailable('Strike intake crossed the finalization boundary.')
            elif row.get('official_capture_token') or 'recorded_at' in row:
                raise StrikeNoticeTotalsUnavailable('Strike intake metadata is incomplete.')
            # Unstamped pre-335 rows form the retained historical baseline.
            count += 1
        return count

    @staticmethod
    def _validate_import_preview(preview, guild_id, actor_id):
        now = datetime.now(timezone.utc)
        if (preview is None or preview.get('guild_id') != int(guild_id)
                or preview.get('actor_id') != int(actor_id)
                or utc(preview['expires_at']) <= now):
            raise ValueError('Import preview expired or belongs to another staff member.')

    @staticmethod
    def _validate_import_war_keys(preview, war_keys):
        if not isinstance(preview.get('war_keys'), list):
            raise ValueError('Create a new preview.')
        if (not isinstance(war_keys, list) or not 1 <= len(war_keys) <= 500
                or any(not isinstance(key, str) or not 1 <= len(key) <= 250 for key in war_keys)
                or not set(war_keys) <= set(preview['war_keys'])):
            raise ValueError('Select wars to import.')

    async def validate_import_selection(self, guild_id: int, preview_id: str, actor_id: int,
                                        war_keys) -> dict:
        query = {'_id': str(preview_id), 'guild_id': int(guild_id),
                 'actor_id': int(actor_id),
                 'expires_at': {'$gt': datetime.now(timezone.utc)}}
        projection = {'_id': 1, 'guild_id': 1, 'actor_id': 1,
                      'expires_at': 1, 'war_keys': 1}
        preview = await self.mongo.strike_imports.find_one({
            **query, '$expr': {'$eq': [{'$type': '$approved_row_wars'}, 'object']}},
            projection)
        if preview is None:
            # A narrow fallback preserves the legacy-preview error without
            # transferring the potentially large approved-row maps.
            legacy = await self.mongo.strike_imports.find_one(query, projection)
            self._validate_import_preview(legacy, guild_id, actor_id)
            raise ValueError('Create a new preview.')
        self._validate_import_preview(preview, guild_id, actor_id)
        self._validate_import_war_keys(preview, war_keys)
        return preview

    async def apply_import(self, guild_id: int, preview_id: str, actor_id: int,
                           excluded_keys=(), *, war_keys=None) -> dict:
        with pymongo.timeout(120):
            preview = await self.mongo.strike_imports.find_one({
                '_id': str(preview_id), 'guild_id': int(guild_id),
                'actor_id': int(actor_id),
                'expires_at': {'$gt': datetime.now(timezone.utc)}})
        self._validate_import_preview(preview, guild_id, actor_id)
        if not isinstance(preview.get('approved_row_wars'), dict):
            raise ValueError('Create a new preview.')
        self._validate_import_war_keys(preview, war_keys)
        now = datetime.now(timezone.utc)
        selected = set(war_keys)
        excluded = set(excluded_keys)
        approved = preview['approved_rows']
        if not excluded <= set(approved):
            raise ValueError('Excluded incident is not in this preview.')
        excluded = {key for key in excluded if preview['approved_row_wars'].get(key) in selected}
        results = {'wars': 0, 'cwl_wars': 0, 'cwl_records': 0, 'cwl_missed': 0,
                   'applied': 0, 'existing': 0, 'strikes': 0,
                   'excluded': len(excluded), 'skipped': [], 'deferred_accounts': []}
        cutoff = now - timedelta(days=IMPORT_DAYS)
        attempted = set()
        owner_cache = {}
        leave_cache = {}
        for war in preview['wars']:
            if import_war_key(war) not in selected:
                continue
            try:
                validate_war(war, now=now)
                if stamp(war['end_time']) < cutoff:
                    raise ValueError('Outside the 60-day import window.')
                rows = await self._war_rows(guild_id, war, owner_cache=owner_cache,
                                            leave_cache=leave_cache, deferred=results['deferred_accounts'])
            except (ValueError, RuntimeError, KeyError, TypeError) as error:
                results['skipped'].append({'war': str(war.get('clan_tag', '?')), 'reason': str(error)})
                continue
            results['wars'] += 1
            for row in rows:
                if row['_id'] in attempted:
                    continue
                attempted.add(row['_id'])
                if await self.mongo.strike_records.find_one({'_id': row['_id'], 'guild_id': int(guild_id)}):
                    results['existing'] += 1
                    continue
                original = approved.get(row['_id'])
                if original is None:
                    if row['_id'] in preview.get('deferred_rows', {}):
                        results['deferred_accounts'].append({
                            'row_id': row['_id'], 'player_tag': row['player_tag'],
                            'player_name': row['player_name'], 'clan_tag': row['clan_tag'],
                            'clan_name': row.get('clan_name'), 'war_end': row['occurred_at'],
                            'missed_attacks': row['missed_attacks'],
                            'reason': 'Not approved in this preview; create a new preview'})
                    continue
                if row['_id'] in excluded:
                    continue
                neutral_changed = (original == 'plan_neutral' and
                    row.get('neutral_reason') != preview.get('approved_neutral_reasons', {}).get(row['_id']))
                if ((original in NEUTRAL_KINDS or row['kind'] in NEUTRAL_KINDS)
                        and (row['kind'] != original or neutral_changed)):
                    results['deferred_accounts'].append({
                        'row_id': row['_id'], 'player_tag': row['player_tag'],
                        'reason': 'War plan changed; create a new preview'})
                    continue
                # An exemption discovered since preview can lower a strike.
                # Clearing an exemption cannot promote an originally exempt row.
                if original != 'strike' and row['kind'] == 'strike':
                    row['kind'] = original
                    row['exemption'] = 'preview_exempt' if original == 'exempt' else None
                row['created_by'] = int(actor_id)
                row['import_id'] = str(preview_id)
                row['capture_source'] = 'clashperk_import'
                try:
                    await self._insert_record(row)
                    results['applied'] += 1
                    results['strikes'] += row['kind'] == 'strike'
                except DuplicateKeyError:
                    results['existing'] += 1
        cwl_owner_cache = {}
        for war in preview.get('cwl_wars', ()):
            if import_war_key(war) not in selected:
                continue
            try:
                validate_cwl_war(war, now=now)
                if stamp(war['end_time']) < cutoff:
                    raise ValueError('Outside the 60-day import window.')
                rows = await self._cwl_rows(guild_id, war, owner_cache=cwl_owner_cache)
            except (ValueError, RuntimeError, KeyError, TypeError) as error:
                results['skipped'].append({'war': str(war.get('clan_tag', '?')),
                                           'reason': str(error), 'war_type': 'cwl'})
                continue
            results['cwl_wars'] += 1
            for row in rows:
                if row['_id'] in attempted:
                    continue
                attempted.add(row['_id'])
                if await self.mongo.strike_records.find_one({'_id': row['_id'], 'guild_id': int(guild_id)}):
                    results['existing'] += 1
                    continue
                if approved.get(row['_id']) != 'cwl' or row['_id'] in excluded:
                    continue
                row['created_by'] = int(actor_id)
                row['import_id'] = str(preview_id)
                row['capture_source'] = 'clashperk_import'
                try:
                    await self.mongo.strike_records.insert_one(row)
                    results['applied'] += 1
                    results['cwl_records'] += 1
                    results['cwl_missed'] += row['missed_attacks']
                except DuplicateKeyError:
                    results['existing'] += 1
        return {**results, 'deferred_count': len(results['deferred_accounts']),
                'added_strikes': results['strikes'], 'duplicates': results['existing'],
                'history_only': results['applied'] - results['strikes']}
