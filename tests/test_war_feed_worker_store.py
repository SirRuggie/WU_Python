"""War-feed delivery regressions; all persistence and transport are fixture doubles."""
import asyncio
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import sys

import hikari
import pytest
from pymongo.errors import DuplicateKeyError

from utils import war_feed_store as storage
from utils import war_feed as official_feed
from utils.war_feed_store import WarFeedStore, SettingsConflict, board_key, health, validate
from extensions.tasks import war_feed as worker
from test_war_feed import official_war

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CHANNEL = '123456789012345678'
CONFIG = {'_id': '#P0Y', 'enabled': True, 'channel_id': CHANNEL, 'cwl_channel_id': '',
          'version': 1, 'updated_at': NOW}


class Rows:
    def __init__(self):
        self.rows = {}
        self.create_index = AsyncMock()
        self.writes = 0

    def matches(self, row, query):
        for key, expected in query.items():
            if isinstance(expected, dict):
                if '$exists' in expected and (key in row) != expected['$exists']:
                    return False
            elif row.get(key) != expected:
                return False
        return True

    async def find_one(self, query, projection=None):
        return next((deepcopy(row) for row in self.rows.values() if self.matches(row, query)), None)

    async def insert_one(self, row):
        if row['_id'] in self.rows:
            raise DuplicateKeyError('fixture duplicate')
        self.rows[row['_id']] = deepcopy(row)
        self.writes += 1
        return NS(inserted_id=row['_id'])

    async def replace_one(self, query, row):
        before = await self.find_one(query)
        if before is None:
            return NS(matched_count=0)
        self.rows[row['_id']] = deepcopy(row)
        self.writes += 1
        return NS(matched_count=1)

    async def update_one(self, query, update, upsert=False):
        row = await self.find_one(query)
        created = row is None
        if created:
            if not upsert:
                return NS(matched_count=0, upserted_id=None)
            if query['_id'] in self.rows:
                raise DuplicateKeyError('fixture conflict')
            row = {'_id': query['_id']}
        row.update(deepcopy(update.get('$set', {})))
        for key, value in update.get('$inc', {}).items():
            row[key] = row.get(key, 0) + value
        self.rows[row['_id']] = row
        self.writes += 1
        return NS(matched_count=int(not created), upserted_id=row['_id'] if created else None)

    async def find_one_and_update(self, query, update, **kwargs):
        await self.update_one(query, update, upsert=kwargs.get("upsert", False))
        return await self.find_one(query)


@pytest.fixture
def env(monkeypatch):
    rows = {}
    monkeypatch.setattr(storage, 'collection', lambda db, name: rows.setdefault(name, Rows()))
    db = NS(clans=NS(find_one=AsyncMock(return_value={'tag': '#P0Y', 'name': 'Fixture'})))
    store = WarFeedStore(db)
    store.settings.rows['#P0Y'] = deepcopy(CONFIG)
    bot = NS(rest=NS(fetch_channel=AsyncMock(return_value=NS(
        guild_id=worker.WARRIORS_UNITED_GUILD_ID, type=hikari.ChannelType.GUILD_TEXT)),
        create_message=AsyncMock(side_effect=lambda *args, **kwargs: NS(id=100 + len(store.boards.rows))),
        edit_message=AsyncMock()))
    feed = NS(render_board=lambda snap, opponent=None: snap['payloads'], serialize_board=lambda parts: parts,
              snapshot=lambda war, tag: war, opponent_card=lambda clan: clan)
    monkeypatch.setitem(sys.modules, 'utils.war_feed', feed)
    import utils
    monkeypatch.setattr(utils, 'war_feed', feed, raising=False)
    monkeypatch.setattr(worker, '_channel_locks', {})
    monkeypatch.setattr(worker, '_map_position_warnings', OrderedDict())
    return store, db, bot


def snap(**extra):
    return {'tag': '#P0Y', 'start': NOW, 'state': 'inWar', 'is_cwl': False, 'war_tag': '',
            'attacks': [], 'payloads': [['header', 'attack-one']], 'opponent_tag': '#Y0P', **extra}


def run(coro):
    return asyncio.run(coro)


def test_settings_validation_and_default_off():
    assert storage.settings() == {'enabled': False, 'channel_id': '', 'cwl_channel_id': ''}
    assert validate(storage.settings()) == storage.settings()
    for value in ({}, {'enabled': 1, 'channel_id': CHANNEL, 'cwl_channel_id': ''},
                  {'enabled': True, 'channel_id': '', 'cwl_channel_id': ''},
                  {'enabled': False, 'channel_id': '@everyone', 'cwl_channel_id': ''}):
        with pytest.raises(ValueError):
            validate(value)


def test_settings_cas_prevents_lost_update_and_first_save_race(env):
    store, _, _ = env
    async def check():
        values = storage.settings(CONFIG)
        await store.save_settings('#P0Y', CONFIG, values, 'fixture')
        with pytest.raises(SettingsConflict):
            await store.save_settings('#P0Y', CONFIG, values, 'fixture')
        with pytest.raises(SettingsConflict):
            await store.save_settings('#P0Y', None, values, 'fixture')
        assert (await store.get_settings('#P0Y'))['version'] == 2
    run(check())


def test_indexes_permanent_and_idempotent(env):
    store, _, _ = env
    async def check():
        await store.ensure_indexes()
        await store.ensure_indexes()
        assert store.settings.create_index.await_count == 2
        assert store.boards.create_index.await_args.kwargs == {'name': 'clan_board_history'}
    run(check())


