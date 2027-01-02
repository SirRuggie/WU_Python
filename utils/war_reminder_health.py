"""Interpret persisted checks conservatively for the family reminder overview."""
from datetime import datetime, timezone

STALE_SECONDS = 180


def timestamp(value):
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def settings_identity(updated_at, version):
    """Identity of an actually scanned settings row at BSON date precision."""
    updated = timestamp(updated_at)
    if updated is not None:
        updated = updated.replace(microsecond=updated.microsecond // 1000 * 1000)
    return updated, version if isinstance(version, int) and not isinstance(version, bool) else None


def checked_settings(config, status):
    return ('settings_updated_at' in status and 'settings_version' in status
            and settings_identity(config.get('updated_at'), config.get('version'))
            == settings_identity(status['settings_updated_at'], status['settings_version']))


def health(config, status, delivery, now):
    if not config:
        return 'not_configured', 'Not configured', 'Select a channel.'
    if not config.get('enabled'):
        return 'off', 'Off', 'Automatic reminders are disabled.'
    if not config.get('channel_id'):
        return 'attention', 'Channel needed', 'Select a reminder channel.'
    if delivery and delivery.get('status') in ('uncertain', 'sending', 'failed'):
        return 'attention', 'Check delivery', 'The last scheduled delivery was not confirmed. Check the channel before taking action.'
    status = status or {}
    checked = timestamp(status.get('checked_at'))
    updated = settings_identity(config.get('updated_at'), config.get('version'))[0]
    # A check from before the settings changed does not verify the new settings.
    if checked is None or not checked_settings(config, status) or (updated and checked < updated):
        if updated and 0 <= (now-updated).total_seconds() <= STALE_SECONDS:
            return 'pending', 'Awaiting check', 'Waiting for the first check of these settings.'
        return 'attention', 'No recent check', 'No check has confirmed the current settings. Check bot availability.'
    age = (now-checked).total_seconds()
    if age > STALE_SECONDS or age < -60:
        return 'attention', 'Check overdue', 'The latest check is out of date. Check bot availability.'
    if status.get('error') == 'Maintenance':
        detail = 'Reminders continue when it ends.'
        if status.get('detail') == 'Clash maintenance. Times in this period are not sent later.':
            detail = status['detail']
        return 'maintenance', 'Clash maintenance', detail
    if status.get('error'):
        return 'attention', 'Check failed', status.get('detail') or 'Could not check or deliver reminders.'
    return 'tracking', 'Monitoring', status.get('detail') or 'Monitoring this clan.'
