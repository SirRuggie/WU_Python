"""Synthetic activity observations for the TH alert poll boundary."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from bson.int64 import Int64
import pytest

from tests.test_player_activity import NOW
from tests.test_player_activity_store import ActivityCollection, CLAN, PLAYER
from tests.test_strike_streaks import Cursor
from tests.test_th_upgrade_alert_transport import setup as setup_worker
from utils.player_activity_polling import (
    ActivityPlayer, PacedOfficialClient, family_members, player_payload, poll_hour,
    town_hall_upgraded,
)
from utils.player_activity_store import PlayerActivityStore


def prior(**changes):
    return {
        'baseline': {'townHallLevel': 15},
        'updated_at': NOW - timedelta(hours=1),
        **changes,
    }


@pytest.mark.parametrize('previous,level,expected', [
    (prior(), 16, True),
    (prior(), 17, True),
    (None, 16, False),
    (prior(baseline={}), 16, False),
    (prior(baseline=None), 16, False),
    (prior(left_at=NOW - timedelta(minutes=10)), 16, False),
    (prior(updated_at=NOW - timedelta(days=7)), 16, True),
    (prior(updated_at=NOW - timedelta(days=7, microseconds=1)), 16, False),
    (prior(updated_at=NOW + timedelta(seconds=1)), 16, False),
    (prior(updated_at=None), 16, False),
    (prior(), 15, False),
    (prior(), 14, False),
    (prior(), True, False),
    (prior(baseline={'townHallLevel': True}), 16, False),
    (prior(baseline={'townHallLevel': '15'}), 16, False),
    (prior(family_since=NOW - timedelta(minutes=10)), 16, False),
    (prior(family_since=NOW - timedelta(days=5)), 16, True),
])
def test_pure_upgrade_detector(previous, level, expected):
    assert town_hall_upgraded(previous, {'townHallLevel': level}, NOW) is expected


class ReadCountingCollection(ActivityCollection):
    def __init__(self):
        super().__init__()
        self.reads = 0

    async def find_one(self, *args, **kwargs):
        self.reads += 1
        return await super().find_one(*args, **kwargs)


def test_poll_recognizes_upgrade_from_bson_int64_stored_baseline():
    async def scenario():
        collection = ActivityCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.record({'tag': PLAYER, 'townHallLevel': 17}, CLAN,
                           now=datetime.now(timezone.utc) - timedelta(hours=1))
        collection.rows[PLAYER]['baseline']['townHallLevel'] = Int64(17)
        events = []

        async def fetch(player_tag):
            return {'tag': PLAYER, 'name': 'Fixture', 'townHallLevel': 18,
                    'clan': {'tag': CLAN}}

        result = await poll_hour(
            store, {PLAYER: CLAN}, fetch, sleep=no_sleep,
            clans={CLAN: {'type': 'FWA', 'name': 'Fixture clan', 'chat_channel_id': 123}},
            on_upgrade=events.append,
        )
        assert result == {'success': 1, 'failure': 0}
        assert len(events) == 1
        assert events[0].town_hall == 18

    asyncio.run(scenario())


def test_record_exposes_only_the_successful_cas_previous_state_without_extra_read():
    async def scenario():
        class RacingCollection(ReadCountingCollection):
            raced = False

            async def replace_one(self, query, document):
                if not self.raced:
                    self.raced = True
                    self.rows[PLAYER]['revision'] += 1
                    self.rows[PLAYER]['baseline']['townHallLevel'] = 16
                    return SimpleNamespace(matched_count=0)
                return await super().replace_one(query, document)

        collection = RacingCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.record({'tag': PLAYER, 'townHallLevel': 15}, CLAN,
                           now=NOW - timedelta(hours=1))
        collection.reads = 0
        observations = []
        assert await store.record(
            {'tag': PLAYER, 'townHallLevel': 17}, CLAN, now=NOW,
            on_observation=lambda *args: observations.append(deepcopy(args)),
        ) is True
        assert collection.reads == 2
        assert len(observations) == 1
        assert observations[0][0]['baseline']['townHallLevel'] == 16
        assert observations[0][2] == NOW
        assert collection.rows[PLAYER]['baseline']['townHallLevel'] == 17

    asyncio.run(scenario())


def test_unchanged_and_late_reads_never_call_observer_and_callback_failure_keeps_write(caplog):
    async def scenario():
        collection = ReadCountingCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        payload = {'tag': PLAYER, 'townHallLevel': 15}
        await store.record(payload, CLAN, now=NOW)
        events = []
        assert not await store.record(payload, CLAN, now=NOW,
                                      on_observation=lambda *args: events.append(args))
        assert not await store.record(payload, CLAN, now=NOW + timedelta(minutes=1),
                                      on_observation=lambda *args: events.append(args))
        assert events == []

        def broken(*args):
            raise ValueError('external fixture secret')

        assert await store.record({**payload, 'townHallLevel': 16}, CLAN,
                                  now=NOW + timedelta(minutes=2), on_observation=broken)
        assert collection.rows[PLAYER]['baseline']['townHallLevel'] == 16
        assert 'observation callback unavailable' in caplog.text
        assert 'external fixture secret' not in caplog.text

    asyncio.run(scenario())


async def no_sleep(delay):
    pass


@pytest.mark.parametrize('clan_changes,player_clan,expected', [
    ({}, CLAN, True),
    ({'type': 'CWL'}, CLAN, False),
    ({'archived': True}, CLAN, False),
    ({'active': False}, CLAN, False),
    ({}, '#8GG8', False),
    ({}, None, False),
])
def test_poll_event_uses_same_player_payload_and_only_current_active_fwa_clan(
    clan_changes, player_clan, expected,
):
    async def scenario():
        collection = ReadCountingCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.record({'tag': PLAYER, 'townHallLevel': 15}, CLAN,
                           now=datetime.now(timezone.utc) - timedelta(hours=1))
        collection.reads = 0
        payload = {'tag': PLAYER, 'name': 'Fixture', 'townHallLevel': 16,
                   'clan': {'tag': player_clan}, 'pets': [{'name': 'Fixture pet', 'level': 1}]}
        fetches = []

        async def fetch(player_tag):
            fetches.append(player_tag)
            return payload

        clan = {'type': 'FWA', 'name': 'Fixture clan', 'chat_channel_id': 123,
                **clan_changes}
        events = []
        result = await poll_hour(store, {PLAYER: CLAN}, fetch, sleep=no_sleep,
                                 clans={CLAN: clan}, on_upgrade=events.append)
        assert result == {'success': 1, 'failure': 0}
        assert fetches == [PLAYER]
        assert collection.reads == 1
        assert len(events) == int(expected)
        if expected:
            event = events[0]
            assert event.player is payload
            assert (event.player_tag, event.player_name, event.clan_tag, event.clan_name,
                    event.channel_id, event.town_hall) == (
                        PLAYER, 'Fixture', CLAN, 'Fixture clan', 123, 16)
            assert 'pets' not in collection.rows[PLAYER]['baseline']

    asyncio.run(scenario())


@pytest.mark.parametrize('channel_id,expected', [
    (Int64(889892199188291664), 889892199188291664),
    (None, None), ('123', None), (True, None), (0, None), (-1, None),
])
def test_poll_normalizes_mongo_channel_for_upgrade_worker(monkeypatch, channel_id, expected):
    async def scenario():
        collection = ActivityCollection()
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.record({'tag': PLAYER, 'townHallLevel': 17}, CLAN,
                           now=datetime.now(timezone.utc) - timedelta(hours=1))
        payload = {'tag': PLAYER, 'name': 'Fixture', 'townHallLevel': 18,
                   'clan': {'tag': CLAN}}

        async def fetch(player_tag):
            return payload

        worker, rest, _, _ = setup_worker(monkeypatch)
        events = []

        def on_upgrade(event):
            events.append(event)
            worker.enqueue(event)

        result = await poll_hour(
            store, {PLAYER: CLAN}, fetch, sleep=no_sleep,
            clans={CLAN: {'type': 'FWA', 'name': 'Fixture clan',
                          'chat_channel_id': channel_id}},
            on_upgrade=on_upgrade,
        )
        assert result == {'success': 1, 'failure': 0}
        assert len(events) == 1
        assert events[0].channel_id == expected
        assert events[0].town_hall == 18
        assert events[0].player is payload
        assert collection.rows[PLAYER]['baseline']['townHallLevel'] == 18
        assert len(worker.queue) == int(expected is not None)
        if expected is not None:
            assert type(events[0].channel_id) is int
            assert type(worker.queue[0][2].channel_id) is int
        rest.create_message.assert_not_awaited()

    asyncio.run(scenario())


def test_rejoin_reconciliation_then_restart_suppresses_alert():
    async def scenario():
        collection = ActivityCollection()
        mongo = SimpleNamespace(player_activity=collection)
        store = PlayerActivityStore(mongo)
        await store.record({'tag': PLAYER, 'townHallLevel': 15}, CLAN, now=NOW)
        await store.reconcile_membership({}, now=NOW + timedelta(hours=1))
        await store.reconcile_membership({PLAYER: CLAN}, now=NOW + timedelta(hours=2))
        assert collection.rows[PLAYER]['left_at'] is None
        restarted = PlayerActivityStore(mongo)
        alerts = []

        def observed(previous, payload, now):
            if town_hall_upgraded(previous, payload, now):
                alerts.append(payload)

        assert await restarted.record({'tag': PLAYER, 'townHallLevel': 16}, CLAN,
                                      now=NOW + timedelta(hours=3), on_observation=observed)
        assert alerts == []
        assert collection.rows[PLAYER]['baseline']['townHallLevel'] == 16
        assert await restarted.record({'tag': PLAYER, 'townHallLevel': 17}, CLAN,
                                      now=NOW + timedelta(hours=4), on_observation=observed)
        assert len(alerts) == 1

    asyncio.run(scenario())


def test_first_reconciliation_of_existing_baseline_allows_real_upgrade_after_restart():
    async def scenario():
        collection = ActivityCollection()
        mongo = SimpleNamespace(player_activity=collection)
        store = PlayerActivityStore(mongo)
        await store.record({'tag': PLAYER, 'townHallLevel': 15}, CLAN, now=NOW)
        assert 'family_since' not in collection.rows[PLAYER]
        await store.reconcile_membership({PLAYER: CLAN}, now=NOW + timedelta(hours=1))
        assert collection.rows[PLAYER]['family_since'] == NOW
        restarted = PlayerActivityStore(mongo)
        alerts = []

        def observed(previous, payload, now):
            if town_hall_upgraded(previous, payload, now):
                alerts.append(payload)

        assert await restarted.record({'tag': PLAYER, 'townHallLevel': 16}, CLAN,
                                      now=NOW + timedelta(hours=2), on_observation=observed)
        assert len(alerts) == 1

    asyncio.run(scenario())


def test_initializing_family_since_does_not_add_historical_raid_membership():
    async def scenario():
        from utils.player_activity_raids import capture_raids

        end = datetime(2026, 10, 26, 7, tzinfo=timezone.utc)
        collection = ActivityCollection()
        mongo = SimpleNamespace(player_activity=collection)
        store = PlayerActivityStore(mongo)
        await store.record({'tag': PLAYER, 'townHallLevel': 15}, CLAN,
                           now=end - timedelta(hours=2))
        collection.rows[PLAYER]['last_roster_at'] = end - timedelta(minutes=30)
        await store.reconcile_membership({PLAYER: CLAN}, now=end + timedelta(minutes=15))
        assert collection.rows[PLAYER]['family_since'] == end - timedelta(hours=2)
        assert end.isoformat() not in collection.rows[PLAYER]['raid_membership_ends']
        assert collection.rows[PLAYER]['previous_roster_at'] is None

        async def empty_historical(*args, **kwargs):
            return [SimpleNamespace(end_time=end, members=[])]

        await capture_raids(store, SimpleNamespace(get_raid_log=empty_historical),
                            [CLAN], now=end + timedelta(minutes=30))
        assert collection.rows[PLAYER]['raid_weekends'] == []
        assert collection.rows[PLAYER]['raid_checked_weekends'] == []

        # A later, genuine boundary can use only the post-initialization roster.
        following_end = end + timedelta(days=7)
        restarted = PlayerActivityStore(mongo)
        await restarted.reconcile_membership({PLAYER: CLAN},
                                             now=following_end - timedelta(minutes=30))
        await restarted.reconcile_membership({PLAYER: CLAN},
                                             now=following_end + timedelta(minutes=15))

        async def empty_next(*args, **kwargs):
            return [SimpleNamespace(end_time=following_end, members=[])]

        await capture_raids(restarted, SimpleNamespace(get_raid_log=empty_next),
                            [CLAN], now=following_end + timedelta(minutes=30))
        assert collection.rows[PLAYER]['raid_weekends'] == [{
            'weekend_id': following_end.isoformat(), 'attacked': False, 'attacks': 0,
        }]
        assert collection.rows[PLAYER]['raid_checked_weekends'] == [following_end.isoformat()]

    asyncio.run(scenario())


@pytest.mark.parametrize('change,expected', [
    ({}, True),
    ({'troops': None}, False),
    ({'spells': None}, False),
    ({'heroes': None}, False),
    ({'troops': 'invalid'}, False),
])
def test_activity_player_retains_raw_completeness_and_partial_activity(change, expected):
    data = {'tag': PLAYER, 'name': 'Fixture', 'townHallLevel': 16,
            'troops': [], 'spells': [], 'heroes': [], **change}
    player = ActivityPlayer(data=data, client=None)
    assert player.upgrade_units_complete is expected
    assert player_payload(player)['townHallLevel'] == 16
    assert data == {'tag': PLAYER, 'name': 'Fixture', 'townHallLevel': 16,
                    'troops': [], 'spells': [], 'heroes': [], **change}


def test_activity_player_marks_missing_unit_array_and_official_client_requests_subclass():
    data = {'tag': PLAYER, 'townHallLevel': 16, 'troops': [], 'heroes': []}
    player = ActivityPlayer(data=data, client=None)
    assert player.upgrade_units_complete is False
    assert player_payload(player)['townHallLevel'] == 16

    async def scenario():
        calls = []

        async def get_player(player_tag, **kwargs):
            calls.append((player_tag, kwargs))
            return player

        client = PacedOfficialClient(SimpleNamespace(get_player=get_player), sleep=no_sleep)
        assert await client.get_player(PLAYER) is player
        assert calls == [(PLAYER, {'cls': ActivityPlayer})]

    asyncio.run(scenario())


def test_failed_roster_does_not_authorize_alert_metadata():
    async def scenario():
        row = {'tag': CLAN, 'type': 'FWA', 'name': 'Fixture', 'chat_channel_id': 123}

        def find(query, fields):
            if query.get('type') == 'Awaiting':
                assert fields == {'tag': 1, 'type': 1}
                return Cursor([])
            assert {'type', 'name', 'chat_channel_id'} <= fields.keys()
            return Cursor([row])

        collection = ActivityCollection()
        mongo = SimpleNamespace(player_activity=collection, clans=SimpleNamespace(find=find))
        await PlayerActivityStore(mongo).record({'tag': PLAYER, 'townHallLevel': 15}, CLAN, now=NOW)

        async def fetch(clan_tag):
            raise TimeoutError('fixture')

        sweep = await family_members(mongo, SimpleNamespace(get_clan=fetch))
        assert sweep.members == {PLAYER: CLAN}
        assert not sweep.complete
        assert sweep.clans == {}

    asyncio.run(scenario())


def test_failed_player_read_never_emits_upgrade():
    async def scenario():
        async def fetch(player_tag):
            raise TimeoutError('fixture')

        async def record(*args, **kwargs):
            pytest.fail('Failed player read reached storage')

        events = []
        result = await poll_hour(
            SimpleNamespace(record=record), {PLAYER: CLAN}, fetch, sleep=no_sleep,
            clans={CLAN: {'type': 'FWA'}}, on_upgrade=events.append,
        )
        assert result == {'success': 0, 'failure': 1}
        assert events == []

    asyncio.run(scenario())