def test_board_unique_key_claim_cas_wrong_receipt_and_restart(env):
    store, _, _ = env
    async def check():
        first, second = await asyncio.gather(store.ensure_board(snap(), CHANNEL, {}),
                                             store.ensure_board(snap(), CHANNEL, {}))
        assert first['_id'] == second['_id'] and len(store.boards.rows) == 1
        key = first['_id']
        guard = await store.acquire_guard(key, snap(), await store.next_scan("#P0Y"))
        a, b = await asyncio.gather(store.claim_part(key, 0, 'a', guard=guard), store.claim_part(key, 0, 'a', guard=guard))
        assert sum(bool(value) for value in (a, b)) == 1
        assert await store.claim_part(key, 1, 'b', guard=guard) is None
        assert await store.finish_part(key, 0, 'wrong', guard=guard, state='sent', message_id=1) is None
        assert await store.claim_part(key, 0, 'a', guard=guard) is None
        assert (await store.get_board(key))['parts'][0]['state'] == 'sending'
    run(check())


def test_status_identity_throttle_liveness_and_old_scan(env):
    store, _, _ = env
    async def check():
        for minute in range(60):
            now = NOW + timedelta(minutes=minute)
            await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
                                      checked_at=now, error=None, detail='Tracking')
            assert health(CONFIG, await store.get_status('#P0Y'), None, now)[0] == 'tracking'
        assert store.status.writes == 30
        assert not await store.record_status('#P0Y', settings_updated_at=NOW,
            settings_version=0, checked_at=NOW + timedelta(hours=1), error='Failure')
        assert not await store.record_status('#P0Y', settings_updated_at=NOW,
            settings_version=1, checked_at=NOW, error='Failure')
        assert await store.record_status('#P0Y', settings_updated_at=NOW,
            settings_version=1, checked_at=NOW + timedelta(minutes=59, seconds=1), error='Maintenance')
        assert health(CONFIG, await store.get_status('#P0Y'), None,
                      NOW + timedelta(minutes=59, seconds=1))[0] == 'maintenance'
    run(check())


@pytest.mark.parametrize('age,expected', [(180, 'tracking'), (181, 'attention'), (-61, 'attention')])
def test_health_stale_boundary(age, expected):
    status = {'checked_at': NOW, 'settings_updated_at': NOW, 'settings_version': 1}
    assert health(CONFIG, status, None, NOW + timedelta(seconds=age))[0] == expected


def test_first_unchanged_attack_new_part_and_no_mentions(env):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert bot.rest.create_message.await_count == 1
        bot.rest.edit_message.assert_not_awaited()
        changed = snap(payloads=[['new-header', 'attack-two'], ['attack-26']])
        await worker.publish_board(store, bot, CONFIG, changed, {})
        await worker.publish_board(store, bot, CONFIG, changed, {})
        assert bot.rest.create_message.await_count == 2
        assert bot.rest.edit_message.await_count == 1
        for call in bot.rest.create_message.await_args_list + bot.rest.edit_message.await_args_list:
            assert call.kwargs['mentions_everyone'] is False
            assert call.kwargs['role_mentions'] is False
            assert call.kwargs['user_mentions'] is False
    run(check())


def test_concurrent_scans_create_one_board_and_read_opponent_once(env):
    store, _, bot = env
    client = NS(get_clan=AsyncMock(return_value={'level': 10}))
    async def check():
        await asyncio.gather(*(worker.publish_board(store, bot, CONFIG, snap(), client=client) for _ in range(2)))
        assert len(store.boards.rows) == 1
        bot.rest.create_message.assert_awaited_once()
        client.get_clan.assert_awaited_once_with('#Y0P')
    run(check())


@pytest.mark.parametrize('state', ['sending', 'unconfirmed', 'failed', 'editing'])
def test_restart_or_uncertain_claim_never_resends(env, state):
    store, _, bot = env
    async def check():
        board = await store.ensure_board(snap(), CHANNEL, {})
        guard = await store.acquire_guard(board['_id'], snap(), await store.next_scan('#P0Y'))
        claim = await store.claim_part(board['_id'], 0, 'old', guard=guard)
        await store.begin_attempt(board['_id'], 0, claim['token'], guard=guard)
        store.boards.rows[board['_id']]['parts'][0]['state'] = state
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        bot.rest.create_message.assert_not_awaited()
        bot.rest.edit_message.assert_not_awaited()
        assert health(CONFIG, None, await store.get_board(board['_id']), NOW)[0] == 'attention'
    run(check())


def test_timeout_is_unconfirmed_never_retried(env):
    store, _, bot = env
    bot.rest.create_message.side_effect = TimeoutError('fixture transport')
    async def check():
        with pytest.raises(TimeoutError):
            await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert (await store.get_board(board_key(snap())))['parts'][0]['state'] == 'unconfirmed'
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert bot.rest.create_message.await_count == 1
    run(check())


def test_deleted_board_reposts_once_then_attention(env):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        bot.rest.edit_message.side_effect = hikari.NotFoundError('fixture', {}, b'', 'missing')
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['changed']]), {})
        assert bot.rest.create_message.await_count == 2
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['changed again']]), {})
        assert bot.rest.create_message.await_count == 2
        assert (await store.get_board(board_key(snap())))['parts'][0]['state'] == 'attention'
    run(check())


@pytest.mark.parametrize('channel', [NS(guild_id=0, type=hikari.ChannelType.GUILD_TEXT),
                                     NS(guild_id=worker.WARRIORS_UNITED_GUILD_ID, type=hikari.ChannelType.GUILD_VOICE)])
def test_foreign_or_wrong_channel_never_claims(env, channel):
    store, _, bot = env
    bot.rest.fetch_channel.return_value = channel
    async def check():
        with pytest.raises(ValueError):
            await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert store.boards.rows == {}
        bot.rest.create_message.assert_not_awaited()
    run(check())


def test_final_board_stops_and_disabled_midwar_does_not_edit(env):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        store.settings.rows['#P0Y']['enabled'] = False
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['disabled change']]), {})
        bot.rest.edit_message.assert_not_awaited()
        store.settings.rows['#P0Y']['enabled'] = True
        await worker.publish_board(store, bot, CONFIG, snap(state='warEnded', payloads=[['final']]), {})
        assert bot.rest.edit_message.await_count == 1
        await worker.publish_board(store, bot, CONFIG, snap(state='warEnded', payloads=[['later upstream drift']]), {})
        assert bot.rest.edit_message.await_count == 1
        assert (await store.get_board(board_key(snap())))['state'] == 'final'
    run(check())


