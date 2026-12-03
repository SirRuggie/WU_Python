"""Synthetic /manage entry and explicit update contracts for linked public posts."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions.commands import content, manage
from test_manage_dashboard import context
from test_roles_clan_links_283 import legacy_family_post_components
from utils.family_links_content import DEFAULT_SECTIONS, panel_components


def run(coro):
    return asyncio.run(coro)


def fixture(monkeypatch, *, author=999, permissions=hikari.Permissions.MANAGE_GUILD):
    ctx = context(guild=123, permissions=permissions)
    ctx.interaction.application_id = 999
    components = legacy_family_post_components()
    bot = SimpleNamespace(rest=SimpleNamespace(
        fetch_channel=AsyncMock(return_value=SimpleNamespace(guild_id=123)),
        fetch_message=AsyncMock(return_value=SimpleNamespace(
            author=SimpleNamespace(id=author), components=components)),
        edit_message=AsyncMock(return_value=SimpleNamespace(components=components)),
        create_message=AsyncMock(),
    ))
    ctx.interaction.app = bot
    config = SimpleNamespace(find_one=AsyncMock(return_value=None),
                             update_one=AsyncMock(), delete_one=AsyncMock())
    mongo = SimpleNamespace(bot_config=config)
    monkeypatch.setattr(manage, 'insert_state', AsyncMock())
    monkeypatch.setattr(content, 'template_for', AsyncMock(return_value=(list(DEFAULT_SECTIONS), {}, 0)))
    drafts = []
    async def new_draft(_mongo, state):
        draft = dict(state, _id='draft')
        drafts.append(draft)
        return draft
    monkeypatch.setattr(content, 'new_draft', new_draft)
    remembered = AsyncMock()
    monkeypatch.setattr(content, 'remember_published', remembered)
    return ctx, mongo, bot, drafts, remembered


def invoke(ctx, mongo, link, *, section=None):
    command = manage.Manage()
    command.section = section
    command.message_link = link
    run(command.invoke(ctx, mongo=mongo))


def test_manage_link_loads_legacy_post_then_only_explicit_update_links_it(monkeypatch):
    ctx, mongo, bot, drafts, remembered = fixture(monkeypatch)
    invoke(ctx, mongo, 'https://discord.com/channels/123/456/789')
    state = drafts[-1]
    assert state['document'] == 'family-links' and state['view'] == 'document'
    assert state['target']['channel_id'] == 456 and state['target']['message_id'] == 789
    assert state['sections'] == list(DEFAULT_SECTIONS)
    assert state['manage_token']
    assert not content.has_unsaved_edits(state)
    assert ctx.defer.await_count == 1
    rendered = ctx.interaction.edit_initial_response.await_args.kwargs['components']
    assert 'Update published post' in str([part.build() for part in rendered])
    remembered.assert_not_awaited()
    mongo.bot_config.update_one.assert_not_awaited()
    bot.rest.edit_message.assert_not_awaited()
    bot.rest.create_message.assert_not_awaited()
    monkeypatch.setattr(content, 'load', AsyncMock(return_value=(state, None)))
    monkeypatch.setattr(content, 'render', AsyncMock(return_value=panel_components()))
    run(content.publish.__wrapped__._func(ctx=ctx, action_id='draft', mongo=mongo, bot=bot))
    bot.rest.edit_message.assert_awaited_once()
    assert bot.rest.edit_message.await_args.args == (456, 789)
    assert bot.rest.edit_message.await_args.kwargs['user_mentions'] is False
    remembered.assert_awaited_once_with(mongo, 123, 'family-links', 456, 789, 1)
    assert drafts[-1]['target']['tracked'] is True
    bot.rest.create_message.assert_not_awaited()


@pytest.mark.parametrize('kind,expected', [
    ('other-guild', 'Paste a message link from this server.'),
    ('channel-guild', 'Paste a message link from this server.'),
    ('foreign-author', 'Select a supported post.'),
    ('malformed', 'Paste a message link from this server.'),
    ('shape', 'The content dashboard does not support the layout of that post.'),
])
def test_manage_link_preserves_existing_post_guards(monkeypatch, kind, expected):
    ctx, mongo, bot, drafts, remembered = fixture(monkeypatch, author=888 if kind == 'foreign-author' else 999)
    link = 'https://discord.com/channels/124/456/789' if kind == 'other-guild' else 'https://discord.com/channels/123/456/789'
    if kind == 'malformed':
        link = 'not a link'
    if kind == 'channel-guild':
        bot.rest.fetch_channel.return_value.guild_id = 124
    if kind == 'shape':
        bot.rest.fetch_message.return_value.components.append(hikari.impl.TextDisplayComponentBuilder(content='Unexpected'))
    invoke(ctx, mongo, link)
    assert expected in '\n'.join(node.content for node in content.text_nodes(ctx.interaction.edit_initial_response.await_args.kwargs['components']))
    assert drafts[-1]['view'] == 'root' and 'target' not in drafts[-1]
    bot.rest.edit_message.assert_not_awaited()
    remembered.assert_not_awaited()


def test_manage_link_requires_editor_access_before_reading_post(monkeypatch):
    ctx, mongo, bot, drafts, remembered = fixture(monkeypatch, permissions=hikari.Permissions.NONE)
    invoke(ctx, mongo, 'https://discord.com/channels/123/456/789')
    assert ctx.interaction.edit_initial_response.await_args.kwargs['content'] == 'You do not have access to that workspace.'
    bot.rest.fetch_channel.assert_not_awaited()
    bot.rest.fetch_message.assert_not_awaited()
    manage.insert_state.assert_not_awaited()
    remembered.assert_not_awaited()
    assert drafts == []


@pytest.mark.parametrize('failure', ['stale', 'rest', 'pointer'])
def test_failed_or_uncertain_update_never_retries_or_persists_unconfirmed_post(monkeypatch, failure):
    ctx, mongo, bot, drafts, remembered = fixture(monkeypatch)
    invoke(ctx, mongo, 'https://discord.com/channels/123/456/789')
    state = drafts[-1]
    monkeypatch.setattr(content, 'load', AsyncMock(return_value=(state, None)))
    monkeypatch.setattr(content, 'render', AsyncMock(return_value=panel_components()))
    if failure == 'stale':
        bot.rest.fetch_message.return_value.author.id = 888
    elif failure == 'rest':
        bot.rest.edit_message.side_effect = OSError('unconfirmed')
    else:
        remembered.side_effect = OSError('pointer unavailable')
    result = run(content.publish.__wrapped__._func(ctx=ctx, action_id='draft', mongo=mongo, bot=bot))
    text = '\n'.join(node.content for node in content.text_nodes(result))
    if failure == 'stale':
        bot.rest.edit_message.assert_not_awaited()
        remembered.assert_not_awaited()
        assert 'changed since this draft opened' in text
    elif failure == 'rest':
        bot.rest.edit_message.assert_awaited_once()
        remembered.assert_not_awaited()
        assert 'will not retry automatically' in text
    else:
        bot.rest.edit_message.assert_awaited_once()
        remembered.assert_awaited_once()
        assert 'do not retry this update' in text
        assert drafts[-1]['target']['tracked'] is False
    bot.rest.create_message.assert_not_awaited()
