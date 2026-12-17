import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bson.int64 import Int64
import hikari
import pytest

from extensions.tasks.th_upgrade_alerts import UpgradeAlertWorker
from utils import constants
from utils.account_links import LinksUnavailable
from utils.player_activity_polling import TownHallUpgrade


class Store:
    def __init__(self, mongo):
        self.claims = set()
        self.sent = []
        self.failed = []
        self.suppressed = []

    @staticmethod
    def key(event):
        return f'{event.player_tag}:{event.town_hall}'

    @staticmethod
    def nonce(event):
        return 'stable-fixture-nonce'

    async def active_fwa_clan(self, clan_tag):
        return {"tag": clan_tag, "type": "FWA"}

    async def event_enabled(self, event):
        return True

    async def claim(self, event, channel_id, ping_kind, *, ping_reason=None):
        key = self.key(event)
        if key in self.claims:
            return False
        self.claims.add(key)
        return True

    async def mark_sent(self, event, message_id):
        self.sent.append(message_id)

    async def mark_suppressed(self, event):
        self.suppressed.append(self.key(event))

    async def mark_failed(self, event):
        self.failed.append(self.key(event))


def setup(monkeypatch, *, owners=None, channel_id=123):
    monkeypatch.setattr(constants, 'FWA_REP_ROLE_ID', 456, raising=False)
    event = TownHallUpgrade(player_tag='#PYL', player_name='Player', clan_tag='#QQQ',
        clan_name='Clan', channel_id=channel_id, town_hall=16, player={})
    domain = SimpleNamespace(ThUpgradeAlertStore=Store,
        remaining_upgrades=lambda *args: 19.83, upgrade_base=lambda level: None,
        build_alert=lambda *args, **kwargs: ['fixture-components'])
    rest = SimpleNamespace(fetch_member=AsyncMock(return_value=SimpleNamespace(id=789)),
        fetch_channel=AsyncMock(return_value=SimpleNamespace(id=123,
            guild_id=constants.WARRIORS_UNITED_GUILD_ID, type=hikari.ChannelType.GUILD_TEXT)),
        create_message=AsyncMock(return_value=SimpleNamespace(id=999)))
    now = [0]
    worker = UpgradeAlertWorker(None, None, rest, domain=domain,
        owners=owners or AsyncMock(return_value={'#PYL': {'789'}}), clock=lambda: now[0])
    return worker, rest, event, now


def test_linked_user_and_duplicate(monkeypatch):
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        worker.enqueue(event)
        worker.enqueue(event)
        await worker.tick()
        worker.enqueue(event)
        await worker.tick()
        assert rest.create_message.await_count == 1
        kwargs = rest.create_message.await_args.kwargs
        assert kwargs['user_mentions'] == [789]
        assert kwargs['role_mentions'] is False
        assert kwargs['mentions_everyone'] is False
        assert kwargs['nonce'] == 'stable-fixture-nonce'
        assert worker.store.sent == [999]
    asyncio.run(check())


def test_bson_channel_is_normalized_for_claim_fetch_and_send(monkeypatch):
    async def check():
        channel_id = Int64(889892199188291664)
        worker, rest, event, _ = setup(monkeypatch, channel_id=channel_id)
        rest.fetch_channel.return_value.id = int(channel_id)
        claim = AsyncMock(wraps=worker.store.claim)
        worker.store.claim = claim

        worker.enqueue(event)
        assert len(worker.queue) == 1
        queued = worker.queue[0][2]
        assert queued.channel_id == channel_id
        assert type(queued.channel_id) is int
        assert event.channel_id is channel_id
        await worker.tick()

        rest.fetch_channel.assert_awaited_once_with(int(channel_id))
        assert type(rest.fetch_channel.await_args.args[0]) is int
        claim.assert_awaited_once_with(queued, int(channel_id), 'user', ping_reason=None)
        assert type(claim.await_args.args[1]) is int
        assert rest.create_message.await_count == 1
        assert rest.create_message.await_args.kwargs['channel'] == int(channel_id)
        assert type(rest.create_message.await_args.kwargs['channel']) is int
        assert worker.store.sent == [999]
    asyncio.run(check())


def test_unlinked_or_conflicting_owner_uses_role(monkeypatch):
    async def check():
        worker, rest, event, _ = setup(monkeypatch, owners=AsyncMock(return_value={}))
        worker.enqueue(event)
        await worker.tick()
        rest.fetch_member.assert_not_awaited()
        kwargs = rest.create_message.await_args.kwargs
        assert kwargs['user_mentions'] is False
        assert kwargs['role_mentions'] == [456]
        assert kwargs['mentions_everyone'] is False
    asyncio.run(check())