def test_maintenance_and_cwl_without_channel_do_not_send(env, monkeypatch):
    store, db, bot = env
    client = NS(get_current_war=AsyncMock(return_value=snap(is_cwl=True, war_tag='#WAR')))
    monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: True)
    async def check():
        await worker.scan_clan(db, client, bot, CONFIG)
        client.get_current_war.assert_not_awaited()
        assert (await store.get_status('#P0Y'))['error'] == 'Maintenance'
        monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: False)
        monkeypatch.setattr(worker.coc_maintenance, 'note_success', lambda: None)
        await worker.scan_clan(db, client, bot, CONFIG)
        assert (await store.get_status('#P0Y'))['detail'] == 'CWL not posted.'
        bot.rest.create_message.assert_not_awaited()
        assert not store.boards.rows
    run(check())


def test_cwl_public_round_verification_and_cached_round():
    client = NS(get_league_group=AsyncMock(return_value=NS(rounds=[['#A'], ['#WAR'], ['#B']])))
    war = NS(is_cwl=True, war_tag='#WAR')
    async def check():
        assert await worker._round_number(client, '#P0Y', war, None) == 2
        assert await worker._round_number(client, '#P0Y', war, {'round_number': 2}) == 2
        assert client.get_league_group.await_count == 1
        war.war_tag = '#MISSING'
        with pytest.raises(ValueError):
            await worker._round_number(client, '#P0Y', war, None)
    run(check())


def test_cancelled_create_remains_claimed_across_restart(env):
    store, _, bot = env
    bot.rest.create_message.side_effect = asyncio.CancelledError()
    async def check():
        with pytest.raises(asyncio.CancelledError):
            await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert (await store.get_board(board_key(snap())))['parts'][0]['state'] == 'sending'
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        assert bot.rest.create_message.await_count == 1
    run(check())


def test_setting_change_after_claim_prevents_send(env, monkeypatch):
    store, _, bot = env
    original = store.claim_part
    async def claim(*args, **kwargs):
        result = await original(*args, **kwargs)
        store.settings.rows['#P0Y']['version'] += 1
        return result
    monkeypatch.setattr(store, 'claim_part', claim)
    run(worker.publish_board(store, bot, CONFIG, snap(), {}))
    bot.rest.create_message.assert_not_awaited()
    assert store.boards.rows[board_key(snap())]['parts'] == []


def test_footer_file_transmitted_on_create_and_edit_only_on_footer_part(env):
    store, _, bot = env
    async def check():
        payloads = [['header'], [{'media': {'url': 'attachment://Gold_Footer.png'}}]]
        await worker.publish_board(store, bot, CONFIG, snap(payloads=payloads), {})
        assert 'attachment' not in bot.rest.create_message.await_args_list[0].kwargs
        assert isinstance(bot.rest.create_message.await_args_list[1].kwargs['attachment'], hikari.File)
        payloads[1].append('changed')
        await worker.publish_board(store, bot, CONFIG, snap(payloads=payloads), {})
        assert isinstance(bot.rest.edit_message.await_args.kwargs['attachment'], hikari.File)
    run(check())


def test_stale_attack_snapshot_does_not_regress_board(env):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(attacks=[{'order': 2}]), {})
        await worker.publish_board(store, bot, CONFIG, snap(attacks=[{'order': 1}], payloads=[['old']]), {})
        bot.rest.edit_message.assert_not_awaited()
        assert (await store.get_board(board_key(snap())))['last_order'] == 2
    run(check())


def test_status_bson_millisecond_equivalence_throttles(env):
    from bson import BSON
    store, _, _ = env
    start = NOW + timedelta(microseconds=123456)
    async def check():
        await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
                                  checked_at=NOW, war_start=start, error=None)
        store.status.rows['#P0Y'] = BSON.encode(store.status.rows['#P0Y']).decode()
        assert not await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
            checked_at=NOW + timedelta(seconds=60), war_start=start, error=None)
    run(check())


def test_opponent_maintenance_is_not_swallowed_as_partial_data(env, monkeypatch):
    import coc
    store, _, bot = env
    client = NS(get_clan=AsyncMock(side_effect=coc.Maintenance()))
    note = AsyncMock()
    seen = []
    monkeypatch.setattr(worker.coc_maintenance, 'note_maintenance', lambda: seen.append(True))
    async def check():
        with pytest.raises(coc.Maintenance):
            await worker.publish_board(store, bot, CONFIG, snap(), client=client)
        assert seen == [True]
        bot.rest.create_message.assert_not_awaited()
        assert (await store.get_board(board_key(snap())))['parts'] == []
    run(check())


def test_sample_request_claim_is_permanent_distinct_and_terminal(env):
    from uuid import uuid4
    store, _, _ = env
    request_id = str(uuid4())
    async def check():
        assert await store.claim_test(request_id, clan_tag='#P0Y', channel_id=CHANNEL, actor='fixture')
        assert not await store.claim_test(request_id, clan_tag='#P0Y', channel_id=CHANNEL, actor='fixture')
        await store.ensure_board(snap(), CHANNEL, {})
        assert len(store.boards.rows) == 2
        assert await store.finish_test(request_id, message_ids=[123])
        assert await store.finish_test(request_id, state='unconfirmed', message_ids=[123], detail='Check channel')
        assert not await store.finish_test(request_id, state='sent', message_ids=[999])
        row = await store.get_board('test:' + request_id)
        assert row['test'] is True and row['state'] == 'unconfirmed' and row['message_ids'] == ['123']
        assert not await store.claim_test(request_id, clan_tag='#P0Y', channel_id=CHANNEL, actor='fixture')
    run(check())


