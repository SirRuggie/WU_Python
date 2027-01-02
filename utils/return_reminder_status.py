"""Read-only presentation of persisted home-clan return reminder settings.

Scheduled describes configuration, not proof that the worker is healthy or that
Discord accepted a message. This module never changes scheduling or storage.
"""
from datetime import datetime, timezone
from utils.return_schedule import window_end, before_start


def _date(value):
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def return_status(current, section, *, now=None):
    now = _date(now) or datetime.now(timezone.utc)
    if not current:
        return dict(state='not_saved', label='No saved list', players=0,
                    expires_at=None, last_sent_at=None, every_minutes=None)
    reminders = current.get('reminders') or {}
    expiry = _date(current.get('expires_at'))
    started = _date(reminders.get('started_at'))
    if section == 'FWA' and window_end(reminders):
        expiry = min(expiry, window_end(reminders)) if expiry else window_end(reminders)
    if expiry and expiry <= now:
        state, label = 'expired', 'Window ended'
    elif section == 'MAIN':
        state, label = 'manual', 'Manual sends'
    elif reminders.get('enabled'):
        state, label = ('scheduled', 'Scheduled to start') if before_start(reminders, now) else ('scheduled', 'Running')
    elif started:
        state, label = 'paused', 'Paused'
    else:
        state, label = 'idle', 'Not started'
    last_run = _date(reminders.get('last_run_at'))
    last_result = reminders.get('last_result')
    last_error = reminders.get('last_error')
    last = _date(reminders.get('last_sent_at'))
    start = _date(reminders.get('schedule_start_at')) or started
    list_expiry = _date(current.get('expires_at'))
    restart_end = window_end(reminders)
    if restart_end is None or restart_end <= now:
        restart_end = list_expiry
    elif list_expiry:
        restart_end = min(restart_end, list_expiry)
    return dict(state=state, label=label, automatic_enabled=bool(reminders.get("enabled")), players=len(current.get('players') or []),
                attention=last_result == 'failed',
                future_start=bool(start and start > now),
                list_expired=bool(list_expiry and list_expiry <= now),
                start_expires_at=restart_end.isoformat() if restart_end else None,
                starts_at=start.isoformat() if start else None,
                list_expires_at=_date(current.get('expires_at')).isoformat() if _date(current.get('expires_at')) else None,
                expires_at=expiry.isoformat() if expiry else None,
                last_sent_at=last.isoformat() if last else None,
                last_run_at=last_run.isoformat() if last_run else None,
                last_result=last_result if last_result in {'sent', 'nobody_away', 'failed'} else None,
                last_error=last_error if last_error in {'Account links', 'Channel', 'Clash', 'Maintenance'} else None,
                every_minutes=(reminders.get('every_minutes') or 60) if section == 'FWA' else None)