def test_confirmed_absent_member_uses_role_without_retry(monkeypatch):
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        rest.fetch_member.side_effect = hikari.NotFoundError(url='fixture', headers={}, raw_body=b'')
        worker.enqueue(event)
        await worker.tick()
        assert rest.create_message.await_args.kwargs['role_mentions'] == [456]
        assert not worker.queue
    asyncio.run(check())


@pytest.mark.parametrize('with_base', [False, True])
@pytest.mark.parametrize('reason,expected_line', [
    ('no_link', '**Not linked to a Discord account.**'),
    ('multiple_owners', '**Linked to two Discord users.**'),
    ('owner_not_in_server', '**Linked Discord user is not in this server.**'),
    ('lookup_failed', '**Link check failed.**'),
    (None, None),
])
def test_real_alert_reason_and_durable_claim(monkeypatch, with_base, reason, expected_line):
    from utils import th_upgrade_alerts as domain

    async def check():
        candidates = {} if reason == 'no_link' else {'#PYL': {'789'}}
        if reason == 'multiple_owners':
            candidates['#PYL'] = {'789', '987', '654'}
        owners = AsyncMock(return_value=candidates)
        if reason == 'lookup_failed':
            owners.side_effect = LinksUnavailable()
        worker, rest, event, now = setup(monkeypatch, owners=owners)
        if reason == 'owner_not_in_server':
            rest.fetch_member.side_effect = hikari.NotFoundError(url='fixture', headers={}, raw_body=b'')
        base = {'friendly_name': 'Town Hall 16 Non-merged', 'level': 16,
                'war_image': '', 'active_image': '', 'upgrade_notes': 'Fixture notes',
                'link': 'https://link.clashofclans.com/en?action=OpenLayout&id=fixture'}
        worker.domain.build_alert = domain.build_alert
        worker.domain.upgrade_base = lambda _: base if with_base else None
        collection = SimpleNamespace(insert_one=AsyncMock(), update_one=AsyncMock())
        store = domain.ThUpgradeAlertStore(SimpleNamespace(th_upgrade_alerts=collection))
        store.active_fwa_clan = AsyncMock(return_value=True)
        store.event_enabled = AsyncMock(return_value=True)
        worker.store = store
        worker.enqueue(event)
        await worker.tick()
        if reason == 'lookup_failed':
            collection.insert_one.assert_not_awaited()
            rest.create_message.assert_not_awaited()
            assert worker.queue[0][0] == 300
            now[0] = 300
            await worker.tick()
            assert owners.await_count == 2
        else:
            assert not worker.queue
        row = collection.insert_one.await_args.args[0]
        assert row['ping_reason'] == reason
        assert row['ping_kind'] == ('user' if reason is None else 'rep_role')
        kwargs = rest.create_message.await_args.kwargs
        payload = [part.build()[0] for part in kwargs['components']]
        assert payload[0] == {'type': 10, 'content': '<@789>' if reason is None else '<@&456>'}
        if expected_line is None:
            assert payload[1]['type'] == 17
            assert not any(line in str(payload) for line in domain.PING_REASONS.values())
        else:
            assert payload[1] == {'type': 10, 'content': expected_line}
            assert payload[2]['type'] == 17
            assert str(payload).count(expected_line) == 1
            assert '<@' not in expected_line
        containers = [part for part in payload if part['type'] == 17]
        assert len(containers) == (3 if with_base else 2)
        assert containers[-1]['components'][-2]['content'] == '-# Clan'
        assert containers[-1]['components'][-1]['items'][0]['media']['url'] == 'attachment://Gold_Footer.png'
        assert kwargs['user_mentions'] == ([789] if reason is None else False)
        assert kwargs['role_mentions'] == (False if reason is None else [456])
        assert kwargs['mentions_everyone'] is False
        assert kwargs['nonce'] == store.nonce(event)
        if reason in ('no_link', 'multiple_owners', 'lookup_failed'):
            rest.fetch_member.assert_not_awaited()
        else:
            rest.fetch_member.assert_awaited_once()
    asyncio.run(check())


@pytest.mark.parametrize('failure', [LinksUnavailable(), RuntimeError('private upstream text')])
def test_lookup_retry_then_role_with_other_events_unblocked(monkeypatch, failure):
    async def check():
        worker, rest, event, now = setup(monkeypatch, owners=AsyncMock(side_effect=failure))
        worker.enqueue(event)
        await worker.tick()
        rest.create_message.assert_not_awaited()
        assert worker.queue[0][0] == 300
        other = replace(event, player_tag='#PYP')
        worker.enqueue(other)
        assert len(worker.queue) == 2
        now[0] = 299
        await worker.tick()
        rest.create_message.assert_not_awaited()
        now[0] = 600
        await worker.tick()
        assert rest.create_message.await_count == 2
        assert rest.create_message.await_args.kwargs['role_mentions'] == [456]
    asyncio.run(check())