def test_maintenance_after_claim_releases_known_unsent_part_and_recovers(env, monkeypatch):
    import coc
    store, _, bot = env
    maintenance = [False]
    monkeypatch.setattr(worker.coc_maintenance, 'in_maintenance', lambda: maintenance[0])
    original = store.claim_part
    async def claim(*args, **kwargs):
        result = await original(*args, **kwargs)
        maintenance[0] = True
        return result
    async def check():
        monkeypatch.setattr(store, 'claim_part', claim)
        with pytest.raises(coc.Maintenance):
            await worker.publish_board(store, bot, CONFIG, snap(), {})
        board = await store.get_board(board_key(snap()))
        assert board['parts'] == [] and 'guard' not in board
        bot.rest.create_message.assert_not_awaited()
        maintenance[0] = False
        monkeypatch.setattr(store, 'claim_part', original)
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        bot.rest.create_message.assert_awaited_once()
    run(check())


def test_settings_changed_after_edit_claim_restores_original_content(env, monkeypatch):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        before = await store.get_board(board_key(snap()))
        original = store.claim_edit
        async def claim(*args, **kwargs):
            result = await original(*args, **kwargs)
            store.settings.rows['#P0Y']['version'] += 1
            return result
        monkeypatch.setattr(store, 'claim_edit', claim)
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['new']]), {})
        after = await store.get_board(board_key(snap()))
        assert after['parts'][0]['hash'] == before['parts'][0]['hash']
        assert after['parts'][0]['state'] == 'sent' and 'guard' not in after
        bot.rest.edit_message.assert_not_awaited()
        monkeypatch.setattr(store, 'claim_edit', original)
        await worker.publish_board(store, bot, await store.get_settings('#P0Y'), snap(payloads=[['new']]), {})
        bot.rest.edit_message.assert_awaited_once()
    run(check())


def test_unattempted_replacement_keeps_allowance_and_recovers_missing_message(env, monkeypatch):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        original = store.claim_replacement
        async def claim(*args, **kwargs):
            result = await original(*args, **kwargs)
            store.settings.rows['#P0Y']['version'] += 1
            return result
        monkeypatch.setattr(store, 'claim_replacement', claim)
        bot.rest.edit_message.side_effect = hikari.NotFoundError('fixture', {}, b'', 'missing')
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['new']]), {})
        board = await store.get_board(board_key(snap()))
        assert board['parts'][0]['state'] == 'missing' and board['parts'][0]['reposts'] == 0
        assert health(CONFIG, None, board, NOW)[0] == 'pending'
        monkeypatch.setattr(store, 'claim_replacement', original)
        await worker.publish_board(store, bot, await store.get_settings('#P0Y'), snap(payloads=[['new']]), {})
        assert bot.rest.create_message.await_count == 2
        assert (await store.get_board(board_key(snap())))['parts'][0]['reposts'] == 1
    run(check())


def test_cancelled_admission_before_attempt_recovers_without_ambiguity(env, monkeypatch):
    store, _, bot = env
    original = worker.current_settings
    entered = asyncio.Event()
    async def current(*args):
        board = await store.get_board(board_key(snap()))
        if board and board['parts'] and board['parts'][0].get('attempted') is False:
            entered.set()
            await asyncio.Event().wait()
        return await original(*args)
    async def check():
        monkeypatch.setattr(worker, 'current_settings', current)
        task = asyncio.create_task(worker.publish_board(store, bot, CONFIG, snap(), {}))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        board = await store.get_board(board_key(snap()))
        assert board['parts'] == [] and 'guard' not in board
        monkeypatch.setattr(worker, 'current_settings', original)
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        bot.rest.create_message.assert_awaited_once()
    run(check())


def test_expired_planning_guard_fences_old_owner_and_recovers_only_unsent(env):
    store, _, _ = env
    async def check():
        board = await store.ensure_board(snap(), CHANNEL, {})
        key = board['_id']
        first = await store.acquire_guard(key, snap(), 1, now=NOW)
        claim = await store.claim_part(key, 0, 'old', guard=first)
        second = await store.acquire_guard(key, snap(), 2, now=NOW + timedelta(seconds=46))
        assert second and second != first
        assert not await store.begin_attempt(key, 0, claim['token'], guard=first)
        assert (await store.get_board(key))['parts'] == []
        fresh = await store.claim_part(key, 0, 'new', guard=second)
        assert await store.begin_attempt(key, 0, fresh['token'], guard=second)
        assert not await store.acquire_guard(key, snap(), 3, now=NOW + timedelta(days=1))
        assert health(CONFIG, None, await store.get_board(key), NOW)[0] == 'attention'
    run(check())


def test_independent_workers_cannot_overlap_transport_even_after_lease_time(env, monkeypatch):
    store, _, bot = env
    started, finish = asyncio.Event(), asyncio.Event()
    async def send(*args, **kwargs):
        started.set()
        await finish.wait()
        return NS(id=123)
    bot.rest.create_message.side_effect = send
    async def check():
        first = asyncio.create_task(worker.publish_board(store, bot, CONFIG, snap(), {}, sequence=1))
        await started.wait()
        # Separate process-local lock inventory and expired wall clock cannot steal REST.
        monkeypatch.setattr(worker, '_channel_locks', {})
        key = board_key(snap())
        store.boards.rows[key]['guard']['until'] = NOW - timedelta(days=1)
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['new']]), {}, sequence=2)
        assert bot.rest.create_message.await_count == 1
        bot.rest.edit_message.assert_not_awaited()
        finish.set()
        await first
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['new']]), {}, sequence=3)
        assert bot.rest.edit_message.await_count == 1
    run(check())


