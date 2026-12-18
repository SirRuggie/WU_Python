"""Fixture-only batch 358 DM tests. No Discord, credentials, or databases."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.test_strike_notices import Collection as BaseCollection
from utils.strike_dm_store import StrikeDMStore, SettingsConflict
from utils.strike_dm_service import StrikeDMService
from utils.strike_dms import render_dm
from extensions.strike_dm_delivery import HTTPStrikeDMRest, DMRejected
from utils.recruit_links import PlayerOwners
from utils.strike_store import war_key
from utils.strike_notices import MY_STRIKES_URL

NOW = datetime.now(timezone.utc)
GUILD = 123


class Collection(BaseCollection):
    def find(self, query, projection=None):
        if 'strike_ids' in query:
            from tests.test_strike_ux_backend import Cursor
            ids = query['strike_ids']['$in']
            return Cursor([r for r in self.rows.values() if r['guild_id'] == query['guild_id'] and
                           set(r['strike_ids']) & set(ids)])
        return super().find(query, projection)


def row(identity='one', member=42, **values):
    return {'_id': identity, 'guild_id': GUILD, 'player_tag': '#' + identity.upper(),
            'player_name': identity, 'clan_tag': '#P2Y', 'source': 'manual', 'kind': 'strike',
            'member_id': member, 'reason': '**reason** <@123456789012345678>',
            'occurred_at': NOW, 'expires_at': NOW + timedelta(days=60), **values}


class Tracking:
    def __init__(self):
        self.rows = {}

    async def prepare_dm(self, guild_id, war, envelope):
        key = str(guild_id) + ':' + war_key(war)
        self.rows.setdefault(key, {'_id': key, 'guild_id': guild_id, 'status': 'observing',
                                   'war': war, 'strike_dm': deepcopy(envelope)})

    async def snapshot(self, guild_id, war):
        return deepcopy(self.rows.get(str(guild_id) + ':' + war_key(war)))

    async def pending_dms(self, guild_id, after_key=None, limit=20):
        return [deepcopy(row) for key, row in sorted(self.rows.items()) if row.get('strike_dm') and
                row['status'] == 'finalized' and (not after_key or key > after_key)][:limit]

    async def dm_done(self, key):
        self.rows[key].pop('strike_dm', None)
        self.rows[key]['strike_dm_done'] = True


def fixture(rows=(), enabled=True):
    db = SimpleNamespace(clans=Collection([{'_id': 'clan', 'tag': '#P2Y', 'name': 'Clan'}]),
                         strike_records=Collection(rows))
    store = StrikeDMStore(db, settings_collection=Collection(), deliveries_collection=Collection())
    if enabled:
        store.settings.rows[str(GUILD)] = {'_id': str(GUILD), 'enabled': True, 'revision': 1}
    async def resolve(tags):
        return PlayerOwners(owners={r['player_tag']: r['member_id'] for r in db.strike_records.rows.values()
                                    if r['player_tag'] in tags and r.get('member_id')})
    service = StrikeDMService(store, SimpleNamespace(send=AsyncMock(return_value='99')), link_resolver=resolve)
    service._context = AsyncMock(return_value={'strike_limit': 4, 'clan_name': 'Clan'})
    return store, service


async def manual_attempt(service, item):
    """Direct claim/outcome unit tests start from the public post-commit enqueue."""
    receipt = await service.enqueue_manual(item)
    return await service._attempt(receipt) if receipt else None


async def drain_official(service, tracking, strikes, guild_id, war):
    await service.recover(tracking, guild_id)
    return list(service.store.deliveries.rows.values())


def test_settings_default_validation_and_stale_revision():
    async def run():
        store, _ = fixture(enabled=False)
        assert await store.get_settings(GUILD) == {'enabled': False, 'revision': 0}
        assert await store.update_settings(GUILD, True, 0, 77) == {'enabled': True, 'revision': 1}
        with pytest.raises(SettingsConflict):
            await store.update_settings(GUILD, False, 0, 77)
        with pytest.raises(ValueError):
            await store.update_settings(GUILD, 'yes', 1, 77)
    asyncio.run(run())


def test_manual_committed_escaped_and_duplicate_safe():
    async def run():
        item = row()
        store, service = fixture([item])
        before = deepcopy(store.db.strike_records.rows)
        receipts = await asyncio.gather(manual_attempt(service, item), manual_attempt(service, item))
        assert all(r['state'] == 'sent' for r in receipts)
        service.rest.send.assert_awaited_once()
        content = service.rest.send.call_args.args[2]
        assert content.startswith('## ⚠️ Strike · one · Clan')
        assert 'Added by staff · <t:' in content and '\\*\\*reason' in content
        assert '<@' not in content and '123456789012345678' not in content
        assert store.db.strike_records.rows == before
        assert (await store.status_for_strikes(GUILD, [item]))['one']['state'] == 'sent'
    asyncio.run(run())


@pytest.mark.parametrize('kind', ['exempt', 'missed', 'plan_neutral', 'mismatch', 'cwl'])
def test_non_strikes_never_send(kind):
    async def run():
        store, service = fixture([row(kind=kind)])
        assert await manual_attempt(service, row(kind=kind)) is None
        assert not store.deliveries.rows and not service.rest.send.called
    asyncio.run(run())


def test_import_and_switch_off_never_claim():
    async def run():
        for item, enabled in [(row(capture_source='clashking_import'), True),
                              (row(import_id='import'), True), (row(), False)]:
            store, service = fixture([item], enabled=enabled)
            await manual_attempt(service, item)
            assert not store.deliveries.rows and not service.rest.send.called
    asyncio.run(run())


def test_claim_restart_is_uncertain_and_never_replayed():
    async def run():
        item = row()
        store, service = fixture([item])
        receipt = await service.enqueue_manual(item)
        await store.claim_queued(receipt['_id'])
        assert (await manual_attempt(service, item))['state'] == 'uncertain'
        assert (await store.status_for_strikes(GUILD, [item]))['one']['state'] == 'uncertain'
        assert not service.rest.send.called
    asyncio.run(run())


@pytest.mark.parametrize('failure,state,reason', [(DMRejected('dms_closed'), 'not_delivered', 'dms_closed'),
    (DMRejected('left_server'), 'not_delivered', 'left_server'), (TimeoutError(), 'uncertain', None)])
def test_failures_terminal_and_no_strike_mutation(failure, state, reason):
    async def run():
        item = row()
        store, service = fixture([item])
        before = deepcopy(store.db.strike_records.rows)
        service.rest.send.side_effect = failure
        result = await manual_attempt(service, item)
        assert (result['state'], result['reason']) == (state, reason)
        await manual_attempt(service, item)
        service.rest.send.assert_awaited_once()
        assert before == store.db.strike_records.rows
    asyncio.run(run())


def test_unlinked_is_visible_but_never_attempted():
    async def run():
        item = row(member=None)
        store, service = fixture([item])
        assert (await manual_attempt(service, item))['state'] == 'skipped_unlinked'
        assert not service.rest.send.called
    asyncio.run(run())


def test_war_groups_two_accounts_for_one_member():
    async def run():
        war = {'clan_tag': '#P2Y', 'end_time': NOW, 'opponent_name': 'Opponent', 'opponent_tag': '#P2Q'}
        key = war_key(war)
        rows = [row('one', 42), row('two', 42), row('three', 43)]
        rows = [{**r, 'source': 'war', 'capture_source': 'clash_api', 'war_key': key, 'official_capture_token': f'notice-v1:{GUILD}:{key}'} for r in rows]
        store, service = fixture(rows)
        strikes = SimpleNamespace(official_strike_cohort=AsyncMock(return_value=[
            {**r, 'active_strikes': 1} for r in rows]))
        tracking = Tracking()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        receipts = await drain_official(service, tracking, strikes, GUILD, war)
        assert len(receipts) == 2 and service.rest.send.await_count == 2
        content = service.rest.send.call_args_list[0].args[2]
        assert content.startswith('## ⚠️ 2 new strikes · Clan')
        assert '> **one**' in content and '> **two**' in content
        await drain_official(service, tracking, strikes, GUILD, war)
        assert service.rest.send.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize('limit', [3, 4, 7])
def test_limit_warnings_follow_saved_limit(limit):
    for count in [limit - 2, limit - 1, limit, limit + 1]:
        content = render_dm({'strike_limit': limit, 'clan_name': 'Clan'}, [row(active_strikes=count)])
        assert ('1 more strike = removal.' in content) == (count == limit - 1)
        assert ('Strike limit reached.' in content) == (count >= limit)
        assert 'Appeal in' not in content
    content = render_dm({'strike_limit': limit, 'help_desk_channel_id': '123456789012345678'},
                        [row(active_strikes=limit-1)])
    assert 'Appeal in <#123456789012345678>.' in content


def test_transport_plain_text_mentions_off_footer_and_link():
    async def run():
        request = AsyncMock(side_effect=[{}, {'id': '456'}, {'id': '789', 'channel_id': '456'}])
        await HTTPStrikeDMRest(request).send(GUILD, 42, '## Sample')
        call = request.call_args_list[2]
        form = call.kwargs['data']
        import json
        payload = json.loads(form._fields[0][2])
        assert payload['content'] == '## Sample' and 'flags' not in payload
        assert payload['allowed_mentions']['parse'] == [] and payload['allowed_mentions']['users'] == []
        assert payload['components'][0]['components'][0]['url'] == MY_STRIKES_URL
        assert form._fields[1][0]['filename'] == 'Gold_Footer.png'
    asyncio.run(run())


def test_test_dm_actor_only_no_receipts(monkeypatch):
    async def run():
        store, service = fixture(enabled=False)
        monkeypatch.setattr('utils.strike_dm_service.warning_context', AsyncMock(return_value={'strike_limit': 4}))
        before = deepcopy(store.settings.rows)
        assert (await service.test(GUILD, 77))['state'] == 'sent'
        assert service.rest.send.call_args.args[:2] == (GUILD, 77)
        assert '1 more strike' in service.rest.send.call_args.args[2]
        assert not store.deliveries.rows and before == store.settings.rows and not store.db.strike_records.rows
    asyncio.run(run())


@pytest.mark.parametrize('phase,status,expected', [('member',404,'left_server'), ('channel',403,'dms_closed'),
    ('message',403,'dms_closed'), ('message',404,None), ('message',503,None)])
def test_transport_failure_classification_and_single_attempt(phase, status, expected):
    async def run():
        class Failure(Exception):
            pass
        error = Failure()
        error.status = status
        responses = {'member': [error], 'channel': [{}, error],
                     'message': [{}, {'id': '456'}, error]}[phase]
        request = AsyncMock(side_effect=responses)
        with pytest.raises(DMRejected if expected else Failure) as caught:
            await HTTPStrikeDMRest(request).send(GUILD, 42, '## Sample')
        if expected:
            assert caught.value.reason == expected
        assert request.await_count == len(responses)
        assert all(c.kwargs.get('allow_redirects') is False for c in request.call_args_list)
    asyncio.run(run())


def test_cancellation_is_uncertain_and_never_replayed():
    async def run():
        item = row()
        store, service = fixture([item])
        service.rest.send.side_effect = asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError):
            await manual_attempt(service, item)
        assert (await manual_attempt(service, item))['state'] == 'uncertain'
        service.rest.send.assert_awaited_once()
    asyncio.run(run())


def test_finalization_and_clan_notice_complete_when_dm_fails():
    async def run():
        from extensions.commands.strikes import _finish_official_war
        war = {'state': 'warEnded', 'type': 'regular', 'attacks_per_member': 2,
               'complete': True, 'end_time': NOW}
        tracking = SimpleNamespace(snapshot=AsyncMock(return_value={'status': 'observing', 'seen_active': True, 'end_time': NOW}),
            finalized=AsyncMock(return_value=True))
        store = SimpleNamespace(process_war=AsyncMock(return_value={}))
        notices = SimpleNamespace(prepare=AsyncMock(), after_finalized=AsyncMock())
        dms = SimpleNamespace(prepare_official=AsyncMock(side_effect=TimeoutError()), official=AsyncMock(side_effect=RuntimeError('unavailable')))
        result = await _finish_official_war(tracking, store, GUILD, war,
            notices=notices, dms=dms, already_observed=True)
        assert result == (1, 0, 0, 0)
        tracking.finalized.assert_awaited_once()
        notices.prepare.assert_awaited_once()
        notices.after_finalized.assert_awaited_once()
    asyncio.run(run())


def test_manual_enqueue_is_durable_and_restart_delivers_once():
    async def run():
        item = row()
        store, service = fixture([item])
        await service.enqueue_manual(item)
        await service.enqueue_manual(item)
        assert len(store.deliveries.rows) == 1 and not service.rest.send.called
        restarted = StrikeDMService(store, SimpleNamespace(send=AsyncMock(return_value=99)), link_resolver=service.link_resolver)
        await restarted.recover(Tracking(), GUILD)
        await restarted.recover(Tracking(), GUILD)
        restarted.rest.send.assert_awaited_once()
        assert (await store.status_for_strikes(GUILD, [item]))['one']['state'] == 'sent'
    asyncio.run(run())


def official_fixture(members=(42, 42, 43)):
    war = {'clan_tag': '#P2Y', 'end_time': NOW, 'opponent_name': 'Opponent', 'opponent_tag': '#P2Q'}
    rows = [row(str(index), member) for index, member in enumerate(members)]
    rows = [{**r, 'source': 'war', 'capture_source': 'clash_api', 'war_key': war_key(war), 'official_capture_token': f'notice-v1:{GUILD}:{war_key(war)}'} for r in rows]
    store, service = fixture(rows)
    strikes = SimpleNamespace(official_strike_cohort=AsyncMock(return_value=[
        {**r, 'active_strikes': 1} for r in rows]))
    return war, rows, store, service, strikes, Tracking()


def test_official_enrollment_before_finalization_recovers_after_restart_only():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        assert not store.deliveries.rows
        await service.recover(tracking, GUILD)
        assert not service.rest.send.called and not store.deliveries.rows
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        restarted = StrikeDMService(store, service.rest, link_resolver=service.link_resolver)
        await restarted.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2 and len(store.deliveries.rows) == 2
        await restarted.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
    asyncio.run(run())


def test_partial_group_expansion_recovers_all_recipients(monkeypatch):
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        original = store.enqueue
        count = 0
        async def broken(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError('receipt storage unavailable')
            return await original(*args, **kwargs)
        monkeypatch.setattr(store, 'enqueue', broken)
        await drain_official(service, tracking, strikes, GUILD, war)
        assert len(store.deliveries.rows) == 1 and service.rest.send.await_count == 1
        assert next(iter(tracking.rows.values())).get('strike_dm')
        monkeypatch.setattr(store, 'enqueue', original)
        await service.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2 and len(store.deliveries.rows) == 2
    asyncio.run(run())


def test_partial_delivery_restart_preserves_uncertain_and_resumes_unattempted():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture((42, 43, 44))
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        service.rest.send.side_effect = [99, asyncio.CancelledError()]
        with pytest.raises(asyncio.CancelledError):
            await drain_official(service, tracking, strikes, GUILD, war)
        assert sorted(r['state'] for r in store.deliveries.rows.values()) == ['queued', 'sent', 'uncertain']
        restarted = StrikeDMService(store, SimpleNamespace(send=AsyncMock(return_value=99)), link_resolver=service.link_resolver)
        await restarted.recover(tracking, GUILD)
        restarted.rest.send.assert_awaited_once()
        assert restarted.rest.send.call_args.args[1] == 44
        assert sorted(r['state'] for r in store.deliveries.rows.values()) == ['sent', 'sent', 'uncertain']
    asyncio.run(run())


def test_off_finalization_has_no_enrollment_or_later_backfill():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        store.settings.rows[str(GUILD)]['enabled'] = False
        await service.prepare_official(tracking, strikes, GUILD, war)
        assert not tracking.rows
        store.settings.rows[str(GUILD)].update(enabled=True, revision=2)
        await service.recover(tracking, GUILD)
        assert not store.deliveries.rows and not service.rest.send.called
    asyncio.run(run())


def test_off_reenable_never_replays_older_enrollment():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        store.settings.rows[str(GUILD)].update(enabled=True, revision=3)
        await service.recover(tracking, GUILD)
        assert not service.rest.send.called
        assert not store.deliveries.rows
        assert all('strike_dm' not in r for r in tracking.rows.values())
    asyncio.run(run())


def test_poison_receipts_do_not_starve_later_manual_delivery():
    async def run():
        item = row('zz')
        store, service = fixture([item])
        for index in range(100):
            missing = row(f'a{index:03}')
            await service._enqueue(GUILD, missing['_id'], {'strike_limit': 4}, [missing],
                                   {'enabled': True, 'revision': 1})
        await service.enqueue_manual(item)
        await service.recover(Tracking(), GUILD)
        assert not service.rest.send.called
        await service.recover(Tracking(), GUILD)
        service.rest.send.assert_awaited_once()
    asyncio.run(run())


def test_stale_queue_discard_cannot_overwrite_concurrent_claim():
    async def run():
        item = row()
        store, service = fixture([item])
        receipt = await service.enqueue_manual(item)
        async def claimed():
            await store.claim_queued(receipt['_id'])
        store.deliveries.before_write = claimed
        result = await store.discard_queued(receipt['_id'])
        assert result['state'] == 'uncertain'
        assert store.deliveries.rows[receipt['_id']]['state'] == 'claimed'
    asyncio.run(run())


def test_optional_clan_and_ticket_metadata_do_not_suppress_saved_limit(monkeypatch):
    async def run():
        store, service = fixture()
        del service._context
        store.db.clans.find_one = AsyncMock(side_effect=RuntimeError('clans unavailable'))
        store.db.strike_settings = Collection([{'_id': str(GUILD), 'strike_limit': 7}])
        monkeypatch.setattr('utils.strike_dm_service.warning_context', AsyncMock(side_effect=RuntimeError('tickets unavailable')))
        context = await service._context(GUILD, '#P2Y')
        assert context['clan_name'] is None and context['help_desk_channel_id'] is None
        assert context['strike_limit'] == 7
    asyncio.run(run())


@pytest.mark.parametrize('failure', [None, TimeoutError(), asyncio.CancelledError()])
def test_owned_sdk_lifecycle_disables_ambiguous_retries_and_always_closes(failure):
    async def run():
        from contextlib import asynccontextmanager
        from extensions.strike_dm_delivery import BotStrikeDMRest
        import hikari
        rest = SimpleNamespace(fetch_member=AsyncMock(),
            create_dm_channel=AsyncMock(return_value=SimpleNamespace(id=456)),
            create_message=AsyncMock(return_value=SimpleNamespace(id=789, channel_id=456)))
        if failure:
            rest.create_message.side_effect = failure
        class App:
            def __init__(self, **options):
                self.options = options
                self.start = AsyncMock()
                self.close = AsyncMock()
            @asynccontextmanager
            async def acquire(self, token, token_type):
                assert token == 'fixture-only-token' and token_type == hikari.TokenType.BOT
                yield rest
        apps = []
        def factory(**options):
            app = App(**options)
            apps.append(app)
            return app
        adapter = BotStrikeDMRest(token='fixture-only-token', app_factory=factory)
        if failure:
            with pytest.raises(type(failure)):
                await adapter.send(GUILD, 42, '## Fixture')
        else:
            assert await adapter.send(GUILD, 42, '## Fixture') == 789
        app = apps[0]
        app.start.assert_awaited_once()
        app.close.assert_awaited_once()
        assert app.options['max_retries'] == 0
        assert app.options['max_rate_limit'] == 15
        assert app.options['http_settings'].max_redirects is None
        assert app.options['http_settings'].timeouts.total == 15
        rest.create_message.assert_awaited_once()
        payload = rest.create_message.call_args.kwargs
        assert payload['content'] == '## Fixture' and 'flags' not in payload
        assert payload['user_mentions'] is False and payload['role_mentions'] is False
        assert payload['mentions_everyone'] is False
        assert payload['attachment'].filename == 'Gold_Footer.png'
        assert payload['components'][0].build()[0]['components'][0]['url'] == MY_STRIKES_URL
    asyncio.run(run())


def test_owned_sdk_membership_rejection_closes_without_message():
    async def run():
        from contextlib import asynccontextmanager
        from extensions.strike_dm_delivery import BotStrikeDMRest
        class Failure(Exception):
            status = 404
        rest = SimpleNamespace(fetch_member=AsyncMock(side_effect=Failure()), create_message=AsyncMock())
        class App:
            def __init__(self, **options):
                self.start, self.close = AsyncMock(), AsyncMock()
            @asynccontextmanager
            async def acquire(self, *args, **kwargs):
                yield rest
        app = App()
        adapter = BotStrikeDMRest(token='fixture-only-token', app_factory=lambda **kw: app)
        with pytest.raises(DMRejected, match='left_server'):
            await adapter.send(GUILD, 42, '## Fixture')
        app.close.assert_awaited_once()
        assert not rest.create_message.called
    asyncio.run(run())


def test_owned_sdk_total_rate_wait_is_bounded(monkeypatch):
    async def run():
        from contextlib import asynccontextmanager
        from extensions.strike_dm_delivery import BotStrikeDMRest
        original = asyncio.timeout
        limits = []
        def timeout(seconds):
            limits.append(seconds)
            return original(seconds)
        monkeypatch.setattr('extensions.strike_dm_delivery.asyncio.timeout', timeout)
        rest = SimpleNamespace(fetch_member=AsyncMock(side_effect=TimeoutError()))
        class App:
            async def start(self):
                pass
            async def close(self):
                pass
            @asynccontextmanager
            async def acquire(self, *args, **kwargs):
                yield rest
        with pytest.raises(TimeoutError):
            await BotStrikeDMRest(token='fixture-only-token', app_factory=lambda **kw: App()).send(GUILD, 42, '## Fixture')
        assert limits == [30]
    asyncio.run(run())


def test_old_manual_duplicate_cannot_enroll_after_enable():
    async def run():
        from tests.test_strike_streaks import setup, PLAYER
        db, strikes = setup()
        first = await strikes.add_manual(GUILD, PLAYER, 'reason', 77, member_id=42, request_id='same-request-358')
        repeated = await strikes.add_manual(GUILD, PLAYER, 'reason', 77, member_id=42, request_id='same-request-358')
        assert 'existing' not in first and repeated['existing'] is True
        saved = await db.strike_records.find_one({'_id': first['_id']})
        assert 'existing' not in saved
        store = StrikeDMStore(db, settings_collection=Collection([{'_id': str(GUILD), 'enabled': True, 'revision': 3}]),
                             deliveries_collection=Collection())
        service = StrikeDMService(store, SimpleNamespace(send=AsyncMock()), link_resolver=AsyncMock())
        assert await service.enqueue_manual(repeated) is None
        assert not store.deliveries.rows and not service.rest.send.called
    asyncio.run(run())


def test_off_manual_duplicate_cannot_backfill_after_enable():
    async def run():
        item = row()
        store, service = fixture([item], enabled=False)
        assert await service.enqueue_manual(item) is None
        store.settings.rows[str(GUILD)] = {'_id': str(GUILD), 'enabled': True, 'revision': 1}
        assert await service.enqueue_manual({**item, 'existing': True}) is None
        assert not store.deliveries.rows
    asyncio.run(run())


@pytest.mark.parametrize('obsolete', ['revoked', 'expired', 'transferred'])
def test_queued_obsolete_manual_never_sends_and_minimizes_outcome(obsolete):
    async def run():
        item = row()
        store, service = fixture([item])
        receipt = await service.enqueue_manual(item)
        saved = store.db.strike_records.rows[item['_id']]
        if obsolete == 'revoked':
            saved['revoked_at'] = NOW
        elif obsolete == 'expired':
            saved['expires_at'] = NOW - timedelta(seconds=1)
        else:
            saved['member_id'] = 43
        await service.recover(Tracking(), GUILD)
        result = store.deliveries.rows[receipt['_id']]
        assert result['state'] == 'not_delivered' and result['reason'] == 'strike_no_longer_active'
        assert result['omitted_strike_ids'] == [item['_id']]
        assert 'rows' not in result and 'envelope' not in result
        assert not service.rest.send.called
    asyncio.run(run())


def test_removed_account_is_omitted_but_other_group_account_sends():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture((42, 42))
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        store.db.strike_records.rows[rows[0]['_id']]['revoked_at'] = NOW
        await service.recover(tracking, GUILD)
        service.rest.send.assert_awaited_once()
        content = service.rest.send.call_args.args[2]
        assert content.startswith('## ⚠️ Strike · 1 · Clan')
        receipt = next(iter(store.deliveries.rows.values()))
        assert receipt['listed_strike_ids'] == [rows[1]['_id']]
        assert receipt['omitted_strike_ids'] == [rows[0]['_id']]
        statuses = await store.status_for_strikes(GUILD, rows)
        assert statuses[rows[0]['_id']]['state'] == 'not_delivered'
        assert statuses[rows[1]['_id']]['state'] == 'sent'
        assert 'rows' not in receipt and 'envelope' not in receipt
    asyncio.run(run())


def test_slash_manual_handoff_only_enqueues(monkeypatch):
    async def run():
        from extensions.commands import strikes as commands
        service = SimpleNamespace(enqueue_manual=AsyncMock(), manual=AsyncMock())
        monkeypatch.setattr(commands, 'dm_service', lambda *args: service)
        await commands.manual_dm(None, row())
        service.enqueue_manual.assert_awaited_once()
        assert not service.manual.called
    asyncio.run(run())


def test_finalization_only_enrolls_and_never_sends_discord():
    async def run():
        from extensions.commands.strikes import _finish_official_war
        war = {'state': 'warEnded', 'type': 'regular', 'attacks_per_member': 2, 'complete': True, 'end_time': NOW}
        tracking = SimpleNamespace(snapshot=AsyncMock(return_value={'status': 'observing', 'seen_active': True, 'end_time': NOW}),
                                   finalized=AsyncMock(return_value=True))
        store = SimpleNamespace(process_war=AsyncMock(return_value={}))
        dms = SimpleNamespace(prepare_official=AsyncMock(), official=AsyncMock())
        assert await _finish_official_war(tracking, store, GUILD, war, dms=dms, already_observed=True) == (1, 0, 0, 0)
        dms.prepare_official.assert_awaited_once()
        assert not dms.official.called
    asyncio.run(run())


@pytest.mark.parametrize('ownership', ['transferred', 'unlinked', 'unavailable', 'conflict', 'exception'])
def test_deferred_current_ownership_is_checked_without_retargeting(ownership):
    async def run():
        item = row()
        store, service = fixture([item])
        receipt = await service.enqueue_manual(item)
        if ownership == 'exception':
            service.link_resolver = AsyncMock(side_effect=RuntimeError('provider unavailable'))
        else:
            result = PlayerOwners(owners={item['player_tag']: 43} if ownership == 'transferred' else {},
                unavailable=ownership == 'unavailable', conflicts={item['player_tag']} if ownership == 'conflict' else set())
            service.link_resolver = AsyncMock(return_value=result)
        await service.recover(Tracking(), GUILD)
        service.link_resolver.assert_awaited_once_with([item['player_tag']])
        assert not service.rest.send.called
        result = store.deliveries.rows[receipt['_id']]
        if ownership in ('transferred', 'unlinked'):
            assert result['state'] == 'not_delivered' and 'rows' not in result
        else:
            assert result['state'] == 'queued' and 'rows' in result
    asyncio.run(run())


def test_membership_403_is_generic_refusal_not_closed_dms():
    async def run():
        class Failure(Exception):
            status = 403
        request = AsyncMock(side_effect=Failure())
        with pytest.raises(DMRejected, match='failed'):
            await HTTPStrikeDMRest(request).send(GUILD, 42, '## Fixture')
        request.assert_awaited_once()
    asyncio.run(run())


def test_sdk_wrong_confirmed_channel_is_uncertain_and_no_repeat():
    async def run():
        from contextlib import asynccontextmanager
        from extensions.strike_dm_delivery import BotStrikeDMRest
        from extensions.strike_notice_delivery import NoticeUncertain
        rest = SimpleNamespace(fetch_member=AsyncMock(), create_dm_channel=AsyncMock(return_value=SimpleNamespace(id=456)),
            create_message=AsyncMock(return_value=SimpleNamespace(id=789, channel_id=999)))
        class App:
            def __init__(self):
                self.close = AsyncMock()
            async def start(self):
                pass
            @asynccontextmanager
            async def acquire(self, *args, **kwargs):
                yield rest
        app = App()
        with pytest.raises(NoticeUncertain):
            await BotStrikeDMRest(token='fixture-only-token', app_factory=lambda **kw: app).send(GUILD, 42, '## Fixture')
        app.close.assert_awaited_once()
        rest.create_message.assert_awaited_once()
    asyncio.run(run())


def test_off_before_snapshot_expansion_creates_no_receipt():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        store.settings.rows[str(GUILD)].update(enabled=False, revision=2)
        await service.recover(tracking, GUILD)
        assert not store.deliveries.rows and not service.rest.send.called
        assert all('strike_dm' not in r for r in tracking.rows.values())
        store.settings.rows[str(GUILD)].update(enabled=True, revision=3)
        await service.recover(tracking, GUILD)
        assert not store.deliveries.rows and not service.rest.send.called
    asyncio.run(run())


def test_switch_off_during_committed_manual_read_does_not_enqueue():
    async def run():
        item = row()
        store, service = fixture([item])
        find_committed = store.db.strike_records.find_one
        async def read_committed(query):
            committed = await find_committed(query)
            store.settings.rows[str(GUILD)].update(enabled=False, revision=2)
            return committed
        store.db.strike_records.find_one = read_committed
        assert await service.enqueue_manual(item) is None
        assert not store.deliveries.rows
    asyncio.run(run())


def test_switch_off_during_deferred_manual_context_cannot_send():
    async def run():
        item = row()
        store, service = fixture([item])
        queued = await service.enqueue_manual(item)
        assert queued['state'] == 'queued'
        async def context(*args):
            store.settings.rows[str(GUILD)].update(enabled=False, revision=2)
            return {'strike_limit': 4}
        service._context = context
        await service.recover(Tracking(), GUILD)
        receipt = store.deliveries.rows[queued['_id']]
        assert (receipt['state'], receipt['reason']) == ('not_delivered', 'settings_changed')
        assert not service.rest.send.called
    asyncio.run(run())


@pytest.mark.parametrize('change', ['missing', 'neutral', 'imported'])
def test_restart_terminalizes_disappeared_or_ineligible_manual_intent(change):
    async def run():
        item = row()
        store, service = fixture([item])
        receipt = await service.enqueue_manual(item)
        if change == 'missing':
            del store.db.strike_records.rows[item['_id']]
        elif change == 'neutral':
            store.db.strike_records.rows[item['_id']]['kind'] = 'plan_neutral'
        else:
            store.db.strike_records.rows[item['_id']]['import_id'] = 'import-fixture'
        restarted = StrikeDMService(store, service.rest, link_resolver=service.link_resolver)
        await restarted.recover(Tracking(), GUILD)
        result = store.deliveries.rows[receipt['_id']]
        assert result['state'] == 'not_delivered' and result['reason'] == 'strike_no_longer_active'
        assert result['omitted_strike_ids'] == [item['_id']]
        assert 'rows' not in result and 'envelope' not in result
        assert not service.rest.send.called
    asyncio.run(run())


def test_expanded_war_intent_survives_snapshot_expiry_without_reenrollment():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        resolver = service.link_resolver
        service.link_resolver = AsyncMock(return_value=PlayerOwners(unavailable=True))
        await service.recover(tracking, GUILD)
        assert len(store.deliveries.rows) == 2
        assert all(r['state'] == 'queued' for r in store.deliveries.rows.values())
        assert not service.rest.send.called
        assert all('strike_dm' not in snapshot for snapshot in tracking.rows.values())
        # The retained ledger rows remain active after snapshot TTL expiry. The
        # already expanded outbox is the finalized intent; no history scan occurs.
        tracking.rows.clear()
        tracking.snapshot = AsyncMock(side_effect=AssertionError('must not require an expired snapshot'))
        restarted = StrikeDMService(store, service.rest, link_resolver=resolver)
        await restarted.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
        assert all(r['state'] == 'sent' for r in store.deliveries.rows.values())
        assert all('rows' not in r and 'envelope' not in r for r in store.deliveries.rows.values())
        assert not tracking.snapshot.called
        await restarted.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
    asyncio.run(run())


def test_prefinal_enrollment_is_one_settings_read_and_snapshot_cas_only():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        war['members'] = [{'name': 'large roster fixture'}] * 125
        store.get_settings = AsyncMock(wraps=store.get_settings)
        store.db.strike_records.find = AsyncMock(side_effect=AssertionError('no prefinal record read'))
        store.db.strike_records.find_one = AsyncMock(side_effect=AssertionError('no prefinal record read'))
        store.db.strike_records.count_documents = AsyncMock(side_effect=AssertionError('no prefinal totals'))
        service._context = AsyncMock(side_effect=AssertionError('no prefinal metadata'))
        strikes.official_strike_cohort.side_effect = AssertionError('no prefinal cohort')
        tracking.prepare_dm = AsyncMock(wraps=tracking.prepare_dm)
        envelope = await service.prepare_official(tracking, strikes, GUILD, war)
        store.get_settings.assert_awaited_once_with(GUILD)
        tracking.prepare_dm.assert_awaited_once()
        assert set(envelope) == {'guild_id', 'config', 'war'}
        assert 'members' not in envelope['war']
        assert not store.db.strike_records.find.called and not store.db.strike_records.find_one.called
        assert not strikes.official_strike_cohort.called and not service._context.called
        assert not store.deliveries.rows
    asyncio.run(run())


def test_failed_cohort_expansion_preserves_finalized_marker_for_restart(monkeypatch):
    async def run():
        from utils.strike_store import StrikeService
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        original = StrikeService.official_strike_rows
        monkeypatch.setattr(StrikeService, 'official_strike_rows', AsyncMock(side_effect=TimeoutError('slow cohort read')))
        await service.recover(tracking, GUILD)
        assert all(snapshot.get('strike_dm') for snapshot in tracking.rows.values())
        assert not store.deliveries.rows and not service.rest.send.called
        monkeypatch.setattr(StrikeService, 'official_strike_rows', original)
        restarted = StrikeDMService(store, service.rest, link_resolver=service.link_resolver)
        restarted._context = service._context
        await restarted.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
        assert all('strike_dm' not in snapshot for snapshot in tracking.rows.values())
    asyncio.run(run())


def test_failed_batched_totals_remain_queued_and_resume_current_counts(monkeypatch):
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        original = store.db.strike_records.find
        def failed_counts(query, *args):
            if 'expires_at' in query:
                raise TimeoutError('active totals unavailable')
            return original(query, *args)
        monkeypatch.setattr(store.db.strike_records, 'find', failed_counts)
        await service.recover(tracking, GUILD)
        assert all(r['state'] == 'queued' for r in store.deliveries.rows.values())
        assert not service.rest.send.called
        monkeypatch.setattr(store.db.strike_records, 'find', original)
        extra = row('extra', member=42, player_tag=rows[0]['player_tag'])
        store.db.strike_records.rows['extra'] = extra
        await service.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
        assert 'Active strikes: **2 of 4**' in service.rest.send.call_args_list[0].args[2]
    asyncio.run(run())


def test_finalized_expansion_uses_only_exact_official_capture_token():
    async def run():
        war, rows, store, service, strikes, tracking = official_fixture()
        for index, changes in enumerate([{'official_capture_token': 'other-capture'},
                                        {'capture_source': 'clashking_import'}, {'import_id': 'import'}]):
            other = {**rows[0], '_id': f'foreign-{index}', 'player_tag': f'#FOREIGN{index}', **changes}
            store.db.strike_records.rows[other['_id']] = other
        await service.prepare_official(tracking, strikes, GUILD, war)
        for snapshot in tracking.rows.values():
            snapshot['status'] = 'finalized'
        await service.recover(tracking, GUILD)
        assert service.rest.send.await_count == 2
        assert {identity for receipt in store.deliveries.rows.values() for identity in receipt['strike_ids']} == {r['_id'] for r in rows}
    asyncio.run(run())