def test_non404_member_error_retries_then_recovers_user(monkeypatch):
    async def check():
        worker, rest, event, now = setup(monkeypatch)
        rest.fetch_member.side_effect = [RuntimeError('private'), SimpleNamespace(id=789)]
        worker.enqueue(event)
        await worker.tick()
        now[0] = 300
        await worker.tick()
        assert rest.create_message.await_args.kwargs['user_mentions'] == [789]
        assert rest.fetch_member.await_count == 2
    asyncio.run(check())


@pytest.mark.parametrize('channel_id', [None, '123', True, 0, -1])
def test_invalid_channel_warns_once_without_raw_values(monkeypatch, caplog, channel_id):
    worker, rest, event, _ = setup(monkeypatch, channel_id=channel_id)
    worker.enqueue(event)
    worker.enqueue(event)
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage() == 'Town Hall upgrade alert destination unavailable'
    assert not worker.queue
    rest.fetch_channel.assert_not_awaited()


def test_wrong_guild_or_nonmessage_channel_never_claims(monkeypatch):
    async def check():
        for changes in ({'guild_id': 999}, {'type': hikari.ChannelType.GUILD_FORUM}, {'id': 999}):
            worker, rest, event, _ = setup(monkeypatch)
            for name, value in changes.items():
                setattr(rest.fetch_channel.return_value, name, value)
            worker.enqueue(event)
            await worker.tick()
            assert not worker.store.claims
            rest.create_message.assert_not_awaited()
    asyncio.run(check())


@pytest.mark.parametrize('failure', [TimeoutError(), RuntimeError('private'), asyncio.CancelledError()])
def test_uncertain_delivery_never_resends(monkeypatch, failure, caplog):
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        rest.create_message.side_effect = failure
        worker.enqueue(event)
        if isinstance(failure, asyncio.CancelledError):
            with pytest.raises(asyncio.CancelledError):
                await worker.tick()
        else:
            await worker.tick()
        worker.enqueue(event)
        await worker.tick()
        assert rest.create_message.await_count == 1
        assert worker.store.claims == {'#PYL:16'}
        assert worker.store.failed == []
        assert 'private' not in caplog.text
    asyncio.run(check())


def test_restart_with_existing_claim_does_not_send(monkeypatch):
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        worker.store.claims.add(worker.store.key(event))
        worker.enqueue(event)
        await worker.tick()
        rest.create_message.assert_not_awaited()
    asyncio.run(check())


def test_confirmed_rejection_marks_failed(monkeypatch):
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        rest.create_message.side_effect = hikari.ForbiddenError(url='fixture', headers={}, raw_body=b'')
        worker.enqueue(event)
        await worker.tick()
        assert worker.store.failed == ['#PYL:16']
        worker.enqueue(event)
        await worker.tick()
        assert rest.create_message.await_count == 1
    asyncio.run(check())


def test_type_flip_during_preparation_does_not_claim_and_resumes(monkeypatch):
    from utils.clan_directory import AWAITING, is_active_clan
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        row = {'type': 'FWA'}
        async def active(_):
            return row if is_active_clan(row) and row['type'] == 'FWA' else None
        worker.store.active_fwa_clan = active
        channel = rest.fetch_channel.return_value
        async def flip_before_claim(*_):
            row['type'] = AWAITING
            return channel
        rest.fetch_channel.side_effect = flip_before_claim
        await worker.deliver(event, 0)
        assert not worker.store.claims
        rest.create_message.assert_not_awaited()
        row['type'] = 'FWA'
        rest.fetch_channel.side_effect = None
        await worker.deliver(event, 0)
        rest.create_message.assert_awaited_once()
        assert len(worker.store.claims) == 1
    asyncio.run(check())


def test_type_flip_after_durable_claim_can_finish(monkeypatch):
    from utils.clan_directory import AWAITING, is_active_clan
    async def check():
        worker, rest, event, _ = setup(monkeypatch)
        row = {'type': 'FWA'}
        async def active(_):
            return row if is_active_clan(row) and row['type'] == 'FWA' else None
        worker.store.active_fwa_clan = active
        original = worker.store.claim
        async def claim_then_flip(*args, **kwargs):
            result = await original(*args, **kwargs)
            row['type'] = AWAITING
            return result
        worker.store.claim = claim_then_flip
        await worker.deliver(event, 0)
        rest.create_message.assert_awaited_once()
        assert len(worker.store.claims) == 1 and not worker.store.suppressed
    asyncio.run(check())