def test_paused_stale_worker_cannot_overwrite_newer_parts_after_planning_expiry(env, monkeypatch):
    store, _, bot = env
    entered, resume = asyncio.Event(), asyncio.Event()
    original = store.claim_part
    async def claim(key, index, digest, **kwargs):
        if index == 1 and not entered.is_set():
            entered.set()
            await resume.wait()
        return await original(key, index, digest, **kwargs)
    monkeypatch.setattr(store, 'claim_part', claim)
    async def check():
        old = asyncio.create_task(worker.publish_board(store, bot, CONFIG,
            snap(payloads=[['old header'], ['old continuation']]), {}, sequence=1))
        await entered.wait()
        key = board_key(snap())
        store.boards.rows[key]['guard']['until'] = NOW - timedelta(days=1)
        monkeypatch.setattr(worker, '_channel_locks', {})
        await worker.publish_board(store, bot, CONFIG,
            snap(state='warEnded', payloads=[['final header'], ['final continuation']]), {}, sequence=2)
        assert (await store.get_board(key))['state'] == 'final'
        before = (bot.rest.create_message.await_count, bot.rest.edit_message.await_count)
        resume.set()
        await old
        assert (bot.rest.create_message.await_count, bot.rest.edit_message.await_count) == before
        assert (await store.get_board(key))['state'] == 'final'
    run(check())


def test_equal_attack_order_state_and_observation_cannot_regress(env):
    store, _, bot = env
    async def check():
        await worker.publish_board(store, bot, CONFIG, snap(state='preparation', payloads=[['prep']]), {}, sequence=1)
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['battle']]), {}, sequence=3)
        await worker.publish_board(store, bot, CONFIG, snap(payloads=[['older battle response']]), {}, sequence=2)
        await worker.publish_board(store, bot, CONFIG, snap(state='preparation', payloads=[['late prep']]), {}, sequence=4)
        assert bot.rest.edit_message.await_count == 1
        assert (await store.get_board(board_key(snap())))['state'] == 'inWar'
    run(check())


@pytest.mark.parametrize('current_kind', ['none', 'battle', 'final', 'same'])
def test_cwl_current_and_preparation_are_selected_once_per_identity(env, monkeypatch, current_kind):
    import coc
    import utils
    store, db, bot = env
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    group = NS(rounds=[['#FIRST'], ['#SECOND']])
    prep = NS(is_cwl=True, state='preparation', war_tag='#SECOND', league_group=group,
              value=snap(state='preparation', is_cwl=True, war_tag='#SECOND', start=NOW + timedelta(days=1)))
    current = None if current_kind == 'none' else prep if current_kind == 'same' else NS(
        is_cwl=True, state='warEnded' if current_kind == 'final' else 'inWar',
        war_tag='#FIRST', league_group=group,
        value=snap(is_cwl=True, war_tag='#FIRST', state='warEnded' if current_kind == 'final' else 'inWar'))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value if war else None)
    client = NS(get_current_war=AsyncMock(side_effect=[current, prep]), get_clan=AsyncMock(return_value={}))
    async def check():
        await worker.scan_clan(db, client, bot, config)
        assert client.get_current_war.await_args_list[1].kwargs == {'cwl_round': coc.WarRound.current_preparation}
        expected = 1 if current_kind in ('none', 'same') else 2
        assert len(store.boards.rows) == expected
        assert bot.rest.create_message.await_count == expected
        assert all(row['round_number'] in (1, 2) for row in store.boards.rows.values())
    run(check())


def test_active_regular_war_has_no_second_provider_read(env, monkeypatch):
    import utils
    store, db, bot = env
    regular = NS(is_cwl=False, state='preparation', value=snap(state='preparation'))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value)
    client = NS(get_current_war=AsyncMock(return_value=regular), get_clan=AsyncMock(return_value={}))
    run(worker.scan_clan(db, client, bot, CONFIG))
    client.get_current_war.assert_awaited_once_with('#P0Y')


def test_provider_fetch_start_sequence_fences_late_older_response(env, monkeypatch):
    import utils
    store, db, bot = env
    started, finish = asyncio.Event(), asyncio.Event()
    old = NS(is_cwl=False, state='preparation', value=snap(state='preparation', payloads=[['old prep']]))
    new = NS(is_cwl=False, state='inWar', value=snap(payloads=[['battle']]))
    calls = []
    async def fetch(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            started.set()
            await finish.wait()
            return old
        return new
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value)
    client = NS(get_current_war=AsyncMock(side_effect=fetch), get_clan=AsyncMock(return_value={}))
    async def check():
        first = asyncio.create_task(worker.scan_clan(db, client, bot, CONFIG))
        await started.wait()
        await worker.scan_clan(db, client, bot, CONFIG)
        finish.set()
        await first
        assert (await store.get_board(board_key(snap())))['state'] == 'inWar'
        bot.rest.create_message.assert_awaited_once()
        bot.rest.edit_message.assert_not_awaited()
    run(check())


def test_new_cwl_preparation_does_not_mask_current_ambiguous_board(env, monkeypatch):
    import utils
    store, db, bot = env
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    group = NS(rounds=[['#FIRST'], ['#SECOND']])
    current = NS(is_cwl=True, state='inWar', war_tag='#FIRST', league_group=group,
                 value=snap(is_cwl=True, war_tag='#FIRST'))
    prep = NS(is_cwl=True, state='preparation', war_tag='#SECOND', league_group=group,
              value=snap(state='preparation', is_cwl=True, war_tag='#SECOND', start=NOW + timedelta(days=1)))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value)
    client = NS(get_current_war=AsyncMock(side_effect=[current, prep]), get_clan=AsyncMock(return_value={}))
    async def check():
        board = await store.ensure_board(current.value, CHANNEL, {})
        guard = await store.acquire_guard(board['_id'], current.value, await store.next_scan('#P0Y'))
        claim = await store.claim_part(board['_id'], 0, 'unknown', guard=guard)
        await store.begin_attempt(board['_id'], 0, claim['token'], guard=guard)
        await worker.scan_clan(db, client, bot, config)
        next_board = await store.get_board(board_key(prep.value))
        assert next_board['parts'][0]['state'] == 'sent'
        status = await store.get_status('#P0Y')
        assert status['error'] == 'BoardUnconfirmed'
        assert health(config, status, next_board, datetime.now(timezone.utc))[0] == 'attention'
    run(check())


