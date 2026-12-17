"""Saved-limit warning and Warrior Desk binding contracts for batch 356."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bson.int64 import Int64
import pytest

from cwl_web.strike_notices import sample_messages
from extensions.strike_notice_delivery import send_notice, send_test
from tests.test_strike_notices import event, fixture, rest, rows
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.discord_components import payload_budget
from utils.strike_notices import render_notice, serialize_notice
from utils.strike_warning import strike_warning, warning_context
from utils.ticket_rollout import ROLLOUT_ID

CHANNEL = '123456789012345678'
GUILD = WARRIORS_UNITED_GUILD_ID


def rollout_document(*, guild=GUILD, channel=CHANNEL, message=222222222222222222):
    return {
        '_id': ROLLOUT_ID, 'schema_version': 1, 'phase': 'thread_default', 'revision': 1,
        'legacy_intake': {'guild_id': 1, 'channel_id': 2, 'message_id': 3},
        'thread_intake': {'guild_id': GUILD, 'channel_id': 4, 'message_id': 5},
        'pilot': {'intake': {'guild_id': GUILD, 'channel_id': 6, 'message_id': 7},
                  'user_ids': [8], 'ticket_types': ['staff']},
        'desk_intake': {'guild_id': guild, 'channel_id': channel, 'message_id': message},
    }


@pytest.mark.parametrize('limit', [1, 4, 7, Int64(6)])
def test_warning_is_only_saved_limit_minus_one(limit):
    assert strike_warning(Int64(limit - 1), limit, CHANNEL) == (
        f'⚠️ 1 more strike = removal. Appeal in <#{CHANNEL}>.')
    assert strike_warning(limit, limit, CHANNEL) is None
    if limit > 1:
        assert strike_warning(limit - 2, limit, CHANNEL) is None
    assert strike_warning(limit - 1, limit) == '⚠️ 1 more strike = removal.'


@pytest.mark.parametrize('limit', [None, True, 0, 21, '4'])
def test_invalid_limit_does_not_invent_a_warning(limit):
    assert strike_warning(3, limit, CHANNEL) is None


@pytest.mark.parametrize('channel', [None, '', '<@999>', '@everyone', True, '0', '-123456789012345678'])
def test_invalid_desk_channel_never_renders_external_mention(channel):
    assert strike_warning(3, 4, channel) == '⚠️ 1 more strike = removal.'


@pytest.mark.parametrize(('document', 'expected'), [
    (rollout_document(), CHANNEL),
    (rollout_document(guild=1), None),
    (rollout_document(message=None), None),
    ({}, None),
])
def test_context_reads_saved_limit_and_only_valid_posted_same_server_binding(document, expected):
    async def run():
        db, _, _ = fixture()
        db.strike_settings.rows[str(GUILD)] = {'_id': str(GUILD), 'strike_limit': Int64(6)}
        db.ticket_rollout = SimpleNamespace(find_one=AsyncMock(return_value=document))
        context = await warning_context(db, GUILD)
        assert context == {'strike_limit': 6, 'help_desk_channel_id': expected}
        db.ticket_rollout.find_one.assert_awaited_once_with({'_id': ROLLOUT_ID})
    asyncio.run(run())


def test_renderer_keeps_warning_under_its_row_and_respects_payload_budget():
    selected = [row | {'active_strikes': Int64(3)} for row in rows(50)]
    parts = serialize_notice(render_notice(event() | {
        'strike_limit': Int64(4), 'help_desk_channel_id': CHANNEL}, selected))
    assert len(parts) > 1
    text = str(parts)
    assert text.count('1 more strike = removal.') == 50
    assert text.count(f'Appeal in <#{CHANNEL}>.') == 50
    assert '@everyone' not in text and '<@999>' not in text
    for part in parts:
        count, size = payload_budget(part)
        assert count <= 40 and size <= 4000
        content = next(child['content'] for container in part for child in container['components']
                       if child.get('type') == 10 and '0/2' in child.get('content', ''))
        lines = content.splitlines()
        assert len(lines) % 2 == 0
        assert all('active strikes' in lines[index] and lines[index + 1].startswith('⚠️')
                   for index in range(0, len(lines), 2))


def test_live_and_test_transport_use_saved_context_without_widening_mentions():
    async def run():
        db, _, store = fixture()
        db.strike_settings.rows[str(GUILD)] = {'_id': str(GUILD), 'strike_limit': 6}
        db.ticket_rollout = SimpleNamespace(find_one=AsyncMock(return_value=rollout_document()))
        discord = rest()
        selected = [row | {'active_strikes': 5} for row in rows()]
        receipt = await send_notice(store, discord, event(), selected)
        assert receipt['state'] == 'sent'
        values = discord.create_message.await_args.kwargs
        assert '1 more strike = removal.' in str(serialize_notice([values['components']]))
        assert values['user_mentions'] == [42]
        assert values['role_mentions'] is False and values['mentions_everyone'] is False
        discord.create_message.reset_mock()
        from uuid import uuid4
        receipt = await send_test(store, discord, {'tag': event()['clan_tag']}, CHANNEL, str(uuid4()), 9)
        assert receipt['state'] == 'sent'
        values = discord.create_message.await_args.kwargs
        assert '1 more strike = removal.' in str(serialize_notice([values['components']]))
        assert values['user_mentions'] == []
    asyncio.run(run())


def test_dashboard_sample_uses_saved_limit_and_empty_mentions():
    messages = sample_messages({'tag': '#P2Y', 'name': 'Sample'}, strike_limit=7,
                               help_desk_channel_id=CHANNEL)
    assert '6 active strikes' in str(messages)
    assert f'Appeal in <#{CHANNEL}>.' in str(messages)
    assert all(message['allowed_mentions']['parse'] == [] and
               message['allowed_mentions']['users'] == [] and
               message['allowed_mentions']['roles'] == [] for message in messages)


def test_failed_context_read_stops_before_claim_and_transport():
    async def run():
        db, _, store = fixture()
        db.strike_settings.find_one = AsyncMock(side_effect=RuntimeError('fixture unavailable'))
        discord = rest()
        store.claim = AsyncMock(wraps=store.claim)
        with pytest.raises(RuntimeError, match='fixture unavailable'):
            await send_notice(store, discord, event(), rows())
        store.claim.assert_not_awaited()
        discord.create_message.assert_not_awaited()
    asyncio.run(run())


def test_saved_limit_change_is_used_by_next_notice():
    async def run():
        db, _, store = fixture()
        discord = rest()
        selected = [row | {'active_strikes': 3} for row in rows()]
        db.strike_settings.rows[str(GUILD)] = {'_id': str(GUILD), 'strike_limit': 4}
        await send_notice(store, discord, event(), selected)
        first = str(serialize_notice([discord.create_message.await_args.kwargs['components']]))
        assert '1 more strike = removal.' in first
        db.strike_settings.rows[str(GUILD)]['strike_limit'] = 6
        await send_notice(store, discord, event() | {'war_key': 'later-fixture'}, selected)
        second = str(serialize_notice([discord.create_message.await_args.kwargs['components']]))
        assert '1 more strike = removal.' not in second
    asyncio.run(run())


def test_sample_uses_one_context_read_for_rows_and_rendering(monkeypatch):
    async def run():
        _, _, store = fixture()
        discord = rest()
        contexts = AsyncMock(side_effect=[
            {'strike_limit': 4, 'help_desk_channel_id': CHANNEL},
            {'strike_limit': 7, 'help_desk_channel_id': None},
        ])
        monkeypatch.setattr('extensions.strike_notice_delivery.warning_context', contexts)
        from uuid import uuid4
        receipt = await send_test(store, discord, {'tag': event()['clan_tag']},
                                  CHANNEL, str(uuid4()), 9)
        assert receipt['state'] == 'sent'
        contexts.assert_awaited_once_with(store.db, GUILD)
        values = discord.create_message.await_args.kwargs
        content = str(serialize_notice([values['components']]))
        assert '3 active strikes' in content
        assert f'1 more strike = removal. Appeal in <#{CHANNEL}>.' in content
        assert values['user_mentions'] == []
        assert values['role_mentions'] is False and values['mentions_everyone'] is False
    asyncio.run(run())
