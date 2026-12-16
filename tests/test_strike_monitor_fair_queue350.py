"""The real monitor scheduler stays fair with synthetic war and Discord data."""
import asyncio
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions.commands import strikes
from utils.strike_official import normalize
from utils.strike_tracking import StrikeTracking
from test_strike_cwl_monitor import war

GUILD = strikes.WARRIORS_UNITED_GUILD_ID
CLANS = ('#P2Y', '#8GG8', '#P2G')


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *args):
        fields = args[0] if isinstance(args[0], list) else [args]
        for field, direction in reversed(fields):
            self.rows.sort(key=lambda row: row.get(field), reverse=direction < 0)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    async def to_list(self, length=None):
        return deepcopy(self.rows[:length] if length else self.rows)


def matches(row, query):
    for field, expected in query.items():
        value = row
        for part in field.split('.'):
            value = value.get(part) if isinstance(value, dict) else None
        if isinstance(expected, dict):
            for operator, operand in expected.items():
                if operator == '$in' and value not in operand:
                    return False
                if operator == '$nin' and value in operand:
                    return False
                if operator == '$ne' and value == operand:
                    return False
                if operator == '$lte' and (value is None or value > operand):
                    return False
                if operator == '$lt' and (value is None or value >= operand):
                    return False
                if operator == '$gt' and (value is None or value <= operand):
                    return False
                if operator == '$exists' and (value is not None) != operand:
                    return False
                if operator == '$type' and operand == 'string' and not isinstance(value, str):
                    return False
        elif value != expected:
            return False
    return True


class Collection:
    def __init__(self, rows=()):
        self.rows = {row['_id']: deepcopy(row) for row in rows}

    async def create_index(self, *args, **kwargs):
        return None

    def find(self, query, projection=None):
        return Cursor([deepcopy(row) for row in self.rows.values() if matches(row, query)])

    async def find_one(self, query, projection=None, sort=None):
        cursor = self.find(query)
        if sort:
            cursor.sort(sort)
        rows = await cursor.to_list(length=1)
        return rows[0] if rows else None

    async def insert_one(self, row):
        assert row['_id'] not in self.rows
        self.rows[row['_id']] = deepcopy(row)

    async def update_one(self, query, update, upsert=False):
        row = next((row for row in self.rows.values() if matches(row, query)), None)
        if row is None and upsert:
            row = {'_id': query['_id'], **deepcopy(update.get('$setOnInsert', {}))}
            self.rows[row['_id']] = row
        if row is None:
            return SimpleNamespace(matched_count=0)
        row.update(deepcopy(update.get('$set', {})))
        for field in update.get('$unset', {}):
            row.pop(field, None)
        for field, count in update.get('$inc', {}).items():
            row[field] = row.get(field, 0) + count
        return SimpleNamespace(matched_count=1)


def fixture_war(clan, *, end, kind='random', state='warEnded'):
    model = war(kind, end=end, state=state)
    model.clan.tag = clan
    model.opponent.tag = '#P2L'
    return model


