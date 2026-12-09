"""Revision checks shared by the two per-clan automation storage owners."""
from datetime import datetime, timezone
from pymongo.errors import DuplicateKeyError


class SettingsConflict(Exception):
    """A per-clan automation setting changed concurrently."""


def settings(row=None):
    enabled = (row or {}).get('enabled', True)
    if type(enabled) is not bool:
        raise ValueError('Saved automation setting is unavailable.')
    return {'enabled': enabled}


def revision(row=None):
    version = (row or {}).get('version', 0)
    if type(version) is not int or version < 0:
        raise ValueError('Saved automation revision is unavailable.')
    return str(version)


def validate(values):
    if not isinstance(values, dict) or set(values) != {'enabled'} or type(values['enabled']) is not bool:
        raise ValueError('Select whether this clan log is on.')
    return dict(values)


async def save(collection, clan_tag, before, values, actor, *, db, history_context, action):
    """Keep a before-image before CAS and confirm only an acknowledged change."""
    from utils.clan_dashboard_history import audit, abandon_change, finish_change
    values = validate(values)
    previous = settings(before)
    version = int(revision(before))
    row, identity = history_context
    event = await audit(db, identity, action, {**row, action + '_settings': previous})
    query = {'_id': clan_tag, 'version': before['version'] if before and 'version' in before else {'$exists': False}}
    try:
        result = await collection.update_one(query, {'$set': {
            **values, 'version': version + 1, 'updated_by': actor,
            'updated_at': datetime.now(timezone.utc),
        }}, upsert=before is None)
        if not result.matched_count and getattr(result, 'upserted_id', None) is None:
            raise SettingsConflict
    except Exception as exc:
        await abandon_change(db, event)
        if isinstance(exc, DuplicateKeyError):
            raise SettingsConflict from exc
        raise
    await finish_change(db, event, previous, values,
                        names={'enabled': {'before': 'On' if previous['enabled'] else 'Off',
                                           'after': 'On' if values['enabled'] else 'Off'}})
    return {**values, 'version': version + 1}
