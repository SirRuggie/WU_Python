"""War-feed delivery regressions; all persistence and transport are fixture doubles."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import sys

import hikari
import pytest
from pymongo.errors import DuplicateKeyError

from utils import war_feed_store as storage
from utils.war_feed_store import WarFeedStore, SettingsConflict, board_key, health, validate
from extensions.tasks import war_feed as worker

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
        a, b = await asyncio.gather(store.claim_part(key, 0, 'a'), store.claim_part(key, 0, 'a'))
        assert sum(bool(value) for value in (a, b)) == 1
        assert await store.claim_part(key, 1, 'b') is None
        assert await store.finish_part(key, 0, 'wrong', state='sent', message_id=1) is None
        assert await store.claim_part(key, 0, 'a') is None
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
        claim = await store.claim_part(board['_id'], 0, 'old')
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
    assert store.boards.rows[board_key(snap())]['parts'][0]['state'] == 'failed'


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