async def install_scan(monkeypatch, *, backlog=20, seconds_per_old=0, kind='random'):
    now = datetime.now(timezone.utc)
    mongo = SimpleNamespace(
        clans=Collection({'_id': clan, 'tag': clan, 'name': clan, 'active': True}
                         for clan in CLANS),
        strike_war_snapshots=Collection(), strike_tracking=Collection(),
        strike_records=Collection(),
    )
    tracking = StrikeTracking(mongo)
    clock = SimpleNamespace(value=time.monotonic())
    clock.start = clock.value
    calls = []
    current = {clan: fixture_war(clan, end=now - timedelta(minutes=3), kind=kind) for clan in CLANS}
    for index in range(backlog):
        final = normalize(fixture_war(CLANS[0], end=now - timedelta(hours=backlog-index), kind=kind), CLANS[0])
        await tracking.observe(GUILD, {**final, 'state': 'inWar'}, now=final['end_time']-timedelta(minutes=5))
        await tracking.observe(GUILD, final, now=final['end_time']+timedelta(minutes=2))
    for clan, model in current.items():
        final = normalize(model, clan)
        await tracking.observe(GUILD, {**final, 'state': 'inWar'}, now=final['end_time']-timedelta(minutes=5))
    async def process(_guild, final, **kwargs):
        calls.append((final['clan_tag'], final['end_time'], clock.value-clock.start))
        earlier = [row for row in await tracking.pending_finals(GUILD, final['clan_tag'])
                   if row['end_time'] < final['end_time']]
        if earlier:
            return {'deferred_count': 1, 'deferred_accounts': [
                {'player_tag': '#PC9YGL0JL', 'player_name': 'Fixture player',
                 'war_end': final['end_time'], 'reason': 'Earlier captured war pending'}]}
        if final['clan_tag'] == CLANS[0] and final['end_time'] < now-timedelta(minutes=5):
            clock.value += seconds_per_old
        return {'deferred_count': 0}
    store = SimpleNamespace(ensure_indexes=AsyncMock(), sync_roster=AsyncMock(),
                            process_war=AsyncMock(side_effect=process),
                            process_cwl_war=AsyncMock(side_effect=process))
    client = SimpleNamespace(
        get_clan=AsyncMock(return_value=SimpleNamespace(members=[])),
        get_clan_war=AsyncMock(side_effect=lambda clan: current[clan] if kind == 'random' else
                              fixture_war(clan, end=now, state='notInWar')),
        get_league_group=AsyncMock(return_value=SimpleNamespace(rounds=[])),
    )
    if kind == 'cwl':
        async def league(_client, clan, *_args):
            return [normalize(current[clan], clan)]
        monkeypatch.setattr(strikes, '_league_observations', league)
    monkeypatch.setattr(strikes, 'service', lambda *_: store)
    monkeypatch.setattr(strikes, '_warm_weight_cache', AsyncMock())
    monkeypatch.setattr(strikes, 'time', SimpleNamespace(monotonic=lambda: clock.value))
    return SimpleNamespace(mongo=mongo, tracking=tracking, clock=clock, calls=calls,
                           current=current, client=client, store=store, now=now)


def advance_scan_clock(monkeypatch, fixture):
    from utils import strike_tracking
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            value = fixture.now+timedelta(minutes=16)
            return value if tz is not None else value.replace(tzinfo=None)
    monkeypatch.setattr(strikes, 'datetime', Later)
    monkeypatch.setattr(strike_tracking, 'datetime', Later)


def test_new_due_war_finishes_within_two_minutes_despite_twenty_old_wars(monkeypatch, capsys):
    async def run():
        fixture = await install_scan(monkeypatch, seconds_per_old=70)
        successful = await strikes.scan_once(fixture.mongo, object(), fixture.client)
        finalized = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
                     if row['status'] == 'finalized']
        assert any(row['clan_tag'] == CLANS[1] for row in finalized)
        assert CLANS[0] not in successful and CLANS[1] in successful
        b_times = [seconds for clan, _, seconds in fixture.calls if clan == CLANS[1]]
        assert b_times and min(b_times) <= 120
        assert fixture.client.get_clan_war.await_args_list
        assert set(call.args[0] for call in fixture.client.get_clan_war.await_args_list) == set(CLANS)
        old_finals = [row for row in finalized if row['clan_tag'] == CLANS[0]
                      and row['end_time'] < fixture.now-timedelta(minutes=5)]
        assert len(old_finals) == 1
        assert old_finals[0]['end_time'] == fixture.now-timedelta(hours=20)
    asyncio.run(run())
    output = capsys.readouterr().out
    assert 'finalized new=' in output and 'finalized backlog=1' in output
    assert 'backlog remaining=19' in output and 'seconds=' in output


def test_second_pass_resumes_oldest_pending_without_reprocessing_committed_final(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        first_final = [deepcopy(row) for row in fixture.mongo.strike_war_snapshots.rows.values()
                       if row['status'] == 'finalized' and row['clan_tag'] == CLANS[0]]
        assert len(first_final) == 1
        advance_scan_clock(monkeypatch, fixture)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        finals = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
                  if row['status'] == 'finalized' and row['clan_tag'] == CLANS[0]]
        assert len(finals) == 2
        assert sorted(row['end_time'] for row in finals) == [
            fixture.now-timedelta(hours=20), fixture.now-timedelta(hours=19)]
        assert fixture.mongo.strike_war_snapshots.rows[first_final[0]['_id']] == first_final[0]
    asyncio.run(run())


