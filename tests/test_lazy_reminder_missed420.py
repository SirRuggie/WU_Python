"""Read-only active missed-reminder selection over synthetic receipt rows."""

import asyncio
from datetime import datetime, timedelta, timezone
import re
from types import SimpleNamespace

import pytest

from utils.lazy_cwl_reminder_store import LazyCwlReminderStore, occurrence_key
from utils.war_reminder_store import occurrence_key as own_occurrence_key

NOW = datetime(2027, 1, 2, 18, tzinfo=timezone.utc)
START = NOW - timedelta(hours=12)
END = NOW + timedelta(hours=12)
TAG = '#P2Y'
STATE = {'war_start': START, 'war_end': END}


class Receipts:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def find(self, query, projection):
        self.queries.append((query, projection))
        self.selected = [row for row in self.rows if self.matches(row, query)]
        return self

    @classmethod
    def matches(cls, row, candidate):
        for key, rule in candidate.items():
            value = row.get(key)
            if key == '$or':
                if not any(cls.matches(row, branch) for branch in rule):
                    return False
            elif isinstance(rule, dict):
                for operator, expected in rule.items():
                    if operator == '$regex':
                        if not isinstance(value, str) or not re.search(expected, value):
                            return False
                    elif operator == '$exists':
                        if (key in row) != expected:
                            return False
                    elif operator == '$gt':
                        if value is None or value <= expected:
                            return False
                    elif operator == '$lte':
                        if value is None or value > expected:
                            return False
                    else:
                        raise AssertionError('Unsupported fixture query operator')
            elif value != rule:
                return False
        return True

    def sort(self, key, direction):
        self.selected.sort(key=lambda row: row[key], reverse=direction == -1)
        return self

    def limit(self, count):
        self.selected = self.selected[:count]
        return self

    async def to_list(self, length):
        return [{key: value for key, value in row.items() if key != '_id'}
                for row in self.selected[:length]]


def receipt(status, age, *, tag=TAG, start=START, test=False, event='60'):
    return {'_id': occurrence_key(tag, start, event), 'clan_tag': tag,
            'status': status, 'at': NOW - timedelta(minutes=age), 'test': test,
            'event': event, 'detail': 'Not running'}


def store(rows, ordinary_rows=()):
    value = LazyCwlReminderStore.__new__(LazyCwlReminderStore)
    value.deliveries = Receipts(rows)
    value.ordinary_receipts = Receipts(list(ordinary_rows))
    database = SimpleNamespace(get_collection=lambda name, **options: value.ordinary_receipts)
    value.db = SimpleNamespace(bot_config=SimpleNamespace(database=database))
    return value


@pytest.mark.parametrize('newer_status', ['failed', 'sending', 'uncertain', 'skipped'])
def test_miss_stays_visible_after_newer_unsuccessful_occurrence(newer_status):
    value = store([receipt('missed', 10), receipt(newer_status, 1, event='30')])
    result = asyncio.run(value.active_missed_delivery(TAG, STATE, NOW))
    assert result['status'] == 'missed' and result['event'] == '60'
    query, projection = value.deliveries.queries[-1]
    assert query['test'] is False and projection == {'_id': 0}


def test_later_success_for_same_clan_and_war_clears_miss():
    value = store([receipt('missed', 10), receipt('sent', 1, event='30')])
    assert asyncio.run(value.active_missed_delivery(TAG, STATE, NOW)) is None


@pytest.mark.parametrize('unrelated', [
    receipt('sent', 20),
    receipt('sent', 1, tag='#P2L'),
    receipt('sent', 1, start=START - timedelta(days=1)),
    receipt('sent', 1, test=True),
])
def test_old_or_unrelated_success_does_not_clear_current_miss(unrelated):
    value = store([receipt('missed', 10), unrelated])
    assert asyncio.run(value.active_missed_delivery(TAG, STATE, NOW))['status'] == 'missed'


@pytest.mark.parametrize('state', [
    None, {}, {'war_start': START}, {'war_end': END},
    {'war_start': START, 'war_end': NOW},
    {'war_start': START, 'war_end': NOW - timedelta(seconds=1)},
    {'war_start': END, 'war_end': END + timedelta(hours=1)},
])
def test_no_active_war_does_not_keep_old_miss_in_attention(state):
    value = store([receipt('missed', 10)])
    assert asyncio.run(value.active_missed_delivery(TAG, state, NOW)) is None
    expected_queries = 1 if not state or 'war_start' not in state or 'war_end' not in state else 0
    assert len(value.deliveries.queries) == expected_queries


