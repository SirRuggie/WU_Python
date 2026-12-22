"""Permanent, account-scoped CWL declaration misses and removal revisions."""
import re
from datetime import datetime, timezone

SCHEMA = '''
CREATE TABLE IF NOT EXISTS cwl_declaration_misses (
 cycle TEXT NOT NULL, season_id INTEGER NOT NULL REFERENCES seasons(id),
 player_tag TEXT NOT NULL, player_name TEXT NOT NULL, pool TEXT NOT NULL,
 assigned_clan_tag TEXT NOT NULL, assigned_clan_name TEXT NOT NULL,
 recorded_at TEXT NOT NULL, removed_at TEXT, removed_by TEXT, remove_reason TEXT,
 revision INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(cycle,player_tag)
);
'''


class DeclarationConflict(ValueError):
    pass


def cycle_value(value):
    if not isinstance(value, str) or not re.fullmatch(r'20\d\d-(0[1-9]|1[0-2])', value):
        raise ValueError('Select a valid CWL month.')
    return value


class DeclarationMissStore:
    def __init__(self, db):
        self.db = db

    def record(self, season_id, cycle, identity, recorded_at):
        """Caller supplies confirmed final evidence inside its capture transaction."""
        cycle_value(cycle)
        if identity.get('pool') not in ('main', 'lazy') or not identity.get('assigned_clan_tag'):
            return False
        return bool(self.db.execute(
            'INSERT INTO cwl_declaration_misses(cycle,season_id,player_tag,player_name,pool,'
            'assigned_clan_tag,assigned_clan_name,recorded_at) VALUES (?,?,?,?,?,?,?,?) '
            'ON CONFLICT(cycle,player_tag) DO NOTHING',
            (cycle, season_id, identity['tag'], identity.get('player_name') or identity['tag'],
             identity['pool'], identity['assigned_clan_tag'], identity.get('assigned_clan_name') or '', recorded_at),
        ).rowcount)

    def summaries(self, tags, *, before_cycle=None, history=False):
        tags = sorted(set(tags))
        if before_cycle is not None:
            cycle_value(before_cycle)
        result = {tag: {'count': 0, 'months': [], 'items': []} for tag in tags}
        if not tags:
            return result
        query = 'SELECT * FROM cwl_declaration_misses WHERE player_tag IN (' + ','.join('?' for _ in tags) + ')'
        params = list(tags)
        if before_cycle is not None:
            query += ' AND cycle<?'
            params.append(before_cycle)
        if not history:
            query += ' AND removed_at IS NULL'
        for row in self.db.execute(query + ' ORDER BY cycle DESC', params):
            item = {key: row[key] for key in ('cycle', 'revision', 'recorded_at', 'removed_at', 'remove_reason')}
            summary = result[row['player_tag']]
            summary['items'].append(item)
            if row['removed_at'] is None:
                summary['count'] += 1
                summary['months'].append(row['cycle'])
        return result

    def remove(self, cycle, tag, revision, reason, actor):
        cycle_value(cycle)
        if type(revision) is not int or revision < 1:
            raise ValueError('Refresh this declaration record before removing it.')
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise ValueError('Enter a reason of 500 characters or fewer.')
        updated = self.db.execute(
            'UPDATE cwl_declaration_misses SET removed_at=?,removed_by=?,remove_reason=?,revision=revision+1 '
            'WHERE cycle=? AND player_tag=? AND revision=? AND removed_at IS NULL',
            (datetime.now(timezone.utc).isoformat(), str(actor), reason.strip(), cycle, tag, revision),
        ).rowcount
        if not updated:
            raise DeclarationConflict('This declaration record changed. Refresh and try again.')