def test_monitor_member_cache_expires_at_ten_minutes_and_keeps_guilds_separate(monkeypatch):
    async def run():
        clock = SimpleNamespace(value=10.0)
        monkeypatch.setattr(strikes, 'time', SimpleNamespace(monotonic=lambda: clock.value))
        rest = SimpleNamespace(fetch_member=AsyncMock(return_value=SimpleNamespace(
            role_ids=[101], display_name='Fixture member')))
        resolve = strikes.MonitorRoles(SimpleNamespace(rest=rest))
        concurrent = await asyncio.gather(*(resolve(1, 77) for _ in range(5)))
        first = concurrent[0]
        assert all(value is first for value in concurrent)
        assert first.in_server and list(first) == [101]
        clock.value += 599
        assert await resolve(1, 77) is first
        assert rest.fetch_member.await_count == 1
        await resolve(2, 77)
        await resolve(1, 78)
        assert rest.fetch_member.await_count == 3
        clock.value += 1
        await resolve(1, 77)
        assert rest.fetch_member.await_count == 4
    asyncio.run(run())


@pytest.mark.parametrize('exception,cached', [
    (hikari.NotFoundError('fixture', {}, {}, 'missing'), True),
    (hikari.ForbiddenError('fixture', {}, {}, 'unavailable'), False),
    (hikari.InternalServerError('fixture', {}, {}, 'unavailable'), False),
])
def test_monitor_cache_retains_absent_members_and_retries_http_failures(monkeypatch, exception, cached):
    async def run():
        rest = SimpleNamespace(fetch_member=AsyncMock(side_effect=exception))
        resolve = strikes.MonitorRoles(SimpleNamespace(rest=rest))
        first = await resolve(1, 77)
        second = await resolve(1, 77)
        assert rest.fetch_member.await_count == (1 if cached else 2)
        if cached:
            assert first.in_server is False and first == [] and second is first
        else:
            assert first is second is None
    asyncio.run(run())


def test_catchup_deadline_cancels_slow_work_and_restart_retains_partial_receipt(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=2)
        original_process = fixture.store.process_war.side_effect
        durable_receipts = set()
        interrupted = []
        async def slow_process(guild, final, **kwargs):
            is_oldest = final['clan_tag'] == CLANS[0] and final['end_time'] == fixture.now-timedelta(hours=2)
            if is_oldest and final['end_time'] not in durable_receipts:
                durable_receipts.add(final['end_time'])
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    interrupted.append(final['end_time'])
                    raise
            return await original_process(guild, final, **kwargs)
        fixture.store.process_war.side_effect = slow_process
        original_timeout_at = asyncio.timeout_at
        budgets = []
        def short_timeout(deadline):
            budgets.append(deadline-asyncio.get_running_loop().time())
            return original_timeout_at(asyncio.get_running_loop().time()+0.01)
        monkeypatch.setattr(asyncio, 'timeout_at', short_timeout)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert interrupted == [fixture.now-timedelta(hours=2)]
        assert budgets and all(0 < value <= 90.1 for value in budgets)
        assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
        monkeypatch.setattr(asyncio, 'timeout_at', original_timeout_at)
        advance_scan_clock(monkeypatch, fixture)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert len(durable_receipts) == 1
        oldest = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
                  if row['clan_tag'] == CLANS[0] and row['end_time'] == fixture.now-timedelta(hours=2)]
        assert oldest[0]['status'] == 'finalized'
    asyncio.run(run())


