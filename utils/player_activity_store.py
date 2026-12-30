"""Single owner for bounded player_activity documents and optimistic writes."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging

log = logging.getLogger(__name__)

import pymongo
from pymongo.errors import DuplicateKeyError

from utils.player_activity import observe, baseline
from utils.player_activity_raids import latest_raid_end
from utils.strike_store import tag, utc


PLAYER_READ_FIELDS = {
    'membership': ('_id', 'revision', 'current_clan_tag', 'left_at', 'last_roster_at',
                   'previous_roster_at', 'family_since', 'updated_at',
                   'raid_membership_ends', 'raid_clan_history'),
    'history': ('_id', 'current_clan_tag', 'tracking_started_at'),
    'raids': ('_id', 'raid_logs_reviewed', 'raid_checked_weekends', 'raid_membership_ends',
              'raid_clan_history', 'previous_roster_at', 'last_roster_at', 'family_since', 'left_at'),
    'seed': ('_id', 'current_clan_tag', 'last_seen_at', 'seed_job_version', 'seed_status', 'seed_attempts'),
    'war_merge': ('_id', 'revision', 'recent_wars', 'recent_wars_version'),
    'raid_merge': ('_id', 'revision', 'raid_weekends', 'raid_checked_weekends', 'raid_logs_reviewed'),
}


def player_read_fields(view):
    return {field: 1 for field in PLAYER_READ_FIELDS[view]} if view is not None else None


class PlayerActivityStore:
    def __init__(self, mongo):
        self.collection = mongo.player_activity
        self._roster_seen = {}

    async def ensure_indexes(self):
        """Return readiness; a failed index must not stop activity observations."""
        # D19: release only after a verified backup and recorded counts. Players
        # have a tag and no kind; retired history_clan caches also have left_at.
        # Equality to null includes missing kind, unlike unsupported partial $ne.
        indexes = (
            ('current_clan_tag', {'name': 'activity_family_clan'}),
            ('left_at', {
                'name': 'activity_departed_player_180d',
                'expireAfterSeconds': 180 * 24 * 60 * 60,
                'partialFilterExpression': {
                    'kind': None,
                    'tag': {'$type': 'string'},
                    'left_at': {'$exists': True, '$type': 'date'},
                },
            }),
        )
        for field, options in indexes:
            try:
                with pymongo.timeout(30):
                    await self.collection.create_index(field, **options)
            except Exception:
                log.exception('Player activity index unavailable: %s', options['name'])
                return False
        return True

    async def all_players(self, *, view=None):
        with pymongo.timeout(30):
            return await self.collection.find({"kind": {"$ne": "history_clan"}}, player_read_fields(view)).to_list(
                length=None
            )

    async def overview(self):
        """Lossless bounded page signals, without per-unit baselines/history cache."""
        from utils.player_activity_projection import dictionary_pipeline, decode_dictionary
        data = await (await self.collection.aggregate(dictionary_pipeline())).to_list(length=1)
        return decode_dictionary(data[0]) if data else []

    async def for_clan_members(self, players, *, wars=False):
        """Read only the current clan's signal fields, capped at 50 accounts."""
        players = sorted({tag(player) for player in players})
        if len(players) > 50:
            raise ValueError('A clan has at most 50 members')
        if not players:
            return []
        fields = {'_id': 0, 'tag': 1}
        if wars:
            from utils.player_activity_projection import WAR_FIELDS
            fields.update({'recent_wars.' + name: 1 for name in WAR_FIELDS})
        else:
            fields.update(last_seen_at=1, last_seen_source=1, left_at=1, current_clan_tag=1)
        return await self.collection.find(
            {'_id': {'$in': players}, 'kind': {'$ne': 'history_clan'}}, fields,
        ).to_list(length=50)

    async def latest_tracking_update(self):
        """Return the global watermark used by the Strikes activity view."""
        row = await self.collection.find_one(
            {'kind': {'$ne': 'history_clan'}, 'updated_at': {'$type': 'date'}},
            {'_id': 0, 'updated_at': 1}, sort=[('updated_at', -1)],
        )
        return row.get('updated_at') if row else None

    async def headers(self):
        """Fresh row eligibility only; never use these fields as activity signals."""
        return await self.collection.find(
            {'kind': {'$ne': 'history_clan'}},
            {'_id': 0, 'tag': 1, 'current_clan_tag': 1, 'left_at': 1},
        ).to_list(length=None)

    async def mark_seed_attempt(self, player_tag, status, version):
        fields = {'seed_job_version': version, 'seed_status': status,
                  'seed_attempted_at': datetime.now(timezone.utc)}
        # Switching versions and recording its first result share one write.
        # A crash cannot combine a new version with an old completed status.
        result = await self.collection.update_one(
            {'_id': tag(player_tag), 'seed_job_version': {'$ne': version}},
            {'$set': {**fields, 'seed_attempts': 1}, '$inc': {'revision': 1}})
        if not result.matched_count:
            await self.collection.update_one(
                {'_id': tag(player_tag), 'seed_job_version': version},
                {'$set': fields, '$inc': {'revision': 1, 'seed_attempts': 1}})

    async def get(self, player_tag, *, view=None):
        return await self.collection.find_one({'_id': tag(player_tag)}, player_read_fields(view))

    async def record(self, player: dict, clan_tag: str, *, now=None, on_observation=None):
        """Save a read and synchronously expose its winning prior state, if requested.

        The callback runs only after the optimistic write succeeds. It must queue
        work immediately, because this method never waits for alert delivery.
        """
        now = utc(now or datetime.now(timezone.utc))
        key = tag(player['tag'])
        clan = tag(clan_tag)
        for _ in range(5):
            previous = await self.get(key)
            if previous and previous.get('updated_at') and utc(previous['updated_at']) >= now:
                return False  # Do not let a late API response roll the baseline back.
            if (previous and previous.get('current_clan_tag') == clan and not previous.get('left_at')
                    and previous.get('updated_at') and utc(previous['updated_at']).date() == now.date()
                    and all(previous.get('baseline', {}).get(key) == value for key, value in baseline(player).items())):
                return False
            state = observe(previous, player, now=now)
            state.update(_id=key, tag=key, current_clan_tag=clan, left_at=None,
                         revision=int((previous or {}).get('revision', 0)) + 1)
            if previous is None:
                try:
                    await self.collection.insert_one(state)
                    self._observed(on_observation, previous, player, now)
                    return True
                except DuplicateKeyError:
                    continue
            result = await self.collection.replace_one(
                {'_id': key, 'revision': previous['revision']}, state)
            if result.matched_count:
                self._observed(on_observation, previous, player, now)
                return True
        raise RuntimeError('Player activity changed concurrently')

    @staticmethod
    def _observed(callback, previous, player, now):
        if callback is not None:
            try:
                callback(previous, player, now)
            except Exception:
                # The activity observation is durable even if its consumer fails.
                log.warning('Player activity observation callback unavailable')

    async def seed(self, player_tag, seen_at, *, now=None):
        now = utc(now or datetime.now(timezone.utc))
        seen_at = utc(seen_at)
        if seen_at > now:
            return False
        # One-time, idempotent and conditional: never replace our own observation
        # or another successful seed, including a concurrent official update.
        result = await self.collection.update_one(
            {'_id': tag(player_tag), 'last_seen_at': {'$exists': False}},
            {'$set': {'last_seen_at': seen_at, 'last_seen_source': 'clashperk_seed'}, '$inc': {'revision': 1}})
        return bool(result.modified_count)

    async def known_members(self, clan_tag):
        with pymongo.timeout(30):
            rows = await self.collection.find({'current_clan_tag': tag(clan_tag), 'left_at': None},
                                              {'tag': 1, 'current_clan_tag': 1}).to_list(length=None)
        return {row.get('tag', row['_id']): tag(clan_tag) for row in rows}

    async def reconcile_membership(self, members: dict[str, str], *, now=None, paused_clan_tags=()):
        """Reconcile a complete sweep; cache every observation, persist daily or on
        membership/raid-boundary changes. Partial sweeps must not call this method.
        """
        now = utc(now or datetime.now(timezone.utc))
        members = {tag(player): tag(clan) for player, clan in members.items()}
        paused = set(paused_clan_tags)
        ended = latest_raid_end(now)
        upcoming = (ended + timedelta(days=7)).isoformat()
        seen = {}
        for row in await self.all_players(view='membership'):
            key = row["_id"]
            # Leaving a paused clan out of the sweep does not imply departure.
            # Do not advance membership timestamps or synthesize raid observations.
            if key not in members and row.get("current_clan_tag") in paused:
                continue
            for attempt in range(2):
                if key in members:
                    previous = self._roster_seen.get(key)
                    if (
                        previous is None
                        and row.get("last_roster_at")
                        and not row.get("left_at")
                    ):
                        previous = (
                            utc(row["last_roster_at"]),
                            row.get("current_clan_tag"),
                        )
                    since = (
                        (row.get("family_since") or row.get("updated_at") or now)
                        if not row.get("left_at")
                        else now
                    )
                    evidence = set(row.get("raid_membership_ends", []))
                    if (
                        previous
                        and previous[0] <= ended <= now
                        and now - previous[0] <= timedelta(minutes=90)
                        # Keep the first reconciliation conservative for raid
                        # evidence even when initializing family_since from an
                        # existing successful player observation.
                        and utc(row.get("family_since") or now) <= ended
                        and not row.get("left_at")
                    ):
                        evidence.add(ended.isoformat())
                    histories = {
                        item["weekend_id"]: set(item["clan_tags"])
                        for item in row.get("raid_clan_history", [])
                    }
                    histories.setdefault(upcoming, set()).add(members[key])
                    # Include the last observed clan when a move brackets the end.
                    if ended.isoformat() in evidence and previous and previous[1]:
                        histories.setdefault(ended.isoformat(), set()).update(
                            (previous[1], members[key])
                        )
                    history = [
                        {"weekend_id": end, "clan_tags": sorted(histories[end])}
                        for end in sorted(histories)[-9:]
                    ]
                    fields = {
                        "current_clan_tag": members[key],
                        "left_at": None,
                        "family_since": since,
                        "raid_membership_ends": sorted(evidence)[-8:],
                        "raid_clan_history": history,
                    }
                    daily = (
                        not row.get("last_roster_at")
                        or utc(row["last_roster_at"]).date() != now.date()
                    )
                    changed = any(
                        row.get(field) != value for field, value in fields.items()
                    )
                    if daily or changed:
                        fields.update(
                            # capture_raids also reads this bracket. The first
                            # initialized membership starts a new roster bracket.
                            previous_roster_at=(
                                (previous[0] if previous else row.get("last_roster_at"))
                                if row.get("family_since") else None
                            ),
                            last_roster_at=now,
                        )
                    seen[key] = (now, members[key])
                else:
                    fields = {
                        "current_clan_tag": None,
                        "left_at": row.get("left_at") or now,
                        "previous_roster_at": None,
                        "last_roster_at": None,
                    }
                if all(row.get(field) == value for field, value in fields.items()):
                    break
                result = await self.collection.update_one(
                    {"_id": key, "revision": row["revision"]},
                    {"$set": fields, "$inc": {"revision": 1}},
                )
                if result.matched_count:
                    break
                if attempt == 0:
                    fresh = await self.get(key, view='membership')
                    if fresh is None:
                        break
                    row = fresh
                else:
                    log.warning(
                        "Player activity membership CAS conflict after retry: %s", key
                    )
        self._roster_seen = seen

    async def record_weekend(self, player_tag, weekend_id, attacks, *, observed_member):
        return await self.merge_raid_observations(player_tag, {weekend_id: (attacks, observed_member)}, [])

    async def merge_raid_observations(self, player_tag, observations, checked, reviewed=()):
        for attacks, observed in observations.values():
            if type(attacks) is not int or attacks < 0:
                raise ValueError('Raid attacks must be a non-negative integer')
        for _ in range(5):
            row = await self.get(player_tag, view='raid_merge')
            if row is None:
                return False
            weekends = {item['weekend_id']: item for item in row.get('raid_weekends', [])}
            for weekend, (attacks, observed) in observations.items():
                if not attacks and not observed:
                    continue
                count = max(attacks, weekends.get(weekend, {}).get('attacks', 0))
                weekends[weekend] = {'weekend_id': weekend, 'attacked': count > 0, 'attacks': count}
            recent = [weekends[key] for key in sorted(weekends)[-8:]]
            checked_ids = sorted(set(row.get('raid_checked_weekends', [])) | set(checked))[-8:]
            reviewed_ids = sorted(set(row.get('raid_logs_reviewed', [])) | set(reviewed))[-8:]
            if (recent == row.get('raid_weekends', []) and checked_ids == row.get('raid_checked_weekends', [])
                    and reviewed_ids == row.get('raid_logs_reviewed', [])):
                return False
            result = await self.collection.update_one(
                {'_id': row['_id'], 'revision': row['revision']},
                {'$set': {'raid_weekends': recent, 'raid_checked_weekends': checked_ids, 'raid_logs_reviewed': reviewed_ids}, '$inc': {'revision': 1}})
            if result.matched_count:
                return True
        raise RuntimeError('Raid activity changed concurrently')

    async def save_recent_wars(
        self, player_tag, observations, *, version, now=None
    ):
        from utils.player_activity_history import recent_wars

        now = utc(now or datetime.now(timezone.utc))
        for _ in range(5):
            row = await self.get(player_tag, view='war_merge')
            if row is None:
                return False  # No extra document solely for historical data.
            fields = {
                "recent_wars": recent_wars(row.get("recent_wars", []), observations),
            }
            if (
                recent_wars([], row.get("recent_wars", [])) == fields["recent_wars"]
                and row.get("recent_wars_version") == version
            ):
                return False
            fields["recent_wars_backfilled_at"] = now
            fields["recent_wars_version"] = version
            result = await self.collection.update_one(
                {"_id": row["_id"], "revision": row["revision"]},
                {"$set": fields, "$unset": {"recent_wars_complete": ""}, "$inc": {"revision": 1}},
            )
            if result.matched_count:
                return True
        raise RuntimeError("Player war history changed concurrently")

    async def history_clans(self):
        with pymongo.timeout(30):
            return await self.collection.find({"kind": "history_clan"}).to_list(length=None)

    async def history_clan(self, clan_tag):
        return await self.collection.find_one({'_id': 'history-clan:' + tag(clan_tag)})

    @staticmethod
    def history_fallback_key(identity, version):
        return sha256(f'{version}:{identity}'.encode()).hexdigest()

    async def prune_history_fallbacks(self, clan_tag, version, *, now):
        from utils.strike_store import stamp
        row = await self.history_clan(clan_tag)
        if row is None:
            return
        expired = { 'fallback_receipts.' + key: ''
                    for key, receipt in row.get('fallback_receipts', {}).items()
                    if receipt.get('version', 0) < version
                    or (receipt.get('version') == version
                        and stamp(receipt['end_time']) < now - timedelta(days=60))}
        if expired:
            await self.collection.update_one(
                {'_id': row['_id'], 'revision': row.get('revision', 0)},
                {'$unset': expired, '$inc': {'revision': 1}})

    async def ensure_history_clan(self, clan_tag):
        clan = tag(clan_tag)
        try:
            await self.collection.update_one(
                {'_id': 'history-clan:' + clan}, {'$setOnInsert': {
                    'kind': 'history_clan', 'clan_tag': clan, 'revision': 0}}, upsert=True)
        except DuplicateKeyError:
            pass  # A concurrent creator owns the same deterministic document.
        return await self.history_clan(clan)

    async def claim_history_fallback(self, clan_tag, identity, version, *, ended, now):
        """Consume once before network I/O; an interrupted claim is not retried."""
        clan = tag(clan_tag)
        document = 'history-clan:' + clan
        await self.ensure_history_clan(clan)
        key = self.history_fallback_key(identity, version)
        field = 'fallback_receipts.' + key
        result = await self.collection.update_one(
            {'_id': document, field: {'$exists': False}},
            {'$set': {field: {'status': 'pending', 'version': version,
                              'end_time': ended, 'attempted_at': now}},
             '$inc': {'revision': 1}})
        return key, bool(result.matched_count)

    async def finish_history_fallback(self, clan_tag, key, war):
        field = 'fallback_receipts.' + key
        await self.collection.update_one(
            {'_id': 'history-clan:' + tag(clan_tag), field + '.status': 'pending'},
            {'$set': {field + '.status': 'complete' if war else 'unusable',
                      field + '.war': war}, '$inc': {'revision': 1}})

    async def save_history_clan(self, clan_tag, fields, *, now=None, expected_revision=None):
        """One bounded cache/receipt per clan, in this feature's existing collection."""
        now = utc(now or datetime.now(timezone.utc))
        clan = tag(clan_tag)
        if len(fields.get("wars", [])) > 60:
            raise ValueError("Clan history cache exceeds60 wars")
        query = {"_id": "history-clan:" + clan}
        if expected_revision == -1:
            query['revision'] = {'$exists': False}
        elif expected_revision is not None:
            query['revision'] = expected_revision
        try:
            result = await self.collection.update_one(
                query,
                {
                    "$set": {
                        **fields,
                        "kind": "history_clan",
                        "clan_tag": clan,
                        "history_checked_at": now,
                    },
                    "$unset": {"left_at": "", "status": "", "next_retry_at": ""},
                    "$inc": {"revision": 1},
                },
                upsert=expected_revision in (None, -1),
            )
        except DuplicateKeyError:
            if expected_revision is None:
                raise
            return False
        return bool(result.matched_count or getattr(result, "upserted_id", None))

    async def retire_history_clans(self, active, *, now=None):
        """Mark retired caches; the departed-player TTL excludes these rows."""
        now = utc(now or datetime.now(timezone.utc))
        for row in await self.history_clans():
            if row["clan_tag"] not in active and not row.get("left_at"):
                await self.collection.update_one(
                    {"_id": row["_id"]}, {"$set": {"left_at": now}}
                )

    async def history_report(self):
        """Page needs only clan tags with failed reads, never cached lineups."""
        rows = await self.collection.find(
            {"kind": "history_clan", "failed_attempts": {"$gt": 0}},
            {"_id": 0, "clan_tag": 1},
        ).to_list(length=None)
        return [row["clan_tag"] for row in rows]
