"""Immutable receipts for confirmed staff war-plan posts; never sends messages."""
from datetime import datetime, timezone

import pymongo
from pymongo.errors import DuplicateKeyError

from utils.clash_tags import normalize

OUTCOMES = frozenset({'win', 'lose', 'blacklisted', 'mismatch'})


def instant(value):
    """CoC timestamps and Mongo datetimes are UTC when their tzinfo is absent."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime):
        raise ValueError('Missing war timestamp')
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def clan_tag(value):
    if not isinstance(value, str) or not value.strip('# '):
        raise ValueError('Missing clan identity')
    # Preserve existing after-hash whitespace; formatting must not widen validation.
    return normalize('#' + value.strip().lstrip('#'))


def _preparation_matches(row, preparation):
    try:
        return instant(row.get('preparation_start')) == preparation
    except (TypeError, ValueError):
        return False


async def capture_binding(client, clan, opponent_name):
    """Read before posting; retain binding failures for neutral FWA war handling."""
    result = {'clan_tag': clan_tag(clan), 'bound': False, 'binding_reason': 'War plan check failed'}
    try:
        war = await client.get_clan_war(result['clan_tag'])
        if war.state not in ('preparation', 'inWar'):
            return {**result, 'binding_reason': 'No active war at posting'}
        actual_clan = getattr(getattr(war, 'clan', None), 'tag', result['clan_tag'])
        if clan_tag(actual_clan) != result['clan_tag']:
            return {**result, 'binding_reason': 'War plan unclear'}
        result.update(opponent_tag=clan_tag(war.opponent.tag), opponent_name=war.opponent.name,
                      preparation_start=instant(war.preparation_start_time.time),
                      war_end=instant(war.end_time.time))
        # A rep can type the next opponent while the old war is still running.
        supplied = ' '.join(opponent_name.split()).casefold()
        actual = ' '.join(str(war.opponent.name).split()).casefold()
        matches = (clan_tag(supplied) == result['opponent_tag']
                   if supplied.startswith('#') else supplied == actual)
        if not matches:
            return {**result, 'binding_reason': 'War plan unclear'}
        if result['preparation_start'] >= result['war_end']:
            return {**result, 'binding_reason': 'War plan unclear'}
        return {**result, 'bound': True, 'binding_reason': None}
    except Exception:
        return result


class WarPlanStore:
    def __init__(self, mongo):
        self.collection = mongo.fwa_war_plans

    async def latest(self, guild_id, binding):
        """Newest confirmed receipt for this exact current clan/war binding."""
        if not binding.get('bound'):
            return None
        preparation = instant(binding['preparation_start'])
        rows = await self.collection.find({'guild_id': int(guild_id),
            'clan_tag': clan_tag(binding['clan_tag'])}).to_list(length=None)
        rows = [r for r in rows if r.get('bound')
                and r.get('opponent_tag') == binding['opponent_tag']
                and _preparation_matches(r, preparation)]
        return max(rows, key=lambda r: (instant(r['posted_at']), int(r['message_id']))) if rows else None

    async def record(self, *, guild_id, message_id, channel_id, actor_id, outcome, binding, posted_at,
                     actor_name=None, automatic=False):
        if outcome not in OUTCOMES:
            raise ValueError('Unknown war outcome')
        row = {**binding, '_id': f'{int(guild_id)}:{int(message_id)}',
               'guild_id': int(guild_id), 'message_id': int(message_id),
               'channel_id': int(channel_id), 'actor_id': int(actor_id),
               'outcome': outcome, 'posted_at': instant(posted_at)}
        if actor_name is not None:
            row.update(actor_name=actor_name, automatic=bool(automatic))
        with pymongo.timeout(30):
            await self.collection.create_index([('guild_id', 1), ('clan_tag', 1), ('war_end', 1)])
        try:
            await self.collection.insert_one(row)
        except DuplicateKeyError:
            existing = await self.collection.find_one({'_id': row['_id']})
            if any(
                instant(existing.get(key)) != val
                if isinstance(val, datetime) else existing.get(key) != val
                for key, val in row.items()
            ):
                raise ValueError('Confirmed message already has a different receipt')

    async def outcome(self, guild_id, war, *, ignore_late=False):
        """Match the war identity; ambiguous or late plans leave FWA wars neutral.

        Exact end-time receipts take precedence over a preparation fallback.
        The historical cleanup opts into ignoring provably late posts.
        Existing intake callers keep their conservative neutral behavior.
        """
        try:
            ended = instant(war['end_time'])
            preparation = war.get('preparation_start_time')
            opponent = clan_tag(war['opponent_tag'])
            query = {'guild_id': int(guild_id), 'clan_tag': clan_tag(war['clan_tag'])}
            with pymongo.timeout(30):
                rows = await self.collection.find({**query, 'war_end': ended}).to_list(length=None)
            if preparation is not None:
                preparation = instant(preparation)
                rows = [row for row in rows
                        if row.get('opponent_tag') == opponent
                        and _preparation_matches(row, preparation)]
            moved = not rows and preparation is not None
            if moved:
                with pymongo.timeout(30):
                    candidates = await self.collection.find({
                        **query, 'opponent_tag': opponent, 'bound': True,
                    }).to_list(length=None)
                rows = [row for row in candidates if _preparation_matches(row, preparation)]
            if ignore_late:
                rows = [row for row in rows if instant(row['posted_at']) <= ended]
            if not rows:
                return None, 'War plan not found'
            if any(row.get('bound') and row.get('opponent_tag') == opponent for row in rows):
                rows = [row for row in rows if row.get('bound')]
            if any(not row.get('bound') or row.get('opponent_tag') != opponent for row in rows):
                return None, 'War plan unclear'
            if any(instant(row['posted_at']) > ended or row.get('outcome') not in OUTCOMES for row in rows):
                return None, 'War plan unclear'
            starts = {instant(row['preparation_start']) for row in rows}
            if len(starts) != 1 or any(instant(row['posted_at']) < instant(row['preparation_start']) for row in rows):
                return None, 'War plan unclear'
            rows.sort(key=lambda row: instant(row['posted_at']), reverse=True)
            latest = rows[0]
            tied = [row for row in rows if instant(row['posted_at']) == instant(latest['posted_at'])]
            if len({row['outcome'] for row in (rows if moved else tied)}) > 1:
                return None, 'War plan unclear'
            if moved:
                return latest['outcome'], 'Confirmed war plan used (end time moved)'
            reason = 'Latest confirmed war plan used' if len(rows) > 1 else 'Confirmed war plan used'
            return latest['outcome'], reason
        except Exception:
            return None, 'War plan check failed'
