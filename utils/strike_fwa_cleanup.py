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
    plan['plan_hash'] = digest(plan)
    plan['generated_at'] = now
    return plan


def validate_plan(plan):
    body = {key: value for key, value in plan.items() if key not in ('plan_hash', 'generated_at')}
    if plan.get('cleanup') != CLEANUP or digest(body) != plan.get('plan_hash'):
        raise ValueError('Invalid dry-run plan receipt')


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
