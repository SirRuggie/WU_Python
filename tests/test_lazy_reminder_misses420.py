"""Synthetic worker and real Lazy receipt owner across windows and restarts."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from pymongo.errors import DuplicateKeyError
import pytest

from extensions.tasks import lazy_cwl_reminders as worker
from extensions.tasks import war_reminders as transport
from utils import lazy_cwl_reminder_store as storage, war_reminders as reminders
from utils.lazy_cwl_reminder_store import occurrence_key
from test_lazy_reminder_missed420 import Receipts

REAL_SNAPSHOT = reminders.snapshot

TAG = '#P2Y'
DUE = datetime(2027, 1, 5, 19, tzinfo=timezone.utc)
START = DUE - timedelta(hours=23)
END = DUE + timedelta(hours=1)


class Rows:
    def __init__(self):
        self.rows = {}

    async def find_one(self, query, *projection):
        return next((deepcopy(row) for row in self.rows.values() if Receipts.matches(row, query)), None)

    async def insert_one(self, row):
        if row['_id'] in self.rows:
            raise DuplicateKeyError('fixture duplicate')
        self.rows[row['_id']] = deepcopy(row)
        return NS(inserted_id=row['_id'])

    async def update_one(self, query, change, *, upsert=False):
        row = next((row for row in self.rows.values() if Receipts.matches(row, query)), None)
        if row is None:
            if not upsert:
                return NS(matched_count=0, upserted_id=None)
            if query['_id'] in self.rows:
                raise DuplicateKeyError('fixture competing update')
            row = self.rows[query['_id']] = {'_id': query['_id']}
            inserted = query['_id']
        else:
            inserted = None
        row.update(deepcopy(change.get('$set', {})))
        return NS(matched_count=inserted is None, upserted_id=inserted)


@pytest.fixture
def case(monkeypatch):
    collections = {}
    monkeypatch.setattr(storage, 'collection', lambda db, name='war_reminder_settings': collections.setdefault(name, Rows()))
    store = storage.LazyCwlReminderStore(NS())
    config = {**storage.settings(), 'enabled': True, 'channel_id': '123456789012345678',
              'version': 1, 'updated_at': START, '_member_cycle': '2027-01', '_member_season_id': 2}
    store.settings.rows['lazy-cwl'] = {'_id': 'lazy-cwl', **config}
    store.own_reminders_enabled = AsyncMock(return_value=set())
    monkeypatch.setattr(worker, 'LazyCwlReminderStore', lambda db: store)
    class Clock(datetime):
        current = DUE - timedelta(minutes=10)
        @classmethod
        def now(cls, tz=None):
            return cls.current
    monkeypatch.setattr(worker, 'datetime', Clock)
    monkeypatch.setattr(transport, 'datetime', Clock)
    monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: False)
    war = {**reminders.sample({'tag': TAG, 'name': 'Synthetic Lazy'}, '60'),
           'start': START, 'end': END, 'limit': 1}
    raw = NS(is_cwl=True, war_tag='#G2Y', state='inWar')
    monkeypatch.setattr(reminders, 'snapshot', lambda *_: war)
    hosts = {'season_id': 2, 'cycle': '2027-01', 'clans': [{'tag': TAG, 'name': 'Synthetic Lazy'}]}
    monkeypatch.setattr(worker, 'read_lazy_hosting_clans', AsyncMock(return_value=hosts))
    bot = NS(rest=NS(fetch_channel=AsyncMock(return_value=NS(guild_id=reminders.GUILD_ID, type=0)),
                     create_message=AsyncMock(return_value=NS(id=1))))
    links = NS(linked_owners=AsyncMock(return_value={}))
    db = NS(clans=NS(find_one=AsyncMock(return_value={'tag': TAG, 'type': 'CWL'})))
    client = NS(get_current_war=AsyncMock(return_value=raw))
    async def scan(at, **kwargs):
        Clock.current = at
        return await worker.scan_clan(db, client, bot, links, dict(config), hosts['clans'][0], **kwargs)
    return NS(store=store, config=config, war=war, raw=raw, hosts=hosts, bot=bot,
              links=links, db=db, client=client, scan=scan, clock=Clock)


def receipts(case):
    return list(case.store.deliveries.rows.values())


def test_first_completed_check_does_not_backfill_and_restart_preserves_date(case):
    async def run():
        await case.scan(DUE + timedelta(minutes=21))
        first = (await case.store.get_status(TAG))['miss_tracking_since']
        assert first == DUE + timedelta(minutes=21)
        await case.scan(DUE + timedelta(minutes=22))
        assert (await case.store.get_status(TAG))['miss_tracking_since'] == first
    asyncio.run(run())
    assert receipts(case) == []
    case.bot.rest.create_message.assert_not_awaited()


def test_later_restart_records_not_running_once_and_never_late_sends(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        await case.scan(DUE + timedelta(minutes=20))
        await case.scan(DUE + timedelta(minutes=21))
    asyncio.run(run())
    assert len(receipts(case)) == 1
    row = receipts(case)[0]
    assert row['status'] == 'missed' and row['reason'] == 'Not running'
    assert row['scheduled_at'] == DUE and row['war_start'] == START and row['war_end'] == END
    case.bot.rest.create_message.assert_not_awaited()


def test_short_restart_inside_window_sends_normally_without_miss(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        await case.scan(DUE + timedelta(minutes=2))
        await case.scan(DUE + timedelta(minutes=6))
    asyncio.run(run())
    assert len(receipts(case)) == 1 and receipts(case)[0]['status'] == 'sent'
    case.bot.rest.create_message.assert_awaited_once()


@pytest.mark.parametrize('failure,reason', [('links', 'Account links'), ('channel', 'Channel'),
                                         ('clash', 'Clash'), ('dashboard', 'Dashboard data'),
                                         ('maintenance', 'Maintenance')])
def test_failure_during_window_produces_one_miss_after_window(case, monkeypatch, failure, reason):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        if failure == 'links': case.links.linked_owners.side_effect = TimeoutError()
        if failure == 'channel': case.bot.rest.fetch_channel.side_effect = TimeoutError()
        if failure == 'clash': case.client.get_current_war.side_effect = TimeoutError()
        if failure == 'maintenance': monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: True)
        await case.scan(DUE + timedelta(minutes=1), snapshot_error=failure == 'dashboard')
        case.links.linked_owners.side_effect = None
        case.bot.rest.fetch_channel.side_effect = None
        case.client.get_current_war.side_effect = None
        monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: False)
        await case.scan(DUE + timedelta(minutes=6))
        await case.scan(DUE + timedelta(minutes=7))
    asyncio.run(run())
    assert len(receipts(case)) == 1 and receipts(case)[0]['reason'] == reason
    case.bot.rest.create_message.assert_not_awaited()


@pytest.mark.parametrize('change', ['off_then_on', 'added_later', 'own', 'not_host', 'all_attacked', 'all_attacked_after_window', 'unknown_war'])
def test_no_miss_without_eligibility_proof(case, change):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        if change in {'off_then_on', 'added_later'}:
            case.config['updated_at'] = DUE + timedelta(minutes=1)
            case.store.settings.rows['lazy-cwl']['updated_at'] = case.config['updated_at']
        if change == 'own': case.store.own_reminders_enabled.return_value = {TAG}
        if change == 'not_host': case.db.clans.find_one.return_value = {'tag': TAG, 'archived': True}
        if change in {'all_attacked', 'all_attacked_after_window'}:
            for member in case.war['members']: member['used'] = 1
            if change == 'all_attacked':
                await case.scan(DUE + timedelta(minutes=1))
        if change == 'unknown_war':
            case.store.status.rows[TAG]['war_start'] = None
            case.store.status.rows[TAG]['war_end'] = None
            case.client.get_current_war.return_value = None
        await case.scan(DUE + timedelta(minutes=6))
    asyncio.run(run())
    assert not any(row['status'] == 'missed' for row in receipts(case))


def test_saved_war_can_prove_miss_after_clash_removes_it(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        case.client.get_current_war.return_value = None
        await case.scan(END + timedelta(minutes=1))
    asyncio.run(run())
    assert receipts(case)[0]['reason'] == 'Not running'


def test_two_workers_share_one_missed_claim(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        await asyncio.gather(case.scan(DUE + timedelta(minutes=6)), case.scan(DUE + timedelta(minutes=6)))
    asyncio.run(run())
    assert len(receipts(case)) == 1 and receipts(case)[0]['status'] == 'missed'


def test_slow_claim_wins_over_missed_and_late_completion_is_not_replayed(case):
    entered, release = None, None
    async def run():
        nonlocal entered, release
        entered, release = asyncio.Event(), asyncio.Event()
        async def send(*args, **kwargs):
            entered.set()
            await release.wait()
            return NS(id=1)
        case.bot.rest.create_message.side_effect = send
        await case.scan(DUE - timedelta(minutes=10))
        task = asyncio.create_task(case.scan(DUE + timedelta(minutes=1)))
        await entered.wait()
        await case.scan(DUE + timedelta(minutes=6))
        assert receipts(case)[0]['status'] == 'sending'
        release.set()
        await task
        await case.scan(DUE + timedelta(minutes=7))
    asyncio.run(run())
    assert len(receipts(case)) == 1 and receipts(case)[0]['status'] == 'sent'
    case.bot.rest.create_message.assert_awaited_once()


def test_delivery_context_cannot_override_identity_or_status(case):
    async def run():
        store = NS(claim_delivery=AsyncMock(return_value=False))
        config = {**case.config, '_id': TAG, 'audience': 'remaining'}
        case.clock.current = DUE
        await transport.send_occurrence(store, case.bot, config, case.war, '60', {},
            settings_check=AsyncMock(return_value=True), receipt_context={
                '_id': 'wrong', 'status': 'missed', 'clan_tag': '#OTHER',
                'scheduled_at': DUE, 'war_start': START, 'war_end': END})
        assert store.claim_delivery.await_args.args[0].startswith(TAG + ':')
        values = store.claim_delivery.await_args.kwargs
        assert values['clan_tag'] == TAG and values['status'] == 'sending'
        assert values['scheduled_at'] == DUE and '_id' not in values
    asyncio.run(run())


def test_tracking_initialization_is_permanent_under_two_completed_checks(case):
    async def run():
        await asyncio.gather(case.store.initialize_miss_tracking(TAG, DUE),
                             case.store.initialize_miss_tracking(TAG, DUE + timedelta(seconds=1)))
        since = (await case.store.get_status(TAG))['miss_tracking_since']
        assert since == DUE
        await case.store.record_status(TAG, checked_at=DUE + timedelta(minutes=2), error=None)
        await case.store.initialize_miss_tracking(TAG, DUE + timedelta(days=1))
        assert (await case.store.get_status(TAG))['miss_tracking_since'] == since
    asyncio.run(run())


def test_removed_then_reactivated_host_does_not_backfill(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        case.store.status.rows[TAG].update(host_eligible=False, host_active_since=None)
        await case.scan(DUE + timedelta(minutes=6))
    asyncio.run(run())
    assert receipts(case) == []


def test_cancelled_check_does_not_certify_completion_or_write_misses(case):
    async def run():
        case.client.get_current_war.side_effect = asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError):
            await case.scan(DUE)
        assert await case.store.get_status(TAG) is None
    asyncio.run(run())
    assert receipts(case) == []


def test_known_january_war_rejects_cached_december_hosts(case):
    case.config['_member_cycle'] = '2026-12'
    case.hosts['cycle'] = '2026-12'
    case.raw.league_group = NS(season='2027-01')
    asyncio.run(case.scan(DUE))
    assert receipts(case) == []
    assert case.store.status.rows[TAG]['error'] == 'Dashboard data'
    case.bot.rest.create_message.assert_not_awaited()


def test_lazy_maintenance_sentence_is_displayed_without_changing_ordinary_copy():
    from utils.war_reminder_health import health
    config = {'enabled': True, 'channel_id': '123', 'updated_at': START, 'version': 1}
    state = {'checked_at': DUE, 'settings_updated_at': START, 'settings_version': 1,
             'error': 'Maintenance', 'detail': worker.MAINTENANCE_DETAIL}
    assert health(config, state, None, DUE)[2] == worker.MAINTENANCE_DETAIL
    state['detail'] = 'Clash maintenance. Reminders continue when it ends.'
    assert health(config, state, None, DUE)[2] == 'Reminders continue when it ends.'


def test_host_removed_before_missed_claim_is_not_recorded(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        case.hosts['clans'] = []
        # Keep the scan's original clan snapshot while its fresh host read changes.
        clan = {'tag': TAG, 'name': 'Synthetic Lazy'}
        case.clock.current = DUE + timedelta(minutes=6)
        await worker.scan_clan(case.db, case.client, case.bot, case.links, dict(case.config), clan)
    asyncio.run(run())
    assert receipts(case) == []



@pytest.mark.parametrize('field', ['miss_tracking_since', 'status'])
def test_validator_rejection_propagates_without_downgrade_or_retry(case, field):
    from pymongo.errors import OperationFailure
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        if field == 'status':
            case.store.deliveries.insert_one = AsyncMock(side_effect=OperationFailure('synthetic validator', code=121))
            with pytest.raises(OperationFailure) as error:
                await case.scan(DUE + timedelta(minutes=6))
            assert error.value.code == 121
            case.store.deliveries.insert_one.assert_awaited_once()
        else:
            case.store.status.rows[TAG].pop('miss_tracking_since')
            case.store.status.update_one = AsyncMock(side_effect=OperationFailure('synthetic validator', code=121))
            with pytest.raises(OperationFailure) as error:
                await case.store.initialize_miss_tracking(TAG, DUE)
            assert error.value.code == 121
            case.store.status.update_one.assert_awaited_once()
    asyncio.run(run())
    assert receipts(case) == []


def test_receipt_owner_rejects_an_unknown_missed_reason(case):
    async def run():
        with pytest.raises(ValueError):
            await case.store.claim_missed(TAG, case.config, case.war, '60', DUE,
                                          'External raw error', DUE + timedelta(minutes=6), clan_name='Fixture')
    asyncio.run(run())
    assert receipts(case) == []


def test_scan_started_before_window_records_failure_inside_window(case):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        async def failed_lookup(tag):
            case.clock.current = DUE + timedelta(seconds=30)
            raise TimeoutError('synthetic failure')
        case.client.get_current_war.side_effect = failed_lookup
        await case.scan(DUE - timedelta(seconds=30))
        case.client.get_current_war.side_effect = None
        await case.scan(DUE + timedelta(minutes=6))
    asyncio.run(run())
    assert len(receipts(case)) == 1 and receipts(case)[0]['reason'] == 'Clash'
    case.bot.rest.create_message.assert_not_awaited()


@pytest.mark.parametrize('rejected_write', ['status', 'missed'])
def test_actual_scheduled_loop_stops_once_on_validator_rejection(case, monkeypatch, caplog, rejected_write):
    from pymongo.errors import OperationFailure
    class Cache:
        async def read(self, db, **kwargs):
            return case.hosts
    monkeypatch.setattr(worker.dashboard, 'LazyHostingSnapshotCache', Cache, raising=False)
    monkeypatch.setattr(worker, 'account_links', case.links)
    case.store.ensure_indexes = AsyncMock()
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        if rejected_write == 'status':
            case.store.status.update_one = AsyncMock(side_effect=OperationFailure('private payload', code=121))
        else:
            case.store.deliveries.insert_one = AsyncMock(side_effect=OperationFailure('private payload', code=121))
        case.clock.current = DUE + timedelta(minutes=6)
        await asyncio.wait_for(worker.loop(case.db, case.client, case.bot), timeout=1)
    asyncio.run(run())
    target = case.store.status.update_one if rejected_write == 'status' else case.store.deliveries.insert_one
    target.assert_awaited_once()
    blocked = [row for row in caplog.records if 'BLOCKED' in row.getMessage()]
    assert len(blocked) == 1 and 'OperationFailure' in blocked[0].getMessage()
    assert 'private payload' not in caplog.text
    case.bot.rest.create_message.assert_not_awaited()


@pytest.mark.parametrize('start,finish', [
    (DUE - timedelta(minutes=2), DUE - timedelta(seconds=1)),
    (DUE + timedelta(minutes=5), DUE + timedelta(minutes=6)),
])
def test_failure_interval_outside_window_is_not_observed(start, finish):
    war = {'start': START, 'end': END}
    config = {'war_started': False, 'minutes': [60]}
    assert worker._window_checks({}, war, config, start, 'Clash', True, finished=finish) == {}



def test_accepted_lazy_send_with_rejected_completion_stops_without_followup_write(case, monkeypatch, caplog):
    from pymongo.errors import OperationFailure
    class Cache:
        async def read(self, db, **kwargs):
            return case.hosts
    monkeypatch.setattr(worker.dashboard, 'LazyHostingSnapshotCache', Cache, raising=False)
    monkeypatch.setattr(worker, 'account_links', case.links)
    case.store.ensure_indexes = AsyncMock()
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        before = deepcopy(case.store.status.rows)
        case.store.finish_delivery = AsyncMock(side_effect=OperationFailure('private validator detail', code=121))
        case.clock.current = DUE + timedelta(minutes=1)
        await asyncio.wait_for(worker.loop(case.db, case.client, case.bot), timeout=1)
        assert case.store.status.rows == before
    asyncio.run(run())
    case.store.finish_delivery.assert_awaited_once()
    case.bot.rest.create_message.assert_awaited_once()
    assert len(receipts(case)) == 1 and receipts(case)[0]['status'] == 'sending'
    assert len([r for r in caplog.records if 'BLOCKED' in r.getMessage()]) == 1
    assert 'private validator detail' not in caplog.text



@pytest.mark.parametrize('cycle,expected', [('2027-02', 0), ('2027-01', 1), (None, 1)])
def test_real_clan_war_reads_its_league_group_month(case, monkeypatch, cycle, expected):
    import coc
    def formatted(at):
        return at.strftime('%Y%m%dT%H%M%S.000Z')
    group = coc.ClanWarLeagueGroup(data={'state': 'inWar', 'season': cycle,
                                        'clans': [], 'rounds': []}, client=None) if cycle else None
    side = {'tag': TAG, 'name': 'Fixture Lazy', 'members': [
        {'tag': '#P22', 'name': 'Fixture player', 'townhallLevel': 16,
         'mapPosition': 1, 'attacks': []}]}
    raw = coc.ClanWar(data={'state': 'inWar', 'tag': '#G2Y', 'teamSize': 1,
        'startTime': formatted(START), 'endTime': formatted(END),
        'preparationStartTime': formatted(START - timedelta(days=1)),
        'clan': side, 'opponent': {**side, 'tag': '#Q2Y'}},
        client=None, clan_tag=TAG, league_group=group)
    assert not hasattr(raw, 'season') and isinstance(raw, coc.ClanWar)
    monkeypatch.setattr(reminders, 'snapshot', REAL_SNAPSHOT)
    case.client.get_current_war.return_value = raw
    asyncio.run(case.scan(DUE + timedelta(minutes=1)))
    assert case.bot.rest.create_message.await_count == expected
    if not expected:
        assert receipts(case) == []


@pytest.mark.parametrize('guard', [None, 'no_pending', 'disabled', 'newer_schedule', 'wrong_host', 'claimed', 'own', 'no_tracking', 'new_host'])
def test_restart_with_next_war_reconciles_saved_day_before_replacing_it(case, guard):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        old = deepcopy(case.store.status.rows[TAG])
        if guard == 'no_pending': case.store.status.rows[TAG]['war_pending'] = False
        if guard == 'no_tracking': case.store.status.rows[TAG].pop('miss_tracking_since')
        if guard == 'new_host': case.store.status.rows[TAG]['host_eligible'] = False
        if guard == 'own': case.store.own_reminders_enabled.return_value = {TAG}
        if guard == 'disabled':
            case.config['enabled'] = False
            case.store.settings.rows['lazy-cwl']['enabled'] = False
        if guard == 'newer_schedule':
            case.config['updated_at'] = DUE + timedelta(minutes=1)
            case.store.settings.rows['lazy-cwl']['updated_at'] = case.config['updated_at']
        if guard == 'wrong_host': case.hosts['clans'] = []
        if guard == 'claimed':
            await case.store.claim_delivery(occurrence_key(TAG, START, '60'),
                                            status='sending', clan_tag=TAG)
        case.war.update(start=START + timedelta(days=1), end=END + timedelta(days=1))
        case.clock.current = END + timedelta(minutes=30)
        clan = {'tag': TAG, 'name': 'Synthetic Lazy'}
        await worker.scan_clan(case.db, case.client, case.bot, case.links, dict(case.config), clan)
        await worker.scan_clan(case.db, case.client, case.bot, case.links, dict(case.config), clan)
        if guard != 'own':
            assert case.store.status.rows[TAG]['war_start'] == START + timedelta(days=1)
        missed = [row for row in receipts(case) if row['status'] == 'missed']
        assert len(missed) == (1 if guard is None else 0)
        if missed:
            assert missed[0]['war_start'] == START and missed[0]['war_end'] == END
            assert missed[0]['scheduled_at'] == DUE and missed[0]['reason'] == 'Not running'
        if guard == 'claimed': assert receipts(case)[0]['status'] == 'sending'
    asyncio.run(run())
    case.bot.rest.create_message.assert_not_awaited()



@pytest.mark.parametrize('failure', ['host_read', 'receipt_before_insert', 'receipt_after_insert'])
def test_rollover_preserves_old_proof_during_transient_failure_then_recovers(case, failure):
    async def run():
        await case.scan(DUE - timedelta(minutes=10))
        before = deepcopy(case.store.status.rows[TAG])
        case.war.update(start=START + timedelta(days=1), end=END + timedelta(days=1))
        at = END + timedelta(minutes=30)
        reader = AsyncMock(return_value=case.hosts)
        original_insert = case.store.deliveries.insert_one
        if failure == 'host_read':
            reader.side_effect = worker.dashboard.DashboardDurabilityError('synthetic unavailable')
        else:
            async def failed_insert(row):
                if failure == 'receipt_after_insert':
                    await original_insert(row)
                raise TimeoutError('synthetic uncertain storage')
            case.store.deliveries.insert_one = failed_insert
        assert await case.scan(at, host_reader=reader) is False
        assert case.store.status.rows[TAG] == before
        reader.side_effect = None
        case.store.deliveries.insert_one = original_insert
        await case.scan(at + timedelta(minutes=1), host_reader=reader)
        await case.scan(at + timedelta(minutes=2), host_reader=reader)
        missed = [r for r in receipts(case) if r['status'] == 'missed']
        assert len(missed) == 1
        assert missed[0]['war_start'] == START and missed[0]['scheduled_at'] == DUE
        assert missed[0]['reason'] == 'Not running'
        assert case.store.status.rows[TAG]['war_start'] == START + timedelta(days=1)
    asyncio.run(run())
    case.bot.rest.create_message.assert_not_awaited()