def test_catching_up_notice_status_requires_recent_progress_and_only_earlier_war_deferral():
    from utils.strike_notice_store import StrikeNoticeStore, health
    async def run():
        now = datetime.now(timezone.utc)
        mongo = SimpleNamespace(strike_tracking=Collection(), strike_records=Collection(),
                                strike_war_snapshots=Collection())
        tracking = StrikeTracking(mongo)
        settings = Collection()
        notices = StrikeNoticeStore(object(), settings_collection=settings, deliveries_collection=Collection())
        config = {'enabled': True, 'channel_id': '123456789123456789'}
        async def finish(*, progress, reason='Earlier captured war pending', error=None):
            token = await tracking.begin(GUILD, CLANS[0])
            await tracking.finish(GUILD, CLANS[0], started_at=token, current_war_state='warEnded',
                                  deferred_accounts=1, deferred_details=[
                                      {'player_tag': '#PC9YGL0JL', 'war_end': now, 'reason': reason}],
                                  backlog_remaining=19, backlog_finalized=progress, error=error)
            count = await tracking.catching_up(GUILD, CLANS[0])
            rows = await tracking.rows(GUILD, [{'tag': CLANS[0]}])
            if count:
                assert rows[0]['error'] == f'Catching up: {count} older wars'
            else:
                assert 'Catching up' not in (rows[0]['error'] or '')
            await notices.record_check(CLANS[0], catching_up=count,
                                       error=error or (None if count else 'Unresolved accounts'), now=now)
            status = await notices.get_status(CLANS[0])
            return count, health(config, status, None, now)
        count, shown = await finish(progress=1)
        assert count == 19 and 'Catching up: 19 older wars' in shown[1:]
        count, shown = await finish(progress=0)
        assert count == 19 and 'Catching up: 19 older wars' in shown[1:]
        count, shown = await finish(progress=0)
        assert count == 0 and shown[1] == 'Check failed'
        count, shown = await finish(progress=1, reason='Discord roles unavailable')
        assert count == 0 and shown[1] == 'Check failed'
        count, shown = await finish(progress=1, error='War source unavailable')
        assert count == 0 and shown[1] == 'Check failed'
    asyncio.run(run())


def test_ended_cwl_rounds_share_the_one_old_war_allowance(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3, kind='cwl')
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        old_finals = [row for row in fixture.mongo.strike_war_snapshots.rows.values()
                      if row['clan_tag'] == CLANS[0] and row['status'] == 'finalized'
                      and row['end_time'] < fixture.now-timedelta(minutes=5)]
        assert len(old_finals) == 1
        assert old_finals[0]['end_time'] == fixture.now-timedelta(hours=3)
        fixture.store.process_war.assert_not_awaited()
        assert fixture.store.process_cwl_war.await_count > 0
    asyncio.run(run())


def test_due_check_between_clans_sees_a_war_that_became_due_during_catchup(monkeypatch):
    from utils import strike_tracking
    async def run():
        fixture = await install_scan(monkeypatch, seconds_per_old=70)
        for key, row in list(fixture.mongo.strike_war_snapshots.rows.items()):
            if row['clan_tag'] == CLANS[1]:
                del fixture.mongo.strike_war_snapshots.rows[key]
        fixture.current[CLANS[1]] = fixture_war(CLANS[1], end=fixture.now-timedelta(seconds=35))
        final = normalize(fixture.current[CLANS[1]], CLANS[1])
        await fixture.tracking.observe(GUILD, {**final, 'state': 'inWar'},
                                       now=final['end_time']-timedelta(minutes=5))
        class Moving(datetime):
            @classmethod
            def now(cls, tz=None):
                value = fixture.now+timedelta(seconds=fixture.clock.value-fixture.clock.start)
                return value if tz is not None else value.replace(tzinfo=None)
        monkeypatch.setattr(strikes, 'datetime', Moving)
        monkeypatch.setattr(strike_tracking, 'datetime', Moving)
        assert CLANS[1] not in await fixture.tracking.due_clans(GUILD)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        b_calls = [seconds for clan, _, seconds in fixture.calls if clan == CLANS[1]]
        assert b_calls and min(b_calls) <= 120
        assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


def test_cancellation_after_one_clan_preserves_its_committed_final_across_restart(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3)
        finalized = StrikeTracking.finalized
        interrupted = []
        async def acknowledged(owner, guild, final, **kwargs):
            result = await finalized(owner, guild, final, **kwargs)
            if final['clan_tag'] == CLANS[0] and not interrupted:
                interrupted.append(final['end_time'])
                raise asyncio.CancelledError
            return result
        monkeypatch.setattr(StrikeTracking, 'finalized', acknowledged)
        with pytest.raises(asyncio.CancelledError):
            await strikes.scan_once(fixture.mongo, object(), fixture.client)
        committed = [deepcopy(row) for row in fixture.mongo.strike_war_snapshots.rows.values()
                     if row['clan_tag'] == CLANS[0] and row['status'] == 'finalized']
        assert len(committed) == 1
        advance_scan_clock(monkeypatch, fixture)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert fixture.mongo.strike_war_snapshots.rows[committed[0]['_id']] == committed[0]
        assert len([row for row in fixture.mongo.strike_war_snapshots.rows.values()
                    if row['clan_tag'] == CLANS[0] and row['status'] == 'finalized']) == 2
    asyncio.run(run())


