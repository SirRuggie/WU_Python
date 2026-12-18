"""Pure, reviewable plan and receipt format for the December 2026 FWA cleanup."""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib

from bson import json_util

CLEANUP = 'fwa-non-win-2026-12'
ACTOR = -369
REASON = 'Rule update: FWA strikes only for win-plan wars (Dec 2026)'
CUTOFF = datetime(2026, 12, 14, 19, 3, tzinfo=timezone.utc)
FIELDS = ('revoked_at', 'revoked_by', 'revoke_reason', 'revocation_version',
          'revocation_started_at', 'revocation_recorded_at', 'rule_cleanup',
          'war_plan_outcome', 'rule_cleanup_plan', 'rule_cleanup_receipt')


def digest(value):
    return hashlib.sha256(json_util.dumps(value, sort_keys=True,
        json_options=json_util.CANONICAL_JSON_OPTIONS).encode()).hexdigest()


def rows_hash(rows):
    return digest(sorted(rows, key=lambda row: str(row['_id'])))


def active(row, now):
    from utils.strike_store import stamp
    try:
        return row.get('kind') == 'strike' and not row.get('revoked_at') and stamp(row['expires_at']) > now
    except (ValueError, TypeError, KeyError):
        return False


def creation_time(row):
    """Insertion metadata, never the war-end/occurred_at timestamp."""
    from utils.strike_store import stamp
    values = [stamp(row[key]) for key in ('recording_started_at', 'recorded_at', 'created_at', 'inserted_at', 'imported_at')
              if row.get(key) is not None]
    return max(values) if values else None


def make_plan(rows, selected, skipped, *, created_after, limits, now, target):
    selected = sorted(selected, key=lambda item: str(item['before']['_id']))
    ids = [item['before']['_id'] for item in selected]
    selected_ids = set(ids)
    before = Counter((row['guild_id'], row['player_tag']) for row in rows if active(row, now))
    after = before.copy()
    groups = defaultdict(lambda: {'wars': set(), 'rows': 0, 'accounts': set()})
    for item in selected:
        row, outcome = item['before'], item['outcome']
        account = (row['guild_id'], row['player_tag'])
        after[account] -= 1
        group = groups[(row['guild_id'], row['clan_tag'], outcome)]
        group['wars'].add(row['war_key'])
        group['rows'] += 1
        group['accounts'].add(account)
    accounts = [{'guild_id': guild, 'player_tag': player, 'before': count, 'after': after[(guild, player)], 'limit': limits[guild]}
                for (guild, player), count in sorted(before.items(), key=lambda item: (-item[1], item[0]))]
    plan = {'cleanup': CLEANUP, 'target': target, 'cutoff': CUTOFF, 'selected': [
                {'row_id': item['before']['_id'], 'before_hash': digest(item['before']),
                 'outcome': item['outcome'], 'plan_reason': item['plan_reason']} for item in selected],
            'row_ids': ids, 'row_ids_hash': digest(ids), 'skipped_wars': skipped,
            'strike_limits': {str(key): value for key, value in sorted(limits.items())},
            'created_after_rule_change': {'count': len(created_after), 'rows': created_after},
            'unrelated_hash': rows_hash([row for row in rows if row['_id'] not in selected_ids]),
            'groups': [{'guild_id': guild, 'clan_tag': clan, 'outcome': outcome,
                        'wars': len(group['wars']), 'rows': group['rows'], 'accounts': len(group['accounts'])}
                       for (guild, clan, outcome), group in sorted(groups.items())],
            'below_limit': [row for row in accounts if row['before'] >= row['limit'] > row['after']],
            'to_zero': [row for row in accounts if row['before'] > 0 and row['after'] == 0],
            'top_20_before': accounts[:20],
            'top_20_after': sorted(accounts, key=lambda row: (-row['after'], row['guild_id'], row['player_tag']))[:20]}
    # Reports can be regenerated later without their wall-clock timestamps changing the plan.
    plan['plan_hash'] = write_hash(plan)
    plan['generated_at'] = now
    return plan


def write_hash(plan):
    return digest({key: plan[key] for key in ('cleanup', 'cutoff', 'target', 'selected')})