def test_attempt_marker_ack_failure_before_rest_is_known_unsent(env, monkeypatch):
    store, _, bot = env
    original = store.begin_attempt
    async def begin(*args, **kwargs):
        assert await original(*args, **kwargs)
        raise TimeoutError('fixture Mongo acknowledgement lost before REST invocation')
    async def check():
        monkeypatch.setattr(store, 'begin_attempt', begin)
        with pytest.raises(TimeoutError):
            await worker.publish_board(store, bot, CONFIG, snap(), {})
        board = await store.get_board(board_key(snap()))
        assert board['parts'] == [] and 'guard' not in board
        bot.rest.create_message.assert_not_awaited()
        monkeypatch.setattr(store, 'begin_attempt', original)
        await worker.publish_board(store, bot, CONFIG, snap(), {})
        bot.rest.create_message.assert_awaited_once()
    run(check())


def test_late_old_scan_cannot_clear_newer_ambiguity_or_failure(env):
    store, _, _ = env
    async def check():
        old = await store.next_scan('#P0Y')
        new = await store.next_scan('#P0Y')
        for error in ('BoardUnconfirmed', 'TimeoutError'):
            assert await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
                observation_sequence=new, checked_at=NOW + timedelta(seconds=10), error=error)
            assert not await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
                observation_sequence=old, checked_at=NOW + timedelta(seconds=20), error=None, detail='Monitoring')
            assert (await store.get_status('#P0Y'))['error'] == error
    run(check())


def test_status_cas_rereads_counter_if_new_scan_starts_after_status_read(env, monkeypatch):
    store, _, _ = env
    original = store.status.update_one
    raced = []
    async def update(query, values, **kwargs):
        if 'checked_at' in values.get('$set', {}) and not raced:
            raced.append(True)
            await store.next_scan('#P0Y')
        return await original(query, values, **kwargs)
    async def check():
        sequence = await store.next_scan('#P0Y')
        monkeypatch.setattr(store.status, 'update_one', update)
        assert not await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
            observation_sequence=sequence, checked_at=NOW, error=None)
        assert 'checked_at' not in (await store.get_status('#P0Y'))
    run(check())


def test_quiet_newer_scan_still_fences_old_changed_status(env):
    store, _, _ = env
    async def check():
        first = await store.next_scan('#P0Y')
        assert await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
            observation_sequence=first, checked_at=NOW, error=None)
        second = await store.next_scan('#P0Y')
        assert not await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
            observation_sequence=second, checked_at=NOW + timedelta(seconds=60), error=None)
        assert not await store.record_status('#P0Y', settings_updated_at=NOW, settings_version=1,
            observation_sequence=first, checked_at=NOW + timedelta(seconds=61), error='Old failure')
        assert (await store.get_status('#P0Y'))['error'] is None
    run(check())


def test_slow_empty_scan_cannot_mask_newer_current_cwl_ambiguity_with_prep(env, monkeypatch):
    import utils
    store, db, bot = env
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    group = NS(rounds=[['#FIRST'], ['#SECOND']])
    current = NS(is_cwl=True, state='inWar', war_tag='#FIRST', league_group=group,
                 value=snap(is_cwl=True, war_tag='#FIRST'))
    prep = NS(is_cwl=True, state='preparation', war_tag='#SECOND', league_group=group,
              value=snap(state='preparation', is_cwl=True, war_tag='#SECOND', start=NOW + timedelta(days=1)))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value if war else None)
    started, finish = asyncio.Event(), asyncio.Event()
    old_task = []
    async def fetch(*args, **kwargs):
        if not started.is_set():
            old_task.append(asyncio.current_task())
            started.set()
            await finish.wait()
            return None
        if asyncio.current_task() is old_task[0]:
            return None
        return prep if kwargs else current
    client = NS(get_current_war=AsyncMock(side_effect=fetch), get_clan=AsyncMock(return_value={}))
    async def check():
        board = await store.ensure_board(current.value, CHANNEL, {})
        guard = await store.acquire_guard(board['_id'], current.value, await store.next_scan('#P0Y'))
        claim = await store.claim_part(board['_id'], 0, 'unknown', guard=guard)
        await store.begin_attempt(board['_id'], 0, claim['token'], guard=guard)
        old = asyncio.create_task(worker.scan_clan(db, client, bot, config))
        await started.wait()
        await worker.scan_clan(db, client, bot, config)
        status = await store.get_status('#P0Y')
        assert status['error'] == 'BoardUnconfirmed' and status['checked_sequence'] == 3
        assert (await store.get_board(board_key(prep.value)))['parts'][0]['state'] == 'sent'
        finish.set()
        await old
        assert await store.get_status('#P0Y') == status
    run(check())


@pytest.mark.parametrize('outcome', ['normal', 'failure', 'cancel'])
def test_dedicated_no_retry_client_lifecycle_and_options(monkeypatch, outcome):
    from unittest.mock import Mock
    rest = NS()
    context = AsyncMock()
    context.__aenter__.return_value = rest
    app = NS(start=AsyncMock(), close=AsyncMock(), acquire=Mock(return_value=context))
    factory = Mock(return_value=app)
    monkeypatch.setattr(worker.hikari.impl, 'RESTApp', factory)
    monkeypatch.setenv('DISCORD_TOKEN', 'fixture-token')
    started = asyncio.Event()
    async def loop(db, client, adapter):
        assert adapter.rest is rest
        started.set()
        if outcome == 'failure':
            raise ValueError('fixture')
        if outcome == 'cancel':
            await asyncio.Event().wait()
    monkeypatch.setattr(worker, 'loop', loop)
    async def check():
        task = asyncio.create_task(worker.run_worker('fixture-db', 'fixture-client'))
        await started.wait()
        if outcome == 'cancel':
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await task
        assert factory.call_args.kwargs['max_retries'] == 0
        assert factory.call_args.kwargs['http_settings'].max_redirects is None
        app.start.assert_awaited_once()
        app.acquire.assert_called_once_with('fixture-token', hikari.TokenType.BOT)
        context.__aexit__.assert_awaited_once()
        app.close.assert_awaited_once()
    run(check())