def test_due_only_check_skips_provider_work_for_clan_held_behind_its_own_older_wars(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3)
        await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                clan_tags=set(CLANS), due_only=True)
        checked = {call.args[0] for call in fixture.client.get_clan.await_args_list}
        assert CLANS[0] not in checked
        assert CLANS[1] in checked
        assert all(call.args[0] != CLANS[0] for call in fixture.client.get_clan_war.await_args_list)
        assert all(call.args[0] != CLANS[0] for call in fixture.client.get_league_group.await_args_list)
        assert not any(row['clan_tag'] == CLANS[0] and row['status'] == 'finalized'
                       for row in fixture.mongo.strike_war_snapshots.rows.values())
        assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


def test_catchup_selection_query_is_inside_the_work_deadline(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3)
        original_pending = StrikeTracking.pending_finals
        interrupted = []
        async def pending(owner, guild, clan):
            if clan == CLANS[0]:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    interrupted.append(clan)
                    raise
            return await original_pending(owner, guild, clan)
        monkeypatch.setattr(StrikeTracking, 'pending_finals', pending)
        monkeypatch.setattr(StrikeTracking, 'due_clans', AsyncMock(return_value=set()))
        timeout_at = asyncio.timeout_at
        deadlines = []
        def short_timeout(deadline):
            deadlines.append(deadline-asyncio.get_running_loop().time())
            return timeout_at(asyncio.get_running_loop().time()+0.01)
        monkeypatch.setattr(asyncio, 'timeout_at', short_timeout)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert interrupted == [CLANS[0]]
        assert deadlines and all(0 < value <= 90.1 for value in deadlines)
        assert not any(row['clan_tag'] == CLANS[0] and row['status'] == 'finalized'
                       for row in fixture.mongo.strike_war_snapshots.rows.values())
        assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


@pytest.mark.parametrize('failure', [RuntimeError('fixture selection unavailable'), asyncio.CancelledError()])
def test_due_selection_failure_isolated_per_clan_and_cancellation_propagates(monkeypatch, failure):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        original_pending = StrikeTracking.pending_finals
        async def pending(owner, guild, clan):
            if clan == CLANS[0]:
                raise failure
            return await original_pending(owner, guild, clan)
        monkeypatch.setattr(StrikeTracking, 'pending_finals', pending)
        if isinstance(failure, asyncio.CancelledError):
            with pytest.raises(asyncio.CancelledError):
                await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                        clan_tags=set(CLANS), due_only=True)
            assert all(call.args[0] != CLANS[1] for call in fixture.client.get_clan.await_args_list)
        else:
            await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                    clan_tags=set(CLANS), due_only=True)
            assert any(row['clan_tag'] == CLANS[1] and row['status'] == 'finalized'
                       for row in fixture.mongo.strike_war_snapshots.rows.values())
            assert any(call.args[0] == CLANS[1] for call in fixture.client.get_clan.await_args_list)
    asyncio.run(run())


