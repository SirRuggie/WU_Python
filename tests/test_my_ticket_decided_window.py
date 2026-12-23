"""Member My ticket decision windows and link-only responses, fixture data only."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from extensions.commands.tickets import handlers, resolve, store
from tests import test_ticket_storage_foundation as fake
from tests.test_ticket_pilot_rollout import _pilot_context

AT = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fixture_date_comparisons(monkeypatch):
    """Extend the shared in-memory Mongo matcher with inclusive date lower bounds."""
    original = fake._condition

    def condition(values, expected):
        if isinstance(expected, dict) and '$gte' in expected:
            lower = expected['$gte']
            if not any(type(value) is type(lower) and value >= lower for value in values):
                return False
            expected = {key: value for key, value in expected.items() if key != '$gte'}
        return original(values, expected)

    monkeypatch.setattr(fake, '_condition', condition)


def ticket(status='approved', *, number=1, age=timedelta(days=2), **extra):
    row = fake._ticket(number=number, public=700 + number, staff=800 + number,
                       user=50)
    row.update(status=status, guild_id=11, created_at=AT - timedelta(days=30))
    row.update(extra)
    row["location"]["guild_id"] = row["guild_id"]
    field = {'approved': 'approved_at', 'denied': 'denied_at', 'closed': 'closed_at'}.get(status)
    if field:
        row[field] = AT - age
    return row


def visible(db, *, at=AT, limit=10):
    return asyncio.run(store.member_visible_tickets(db, user_id=50, guild_id=11, at=at, limit=limit))


@pytest.mark.parametrize(('status', 'age', 'listed'), [
    ('approved', timedelta(days=2), True),
    ('denied', timedelta(days=6, hours=23), True),
    ('denied', timedelta(days=7, hours=1), False),
    ('approved', timedelta(days=8), False),
    ('approved', timedelta(days=7), True),
    ('denied', timedelta(days=7), True),
    ('approved', timedelta(0), True),
    ('denied', timedelta(0), True),
    ('approved', timedelta(microseconds=-1), False),
    ('denied', timedelta(microseconds=-1), False),
    ('closed', timedelta(days=59), True),
    ('closed', timedelta(days=61), False),
    ('closed', timedelta(days=60), True),
    ('closed', timedelta(microseconds=-1), False),
    ('open', timedelta(days=100), True),
])
def test_query_inclusive_status_windows_without_writes(status, age, listed):
    db = fake._mongo(ticket(status, age=age))
    before = deepcopy(db.tickets.documents)
    assert bool(visible(db)) is listed
    assert db.tickets.documents == before


@pytest.mark.parametrize(('status', 'field'), [('approved', 'approved_at'), ('denied', 'denied_at')])
def test_decided_missing_decision_timestamp_excluded(status, field):
    row = ticket(status)
    del row[field]
    assert visible(fake._mongo(row)) == []


@pytest.mark.parametrize('status', ['approved', 'denied'])
def test_query_cannot_cross_guild_member_or_runtime(status):
    own = ticket(status)
    foreign = ticket(status, number=2, guild_id=77)
    other_member = ticket(status, number=3, user_id=51)
    legacy = ticket(status, number=4, runtime='legacy')
    db = fake._mongo(own, foreign, other_member, legacy)
    assert [row['_id'] for row in visible(db)] == [own['_id']]


def test_query_retains_created_date_id_order_and_ten_row_cap():
    rows = [ticket('approved', number=number) for number in range(1, 14)]
    rows[0]['created_at'] = AT
    db = fake._mongo(*rows)
    expected = [row['_id'] for row in sorted(rows, key=lambda row: (row['created_at'], row['_id']), reverse=True)]
    assert [row['_id'] for row in visible(db, limit=99)] == expected[:10]
    assert [row['_id'] for row in visible(db, limit=2)] == expected[:2]


def reply(monkeypatch, rows, *, desk=123456789012345678):
    db = fake._mongo(*rows)
    db.ticket_setup.documents['config'].update(ticket_target_guild_id=11, desk_channel_id=desk)
    access = AsyncMock(side_effect=AssertionError('decided access restore'))
    release = AsyncMock(side_effect=AssertionError('decided slot release'))
    rest = SimpleNamespace(edit_channel=AsyncMock(), add_thread_member=AsyncMock(),
                           remove_thread_member=AsyncMock())
    monkeypatch.setattr(handlers.thread_service, 'ensure_candidate_thread_access', access)
    monkeypatch.setattr(handlers, '_release_slot_for_missing_thread', release)
    monkeypatch.setattr(handlers, 'datetime', SimpleNamespace(now=lambda _zone: AT))
    edits = []
    before = deepcopy(db.tickets.documents)
    asyncio.run(handlers.handle_my_ticket(_pilot_context(edits), '',
        bot=SimpleNamespace(rest=rest), mongo=db))
    access.assert_not_awaited()
    release.assert_not_awaited()
    rest.edit_channel.assert_not_awaited()
    rest.add_thread_member.assert_not_awaited()
    rest.remove_thread_member.assert_not_awaited()
    assert db.tickets.documents == before
    return edits[-1]


@pytest.mark.parametrize('status', ['approved', 'denied'])
def test_decided_handler_uses_candidate_link_without_private_content_or_access_changes(monkeypatch, status):
    row = ticket(status, denial_type='private-denial-type', denial_reason='private-denial-reason',
                 staff_notes='private-staff-notes')
    result = reply(monkeypatch, [row])
    payload = result['components'][0].build()[0]
    assert '**Main #1**' in repr(payload)
    assert 'Open My Ticket' in repr(payload)
    assert 'https://discord.com/channels/11/701' in repr(payload)
    for hidden in ('Approved', 'Denied', 'private-denial-type', 'private-denial-reason', 'private-staff-notes', '/11/801'):
        assert hidden not in repr(payload)
    assert result['user_mentions'] is False
    assert result['role_mentions'] is False
    assert result['mentions_everyone'] is False


@pytest.mark.parametrize('status', ['approved', 'denied'])
def test_decided_missing_candidate_thread_is_skipped_without_slot_release(monkeypatch, status):
    result = reply(monkeypatch, [ticket(status, thread_missing={'thread_role': 'candidate'})])
    assert result['content'] == 'You have no ticket available. For help, go to <#123456789012345678> and select **Contact staff**.'


@pytest.mark.parametrize('desk', [None, 0, '0'])
def test_empty_reply_missing_or_zero_desk_keeps_exact_fallback(monkeypatch, desk):
    assert reply(monkeypatch, [], desk=desk)['content'] == 'You have no ticket available. Select a ticket type to start one.'


def test_empty_reply_links_configured_help_desk(monkeypatch):
    assert reply(monkeypatch, [])['content'] == 'You have no ticket available. For help, go to <#123456789012345678> and select **Contact staff**.'


def test_overturned_approval_window_uses_new_denial_timestamp(monkeypatch):
    original = ticket('approved', age=timedelta(days=20))
    original.update(rev=4, approved_by=40,
                    resolution_effects={'marker': 'prior', 'complete': True})
    db = fake._mongo(original)
    monkeypatch.setattr(store, 'utcnow', lambda: AT)
    result = asyncio.run(store.transition(db, original['_id'], to_status='denied',
        actor_id=60, actor_name='Lead', expect='approved', expected_rev=4,
        overrides={'status': 'approved', 'rev': 4, 'by': 40, 'at': original['approved_at']},
        extra={'denial_type': 'custom', 'denial_reason': 'fixture appeal'},
        effect_kind=resolve.KIND_DENY_CUSTOM, prior_effect_marker='prior'))
    assert result.won and result.doc['denied_at'] == AT
    assert 'approved_at' not in result.doc
    assert [row['_id'] for row in visible(db, at=AT + timedelta(days=7))] == [original['_id']]
    assert visible(db, at=AT + timedelta(days=7, microseconds=1)) == []