def test_dedicated_client_closes_app_if_acquired_client_fails_to_start(monkeypatch):
    from unittest.mock import Mock
    context = AsyncMock()
    context.__aenter__.side_effect = RuntimeError('fixture client start failed')
    app = NS(start=AsyncMock(), close=AsyncMock(), acquire=Mock(return_value=context))
    monkeypatch.setattr(worker.hikari.impl, 'RESTApp', Mock(return_value=app))
    monkeypatch.setenv('DISCORD_TOKEN', 'fixture-token')
    async def check():
        with pytest.raises(RuntimeError):
            async with worker.delivery_client():
                pytest.fail('Client was not started')
        app.close.assert_awaited_once()
    run(check())


@pytest.mark.parametrize('operation', ['create', 'edit'])
@pytest.mark.parametrize('failure', ['timeout', 'connection', 500, 502, 503, 504])
def test_installed_hikari_sdk_makes_one_http_attempt_without_retry(operation, failure):
    """Exercise public SDK transport with its supported injected session; no sockets."""
    import aiohttp
    from unittest.mock import Mock
    response = NS(status=failure, reason='fixture', headers={}, content_type='application/json',
                  real_url='https://fixture.invalid/api',
                  read=AsyncMock(return_value=b'{"message":"fixture failure","code":0}'))
    context = AsyncMock()
    context.__aenter__.return_value = response
    request = Mock(return_value=context)
    if failure == 'timeout':
        request.side_effect = asyncio.TimeoutError('fixture timeout')
    elif failure == 'connection':
        request.side_effect = aiohttp.ClientConnectionError('fixture connection')
    session = NS(request=request)
    async def check():
        # Public constructor parameters; actual _request retry and error handling
        # execute unchanged, using no token from the environment or live endpoint.
        client = hikari.impl.RESTClientImpl(
            cache=None, entity_factory=NS(), executor=None,
            http_settings=hikari.impl.HTTPSettings(max_redirects=None),
            proxy_settings=hikari.impl.ProxySettings(), max_retries=0,
            token='fixture-token', token_type=hikari.TokenType.BOT,
            rest_url='https://fixture.invalid/api', client_session=session,
            client_session_owner=False)
        async with client:
            with pytest.raises(hikari.HTTPError):
                payload = [hikari.impl.TextDisplayComponentBuilder(content='Synthetic fixture')]
                if operation == 'create':
                    await client.create_message(int(CHANNEL), components=payload,
                        flags=hikari.MessageFlag.IS_COMPONENTS_V2, mentions_everyone=False,
                        role_mentions=False, user_mentions=False, nonce='fixture-request')
                else:
                    await client.edit_message(int(CHANNEL), 123456789012345679,
                        components=payload, mentions_everyone=False, role_mentions=False, user_mentions=False)
        assert request.call_count == 1
        assert request.call_args.kwargs['allow_redirects'] is False
    run(check())


def test_preparation_lookup_failure_does_not_block_valid_current_cwl(env, monkeypatch):
    import utils
    store, db, bot = env
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    current = NS(is_cwl=True, state='inWar', war_tag='#FIRST',
                 league_group=NS(rounds=[['#FIRST']]), value=snap(is_cwl=True, war_tag='#FIRST'))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value if war else None)
    client = NS(get_current_war=AsyncMock(side_effect=[current, TimeoutError('fixture prep failure')]),
                get_clan=AsyncMock(return_value={}))
    async def check():
        await worker.scan_clan(db, client, bot, config)
        bot.rest.create_message.assert_awaited_once()
        assert (await store.get_board(board_key(current.value)))['parts'][0]['state'] == 'sent'
        status = await store.get_status('#P0Y')
        assert status['error'] == 'PreparationUnavailable' and status['preparation_error'] == 'TimeoutError'
        assert 'Current war checked' in status['detail']
        client.get_current_war.side_effect = [current, None]
        await worker.scan_clan(db, client, bot, config)
        recovered = await store.get_status('#P0Y')
        assert recovered['error'] is None and recovered['preparation_error'] is None
        assert bot.rest.create_message.await_count == 1
    run(check())


def install_official_feed(monkeypatch):
    import utils
    monkeypatch.setitem(sys.modules, 'utils.war_feed', official_feed)
    monkeypatch.setattr(utils, 'war_feed', official_feed)


def cwl_war(war_tag, state='inWar'):
    war = official_war(cwl=True)
    war.clan.tag, war.opponent.tag = '#P0Y', '#Y0P'
    war.war_tag, war.state = war_tag, state
    war.league_group = NS(rounds=[['#FIRST'], ['#NEXT']])
    return war


@pytest.mark.parametrize('fault', ['position', 'stars'])
def test_preparation_snapshot_failure_keeps_current_board(env, monkeypatch, fault):
    store, db, bot = env
    install_official_feed(monkeypatch)
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    current, preparation = cwl_war('#FIRST'), cwl_war('#NEXT', 'preparation')
    if fault == 'position':
        preparation.clan.members[0].map_position = None
    else:
        preparation.clan.stars = '3'
    client = NS(get_current_war=AsyncMock(side_effect=[current, preparation]),
                get_clan=AsyncMock(return_value=None))
    async def check():
        assert await worker.scan_clan(db, client, bot, config) is False
        bot.rest.create_message.assert_awaited_once()
        assert len(store.boards.rows) == 1
        assert next(iter(store.boards.rows.values()))['war_tag'] == '#FIRST'
        status = await store.get_status('#P0Y')
        assert status['error'] == 'PreparationUnavailable'
        assert status['preparation_error'] == 'ValueError'
        assert status['detail'] == 'Current war checked; CWL preparation could not be checked.'
    run(check())