def test_missed_receipt_saved_late_cannot_undo_a_later_successful_reminder():
    missed = receipt('missed', 1)
    missed['scheduled_at'] = NOW - timedelta(minutes=20)
    value = store([missed, receipt('sent', 10, event='30')])
    assert asyncio.run(value.active_missed_delivery(TAG, STATE, NOW)) is None


def test_newer_scheduled_miss_survives_an_earlier_success():
    missed = receipt('missed', 1)
    missed['scheduled_at'] = NOW - timedelta(minutes=5)
    value = store([missed, receipt('sent', 10, event='120')])
    assert asyncio.run(value.active_missed_delivery(TAG, STATE, NOW))['status'] == 'missed'


@pytest.mark.parametrize('missed_age,active', [(20, False), (1, True)])
def test_null_scheduled_time_uses_recorded_time_after_prior_success(missed_age, active):
    missed = receipt('missed', missed_age)
    missed['scheduled_at'] = None
    value = store([missed, receipt('sent', 10, event='120')])
    result = asyncio.run(value.active_missed_delivery(TAG, STATE, NOW))
    assert (result is not None) is active
    if active:
        assert result['status'] == 'missed' and result['scheduled_at'] is None


@pytest.mark.parametrize('state', [None, {}, {'war_start': None, 'war_end': None}])
def test_durable_miss_keeps_attention_after_worker_clears_war_state(state):
    missed = receipt('missed', 10)
    missed.update(war_start=START, war_end=END)
    value = store([missed, receipt('sent', 1, start=START - timedelta(days=1))])
    assert asyncio.run(value.active_missed_delivery(TAG, state, NOW))['status'] == 'missed'


def test_durable_miss_clears_after_same_war_success_with_status_already_cleared():
    missed = receipt('missed', 10)
    missed.update(war_start=START, war_end=END)
    value = store([missed, receipt('sent', 1, event='30')])
    assert asyncio.run(value.active_missed_delivery(TAG, {}, NOW)) is None


def test_durable_miss_expires_after_worker_clears_war_state():
    missed = receipt('missed', 10)
    missed.update(war_start=START, war_end=NOW)
    assert asyncio.run(store([missed]).active_missed_delivery(TAG, {}, NOW)) is None


def test_current_war_identity_takes_precedence_over_overlapping_old_miss():
    old_start = START - timedelta(days=1)
    missed = receipt('missed', 10, start=old_start)
    missed.update(war_start=old_start, war_end=END)
    assert asyncio.run(store([missed]).active_missed_delivery(TAG, STATE, NOW)) is None


def test_only_latest_war_can_supply_attention_when_status_is_cleared():
    older = receipt('missed', 5, start=START - timedelta(days=1))
    older.update(war_start=START - timedelta(days=1), war_end=END)
    newer = receipt('missed', 10)
    newer.update(war_start=START, war_end=END)
    value = store([older, newer, receipt('sent', 1, event='30')])
    assert asyncio.run(value.active_missed_delivery(TAG, {}, NOW)) is None


@pytest.mark.parametrize('age,status,tag,start,test,clears', [
    (1, 'sent', TAG, START, False, True),
    (20, 'sent', TAG, START, False, False),
    (1, 'sent', TAG, START, True, False),
    (1, 'sent', '#P2L', START, False, False),
    (1, 'sent', TAG, START - timedelta(days=1), False, False),
    (1, 'failed', TAG, START, False, False),
    (1, 'uncertain', TAG, START, False, False),
    (1, 'sending', TAG, START, False, False),
])
def test_ordinary_scheduled_success_clears_only_same_clan_and_war(
        age, status, tag, start, test, clears):
    missed = receipt('missed', 10)
    missed.update(war_start=START, war_end=END)
    own = receipt(status, age, tag=tag, start=start, test=test, event='30')
    own['_id'] = own_occurrence_key(tag, start, '30')
    value = store([missed], [own])
    result = asyncio.run(value.active_missed_delivery(TAG, {}, NOW))
    assert (result is None) is clears
    assert len(value.ordinary_receipts.queries) == 1
    query, projection = value.ordinary_receipts.queries[0]
    assert query['status'] == 'sent' and query['test'] is False
    assert query['_id']['$regex'].startswith('^') and projection == {'_id': 0}


@pytest.mark.parametrize('rows', [[], [receipt('missed', 10), receipt('sent', 1, event='30')]])
def test_ordinary_success_read_is_skipped_without_an_unresolved_lazy_miss(rows):
    value = store(rows)
    assert asyncio.run(value.active_missed_delivery(TAG, STATE, NOW)) is None
    assert value.ordinary_receipts.queries == []