def test_not_in_war_clan_with_only_backlog_stays_behind_and_preserves_last_success():
    from utils.strike_notice_store import StrikeNoticeStore, health
    async def run():
        now = datetime.now(timezone.utc)
        mongo = SimpleNamespace(strike_tracking=Collection(), strike_records=Collection(),
                                strike_war_snapshots=Collection())
        tracking = StrikeTracking(mongo)
        notices = StrikeNoticeStore(object(), settings_collection=Collection(), deliveries_collection=Collection())
        config = {'enabled': True, 'channel_id': '123456789123456789'}
        token = await tracking.begin(GUILD, CLANS[0])
        await tracking.finish(GUILD, CLANS[0], started_at=token, current_war_state='notInWar')
        key = tracking.key(GUILD, CLANS[0])
        success = mongo.strike_tracking.rows[key]['last_success_at']
        async def check(progress, *, reason=None):
            token = await tracking.begin(GUILD, CLANS[0])
            details = ([{'player_tag': '#PC9YGL0JL', 'war_end': now,
                         'reason': reason}] if reason else [])
            await tracking.finish(GUILD, CLANS[0], started_at=token,
                                  current_war_state='notInWar', backlog_remaining=5,
                                  backlog_finalized=progress, deferred_accounts=bool(details),
                                  deferred_details=details)
            saved = mongo.strike_tracking.rows[key]
            assert saved['last_success_at'] == success
            row = (await tracking.rows(GUILD, [{'tag': CLANS[0]}]))[0]
            assert row['status'] == 'behind'
            count = await tracking.catching_up(GUILD, CLANS[0])
            await notices.record_check(CLANS[0], catching_up=count,
                                       error=None if count else saved['error'], now=now)
            return saved, row, health(config, await notices.get_status(CLANS[0]), None, now)
        saved, row, shown = await check(1)
        assert saved['deferred_reasons'] == {}
        assert row['error'] == shown[1] == 'Catching up: 5 older wars'
        _, _, shown = await check(0)
        assert shown[1] == 'Catching up: 5 older wars'
        _, row, shown = await check(0)
        assert 'Catching up' not in row['error'] and shown[1] == 'Check failed'
        _, row, shown = await check(1, reason='Discord roles unavailable')
        assert 'Catching up' not in row['error'] and shown[1] == 'Check failed'
    asyncio.run(run())


class QueryClock:
    """Concurrent fake reads advance by the longest elapsed wait at each tick."""
    def __init__(self, clock):
        self.clock = clock
        self.pending = []
        self.scheduled = False

    async def sleep(self, seconds):
        future = asyncio.get_running_loop().create_future()
        self.pending.append((self.clock.value+seconds, future))
        self.schedule()
        await future

    def schedule(self):
        if not self.scheduled:
            self.scheduled = True
            asyncio.get_running_loop().call_soon(self.tick)

    def tick(self):
        self.scheduled = False
        self.pending = [(deadline, future) for deadline, future in self.pending if not future.done()]
        if not self.pending:
            return
        self.clock.value = min(deadline for deadline, _ in self.pending)
        waiting = []
        for deadline, future in self.pending:
            if deadline <= self.clock.value:
                future.set_result(None)
            else:
                waiting.append((deadline, future))
        self.pending = waiting
        if self.pending:
            self.schedule()