@pytest.mark.parametrize('destination', [CHANNEL, ''])
def test_current_snapshot_failure_still_checks_preparation(env, monkeypatch, destination):
    store, db, bot = env
    install_official_feed(monkeypatch)
    config = {**CONFIG, 'cwl_channel_id': destination}
    store.settings.rows['#P0Y'] = config
    current, preparation = cwl_war('#FIRST'), cwl_war('#NEXT', 'preparation')
    current.clan.members[0].map_position = None
    client = NS(get_current_war=AsyncMock(side_effect=[current, preparation]),
                get_clan=AsyncMock(return_value=None))
    async def check():
        assert await worker.scan_clan(db, client, bot, config) is False
        assert client.get_current_war.await_count == 2
        status = await store.get_status('#P0Y')
        assert status['error'] == 'ValueError' and status['preparation_error'] is None
        assert status['detail'] == 'Could not check or update the war board.'
        if destination:
            bot.rest.create_message.assert_awaited_once()
            assert next(iter(store.boards.rows.values()))['war_tag'] == '#NEXT'
        else:
            bot.rest.create_message.assert_not_awaited()
    run(check())


@pytest.mark.parametrize('bad_position', [None, '3', 'Private Player #SECRET'])
def test_map_position_warning_is_private_and_suppresses_repeated_scans(
        env, monkeypatch, caplog, bad_position):
    store, db, bot = env
    install_official_feed(monkeypatch)
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    current, preparation = cwl_war('#FIRST'), cwl_war('#NEXT', 'preparation')
    preparation.opponent.members[0].map_position = bad_position
    client = NS(get_current_war=AsyncMock(side_effect=[current, preparation] * 2),
                get_clan=AsyncMock(return_value=None))
    with caplog.at_level('WARNING', logger=worker.__name__):
        run(worker.scan_clan(db, client, bot, config))
        run(worker.scan_clan(db, client, bot, config))
    warnings = [record.getMessage() for record in caplog.records
                if record.getMessage().startswith('War map positions rejected')]
    assert len(warnings) == 1
    warning = warnings[0]
    for expected in ('clan=#P0Y', 'read=preparation', 'state=preparation', 'is_cwl=True',
                     'team_size=5', 'clan_members=5', 'opponent_members=5', 'side=opponent'):
        assert expected in warning
    assert ('None' if bad_position is None else "'3'" if bad_position == '3'
            else '<redacted str>') in warning
    for private in ('Player 1', '#P1', '#Q1', 'Private Player', '#SECRET'):
        assert private not in warning
    assert bot.rest.create_message.await_count == 1


def test_distinct_redacted_positions_each_warn_once(env, monkeypatch, caplog):
    _, db, bot = env
    install_official_feed(monkeypatch)
    current = cwl_war('#FIRST')
    client = NS(get_current_war=AsyncMock(side_effect=[current, None] * 3))
    with caplog.at_level('WARNING', logger=worker.__name__):
        for value in ('Private Name #FIRST', 'Private Name #SECOND', 'Private Name #FIRST'):
            current.clan.members[0].map_position = value
            run(worker.scan_clan(db, client, bot, CONFIG))
    warnings = [record.getMessage() for record in caplog.records
                if record.getMessage().startswith('War map positions rejected')]
    assert len(warnings) == 2
    assert all('<redacted str>' in warning and 'Private Name' not in warning for warning in warnings)


def test_identical_position_values_across_both_reads_warn_once(env, monkeypatch, caplog):
    store, db, bot = env
    install_official_feed(monkeypatch)
    current, preparation = cwl_war('#FIRST'), cwl_war('#NEXT', 'preparation')
    current.clan.members[0].map_position = None
    preparation.opponent.members[0].map_position = None
    client = NS(get_current_war=AsyncMock(side_effect=[current, preparation]))
    with caplog.at_level('WARNING', logger=worker.__name__):
        run(worker.scan_clan(db, client, bot, CONFIG))
    warnings = [record.getMessage() for record in caplog.records
                if record.getMessage().startswith('War map positions rejected')]
    assert len(warnings) == 1 and 'read=current' in warnings[0]
    status = run(store.get_status('#P0Y'))
    assert status['error'] == 'ValueError' and status['preparation_error'] == 'ValueError'
    bot.rest.create_message.assert_not_awaited()


def test_warning_counts_follow_selected_opponent_side(env, monkeypatch, caplog):
    _, db, bot = env
    install_official_feed(monkeypatch)
    current = cwl_war('#FIRST')
    current.clan.tag, current.opponent.tag = '#Y0P', '#P0Y'
    current.clan.members = None
    current.opponent.members[0].map_position = None
    client = NS(get_current_war=AsyncMock(side_effect=[current, None]))
    with caplog.at_level('WARNING', logger=worker.__name__):
        run(worker.scan_clan(db, client, bot, CONFIG))
    warning = next(record.getMessage() for record in caplog.records
                   if record.getMessage().startswith('War map positions rejected'))
    assert 'clan_members=5 opponent_members=None side=clan' in warning


def test_preparation_maintenance_stops_valid_current_cwl_before_delivery(env, monkeypatch):
    import coc
    import utils
    store, db, bot = env
    config = {**CONFIG, 'cwl_channel_id': CHANNEL}
    store.settings.rows['#P0Y'] = config
    current = NS(is_cwl=True, state='inWar', war_tag='#FIRST',
                 league_group=NS(rounds=[['#FIRST']]), value=snap(is_cwl=True, war_tag='#FIRST'))
    monkeypatch.setattr(utils.war_feed, 'snapshot', lambda war, tag: war.value if war else None)
    monkeypatch.setattr(worker.coc_maintenance, 'note_maintenance', lambda: None)
    client = NS(get_current_war=AsyncMock(side_effect=[current, coc.Maintenance()]))
    async def check():
        await worker.scan_clan(db, client, bot, config)
        bot.rest.create_message.assert_not_awaited()
        assert store.boards.rows == {}
        assert (await store.get_status('#P0Y'))['error'] == 'Maintenance'
    run(check())