def validate_plan(plan):
    """Validate safety inputs even though informational report sections are unhashed."""
    import re
    from utils.strike_store import stamp
    try:
        selected = plan['selected']
        if not isinstance(selected, list) or not isinstance(plan['target'], dict):
            raise ValueError
        ids = []
        for item in selected:
            if (set(item) != {'row_id', 'before_hash', 'outcome', 'plan_reason'}
                    or not isinstance(item['row_id'], str) or not item['row_id']
                    or not re.fullmatch(r'[0-9a-f]{64}', item['before_hash'])
                    or item['outcome'] not in ('lose', 'no_plan', 'blacklisted', 'mismatch')
                    or not isinstance(item['plan_reason'], str) or not item['plan_reason']):
                raise ValueError
            ids.append(item['row_id'])
        if (ids != sorted(set(ids)) or plan['row_ids'] != ids or plan['row_ids_hash'] != digest(ids)
                or plan['cleanup'] != CLEANUP or stamp(plan['cutoff']) != CUTOFF
                or write_hash(plan) != plan['plan_hash']):
            raise ValueError
        stamp(plan['generated_at'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('Invalid dry-run plan receipt') from None


def validate_review(plan, review):
    """A storage-produced reconciliation partitions the original plan exactly."""
    validate_plan(plan)
    try:
        checked = review['applicable']
        original = {item['row_id']: item for item in plan['selected']}
        ids = [item['row_id'] for item in checked]
        partition = ids + review['expired_since_plan'] + review['revoked_since_plan']
        if (review['status'] != 'ready' or review['plan_hash'] != plan['plan_hash']
                or any(item != original.get(item['row_id']) for item in checked)
                or len(partition) != len(set(partition)) or set(partition) != set(original)):
            raise ValueError
        return checked
    except (KeyError, TypeError, ValueError):
        raise ValueError('Invalid reconciled cleanup selection') from None


def external_revocation_matches(row, item):
    """Recognize only ordinary staff-revoke fields over the original document.

    An overwritten preexisting revocation metadata value cannot be recovered
    from a digest. Such unusual rows require a fresh reviewed plan, not a guess.
    """
    fields = ('revoked_at', 'revoked_by', 'revoke_reason', 'revocation_version',
              'revocation_started_at', 'revocation_recorded_at')
    if any(key in row for key in ('rule_cleanup', 'rule_cleanup_plan', 'rule_cleanup_receipt')):
        return False
    try:
        from utils.strike_store import stamp
        if (not isinstance(row['revoked_at'], datetime)
                or not isinstance(row['revocation_started_at'], datetime)
                or not isinstance(row['revoked_by'], int) or isinstance(row['revoked_by'], bool)
                or row['revoked_by'] <= 0 or row['revocation_version'] != 1
                or isinstance(row['revocation_version'], bool)
                or not isinstance(row['revoke_reason'], str) or not 1 <= len(row['revoke_reason']) <= 500):
            return False
        if (row['revocation_recorded_at'] is not None
                and (not isinstance(row['revocation_recorded_at'], datetime)
                     or stamp(row['revocation_recorded_at']) < stamp(row['revocation_started_at']))):
            return False
        if stamp(row['revoked_at']) != stamp(row['revocation_started_at']):
            return False
        return digest({key: value for key, value in row.items() if key not in fields}) == item['before_hash']
    except (KeyError, TypeError, ValueError):
        return False


def reconcile_plan(plan, fresh, rows, *, now):
    """Only disappearance by expiry or external revocation can shrink the writes."""
    from utils.strike_store import stamp
    validate_plan(plan)
    validate_plan(fresh)
    original = {item['row_id']: item for item in plan['selected']}
    current = {item['row_id']: item for item in fresh['selected']}
    blocked = {'status': 'blocked', 'reason': 'Stale plan; no writes', 'changed_ids': [],
               'remaining_ids': plan['row_ids']}
    if (fresh['target'] != plan['target'] or set(current) - set(original)
            or any(item != original[row_id] for row_id, item in current.items())):
        return blocked
    by_id = {row['_id']: row for row in rows}
    if any(row_id not in by_id or digest(by_id[row_id]) != item['before_hash']
           for row_id, item in current.items()):
        return blocked
    expired, revoked = [], []
    for row_id in original.keys() - current.keys():
        row = by_id.get(row_id)
        if row is None or any(key in row for key in ('rule_cleanup', 'rule_cleanup_plan', 'rule_cleanup_receipt')):
            return blocked
        if row.get('revoked_at'):
            if not external_revocation_matches(row, original[row_id]):
                return blocked
            revoked.append(row_id)
            continue
        try:
            if stamp(row['expires_at']) <= now and digest(row) == original[row_id]['before_hash']:
                expired.append(row_id)
                continue
        except (KeyError, TypeError, ValueError):
            pass
        return blocked
    # Other completed/partial plans are evidence requiring review, never our writes.
    outside = [row['_id'] for row in rows if 'rule_cleanup' in row
               and row['_id'] not in original]
    if outside and current:
        return {**blocked, 'reason': 'Cleanup marker outside reviewed plan',
                'outside_plan_cleanup_ids': sorted(outside)}
    return {'status': 'ready', 'plan_hash': plan['plan_hash'],
            'applicable': [item for item in plan['selected'] if item['row_id'] in current],
            'expired_since_plan': sorted(expired), 'revoked_since_plan': sorted(revoked)}


def revoked_row(item, plan_hash, now, recorded_at=None):
    row = deepcopy(item['before'])
    row.update(revoked_at=now, revoked_by=ACTOR, revoke_reason=REASON,
               revocation_version=1, revocation_started_at=now, revocation_recorded_at=recorded_at,
               rule_cleanup=CLEANUP, war_plan_outcome=item['outcome'], rule_cleanup_plan=plan_hash,
               rule_cleanup_receipt={'before_hash': digest(item['before']),
                   'previous': {key: deepcopy(item['before'][key]) for key in FIELDS if key in item['before']},
                   'applied_at': now, 'recorded_at': recorded_at, 'outcome': item['outcome']})
    return row


def markdown(report):
    return '# FWA non-win strike cleanup\n\n```json\n' + json_util.dumps(report, indent=2) + '\n```\n'