def test_two_slow_backlog_prefilters_cannot_convoy_an_unrelated_due_war(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3)
        a, b, c = CLANS
        final = normalize(fixture_war(c, end=fixture.now-timedelta(hours=2)), c)
        await fixture.tracking.observe(GUILD, {**final, 'state': 'inWar'},
                                       now=final['end_time']-timedelta(minutes=5))
        await fixture.tracking.observe(GUILD, final,
                                       now=final['end_time']+timedelta(minutes=2))
        fixture.mongo.clans.rows = {clan: fixture.mongo.clans.rows[clan] for clan in (a, c, b)}
        clock = QueryClock(fixture.clock)
        before = fixture.clock.value
        await asyncio.gather(clock.sleep(25), clock.sleep(25))
        assert fixture.clock.value-before == 25
        fixture.clock.start = fixture.clock.value
        original_pending = StrikeTracking.pending_finals
        original_newest = StrikeTracking.newest_ended
        selected = set()
        async def slow_pending(owner, guild, clan):
            if clan not in selected:
                await clock.sleep(25)
            return await original_pending(owner, guild, clan)
        async def slow_newest(owner, guild, clan):
            await clock.sleep(25)
            selected.add(clan)
            return await original_newest(owner, guild, clan)
        selection_method = ('due_selection' if hasattr(StrikeTracking, 'due_selection') else 'blocked_clans')
        original_selection = getattr(StrikeTracking, selection_method, None)
        if original_selection is not None:
            async def slow_selection(owner, guild, clans=None):
                await clock.sleep(25)
                return await original_selection(owner, guild, clans)
            monkeypatch.setattr(StrikeTracking, selection_method, slow_selection)
        monkeypatch.setattr(StrikeTracking, 'pending_finals', slow_pending)
        monkeypatch.setattr(StrikeTracking, 'newest_ended', slow_newest)
        await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                clan_tags=set(CLANS), due_only=True)
        times = [seconds for clan, _, seconds in fixture.calls if clan == b]
        assert times and times[0] <= 30
        assert any(row['clan_tag'] == b and row['status'] == 'finalized'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


def test_one_roles_failure_observation_keeps_the_existing_two_minute_retry(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        clan = CLANS[1]
        observe = StrikeTracking.observe
        attempted = []
        async def observed(owner, guild, final, **kwargs):
            if final.get('state') == 'warEnded' and final['clan_tag'] == clan:
                attempted.append(final['end_time'])
            return await observe(owner, guild, final, **kwargs)
        async def roles_unavailable(_guild, final, **kwargs):
            return {'deferred_count': 1, 'deferred_accounts': [
                {'player_tag': '#PC9YGL0JL', 'player_name': 'Fixture player',
                 'war_end': final['end_time'], 'reason': 'Discord roles unavailable'}]}
        monkeypatch.setattr(StrikeTracking, 'observe', observed)
        fixture.store.process_war.side_effect = roles_unavailable
        await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                clan_tags={clan}, due_only=True)
        saved = next(row for row in fixture.mongo.strike_war_snapshots.rows.values()
                     if row['clan_tag'] == clan)
        assert len(attempted) == 1
        assert saved['status'] == 'observing'
        assert saved['final_check_attempts'] == 1
        assert (saved['next_check_at']-saved['updated_at']).total_seconds() == 120
        assert fixture.store.process_war.await_count == 1
    asyncio.run(run())


def test_current_complete_final_survives_an_older_hold_then_new_prep_and_restart(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=2)
        a = CLANS[0]
        ended = normalize(fixture.current[a], a)
        key = fixture.tracking.snapshot_key(GUILD, ended)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        saved = fixture.mongo.strike_war_snapshots.rows[key]
        assert saved['status'] == 'observing'
        assert saved['war']['state'] == 'warEnded' and saved['war']['complete']
        assert not any(call.args[1]['clan_tag'] == a and call.args[1]['end_time'] == ended['end_time']
                       for call in fixture.store.process_war.await_args_list)
        fixture.current[a] = fixture_war(a, end=fixture.now+timedelta(days=2), state='preparation')
        advance_scan_clock(monkeypatch, fixture)
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert fixture.mongo.strike_war_snapshots.rows[key]['status'] == 'finalized'
        processed = [call.args[1] for call in fixture.store.process_war.await_args_list
                     if call.args[1]['clan_tag'] == a and call.args[1]['end_time'] == ended['end_time']]
        assert len(processed) == 1 and processed[0]['state'] == 'warEnded'
        assert any(row['clan_tag'] == a and row['war']['state'] == 'preparation'
                   for row in fixture.mongo.strike_war_snapshots.rows.values())
    asyncio.run(run())


def test_accepted_current_observation_with_unknown_ack_is_not_processed_twice(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        b = CLANS[1]
        observe = StrikeTracking.observe
        attempts = []
        async def observed(owner, guild, final, **kwargs):
            result = await observe(owner, guild, final, **kwargs)
            if final.get('state') == 'warEnded' and final['clan_tag'] == b:
                attempts.append(final['end_time'])
                if len(attempts) == 1:
                    raise RuntimeError('fixture acknowledged write unavailable')
            return result
        monkeypatch.setattr(StrikeTracking, 'observe', observed)
        await strikes.scan_once(fixture.mongo, object(), fixture.client, clan_tags={b}, due_only=True)
        assert len(attempts) == 1
        fixture.store.process_war.assert_not_awaited()
        saved = next(row for row in fixture.mongo.strike_war_snapshots.rows.values() if row['clan_tag'] == b)
        assert saved['status'] == 'observing' and saved['war']['state'] == 'warEnded'
        assert saved['final_check_attempts'] == 1
        advance_scan_clock(monkeypatch, fixture)
        await strikes.scan_once(fixture.mongo, object(), fixture.client, clan_tags={b}, due_only=True)
        assert len(attempts) == 2
        fixture.store.process_war.assert_awaited_once()
        assert fixture.mongo.strike_war_snapshots.rows[saved['_id']]['status'] == 'finalized'
    asyncio.run(run())


def test_due_clans_keep_their_own_postchecks_without_unrelated_clan_reads(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        a, b, c = CLANS
        clock = QueryClock(fixture.clock)
        events = []
        for collection_name in ('strike_war_snapshots', 'strike_tracking'):
            collection = getattr(fixture.mongo, collection_name)
            find = collection.find
            def recorded(query, projection=None, owner=collection, original=find):
                if any(row.get('clan_tag') == b and matches(row, query) for row in owner.rows.values()):
                    events.append(('read', 'collection', b))
                return original(query, projection)
            monkeypatch.setattr(collection, 'find', recorded)
        original_pending = StrikeTracking.pending_finals
        async def postcheck(owner, guild, clan):
            events.append(('read', 'pending_finals', clan))
            await clock.sleep(25)
            return await original_pending(owner, guild, clan)
        async def process(_guild, final, **kwargs):
            events.append(('process', 'war', final['clan_tag']))
            return {'deferred_count': 0}
        monkeypatch.setattr(StrikeTracking, 'pending_finals', postcheck)
        for name in ('newest_ended', 'catching_up', 'abandon_older'):
            method = getattr(StrikeTracking, name)
            async def watched(owner, guild, clan, *args, original=method, label=name, **kwargs):
                events.append(('read', label, clan))
                return await original(owner, guild, clan, *args, **kwargs)
            monkeypatch.setattr(StrikeTracking, name, watched)
        fixture.store.process_war.side_effect = process
        await strikes.scan_once(fixture.mongo, object(), fixture.client,
                                clan_tags={a, c}, due_only=True)
        assert ('process', 'war', a) in events and ('process', 'war', c) in events
        first = events.index(('process', 'war', a))
        second = events.index(('process', 'war', c))
        assert not any(event[0] == 'read' and event[2] == b for event in events[first:second])
        assert all(call.args[0] != b for call in fixture.client.get_clan.await_args_list)
        assert ('read', 'pending_finals', a) in events
        assert ('read', 'pending_finals', c) in events
        assert all(any(row['clan_tag'] == clan and row['status'] == 'finalized'
                       for row in fixture.mongo.strike_war_snapshots.rows.values()) for clan in (a, c))
    asyncio.run(run())


def test_full_pass_does_not_repeat_a_due_roles_failure_or_double_its_retry(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=0)
        b = CLANS[1]
        observe = StrikeTracking.observe
        attempts = []
        processed = []
        async def observed(owner, guild, final, **kwargs):
            if final.get('state') == 'warEnded' and final['clan_tag'] == b:
                attempts.append(final['end_time'])
            return await observe(owner, guild, final, **kwargs)
        async def process(_guild, final, **kwargs):
            processed.append(final['clan_tag'])
            if final['clan_tag'] == b:
                return {'deferred_count': 1, 'deferred_accounts': [
                    {'player_tag': '#PC9YGL0JL', 'player_name': 'Fixture player',
                     'war_end': final['end_time'], 'reason': 'Discord roles unavailable'}]}
            return {'deferred_count': 0}
        monkeypatch.setattr(StrikeTracking, 'observe', observed)
        fixture.store.process_war.side_effect = process
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        saved = next(row for row in fixture.mongo.strike_war_snapshots.rows.values()
                     if row['clan_tag'] == b)
        assert len(attempts) == processed.count(b) == 1
        assert saved['status'] == 'observing' and saved['final_check_attempts'] == 1
        assert (saved['next_check_at']-saved['updated_at']).total_seconds() == 120
    asyncio.run(run())


def test_initial_due_war_processing_precedes_global_backlog_maintenance(monkeypatch):
    async def run():
        fixture = await install_scan(monkeypatch, backlog=3)
        b = CLANS[1]
        events = []
        maintenance = StrikeTracking.abandon_untracked
        async def maintained(owner, *args, **kwargs):
            events.append('maintenance')
            return await maintenance(owner, *args, **kwargs)
        original_process = fixture.store.process_war.side_effect
        async def process(guild, final, **kwargs):
            if final['clan_tag'] == b:
                events.append('new due war')
            return await original_process(guild, final, **kwargs)
        monkeypatch.setattr(StrikeTracking, 'abandon_untracked', maintained)
        fixture.store.process_war.side_effect = process
        await strikes.scan_once(fixture.mongo, object(), fixture.client)
        assert 'new due war' in events and 'maintenance' in events
        assert events.index('new due war') < events.index('maintenance')
    asyncio.run(run())
