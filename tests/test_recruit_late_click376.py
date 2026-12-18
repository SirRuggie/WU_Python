"""Late clicks complete the real Gauntlet handlers using isolated Discord fakes."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import hikari
import pytest

from extensions import components
from extensions.commands.setup import (
    recruit_aboutus, recruit_familyparticulars, recruit_join_family,
    recruit_strikesystem,
)
from utils.gauntlet_routes import NEW_GUILD_ID, route_for


STEPS = [
    ('join-family', recruit_join_family, 'join_family_acknowledge', 1),
    ('about-us', recruit_aboutus, 'aboutus_acknowledge', 2),
    ('strike-system', recruit_strikesystem, 'strikesystem_acknowledge', 3),
    ('family-particulars', recruit_familyparticulars, 'familyparticulars_acknowledge', 4),
]


def missing(code):
    return hikari.NotFoundError('https://example.invalid', {}, b'', 'Expired', code)


class SlottedContext:
    __slots__ = ('user', 'interaction', 'defer', 'respond')

    def __init__(self, action, bot, dead):
        self.user = SimpleNamespace(id=123)
        self.interaction = SimpleNamespace(
            custom_id=action + ':published', guild_id=NEW_GUILD_ID, id=1,
            channel_id=2, execute=AsyncMock(), app=bot,
        )
        self.defer = AsyncMock(side_effect=missing(10062) if dead else None)
        self.respond = AsyncMock()


def install_step(monkeypatch, key, module, action, *, dead, existing=False, fail_role=False):
    role, _channel = route_for(key, NEW_GUILD_ID)
    order = []
    async def assign(**kwargs):
        order.append('role')
        if fail_role:
            raise RuntimeError('Synthetic role grant failure')
    rest = SimpleNamespace(
        fetch_channel=AsyncMock(return_value=SimpleNamespace(guild_id=NEW_GUILD_ID)),
        fetch_member=AsyncMock(return_value=SimpleNamespace(role_ids=[role] if existing else [])),
        add_role_to_member=AsyncMock(side_effect=assign),
        create_message=AsyncMock(),
        fetch_messages=Mock(return_value=SimpleNamespace(limit=AsyncMock(return_value=[]))),
    )
    bot = SimpleNamespace(rest=rest)
    ctx = SlottedContext(action, bot, dead)
    async def track(*args):
        order.append('tracking')
    tracking = AsyncMock(side_effect=track)
    events = Mock()
    monkeypatch.setattr(module, 'track_progress', tracking)
    monkeypatch.setattr(module, 'gauntlet_event', events)
    handler = getattr(module, 'on_' + action)
    async def invoke(**kwargs):
        await handler(bot=bot, mongo=object(), **kwargs)
    original = components.registered_functions[action]
    monkeypatch.setitem(components.registered_functions, action, replace(original, fn=invoke))
    return ctx, bot, tracking, events, order


@pytest.mark.parametrize('key,module,action,stage', STEPS)
@pytest.mark.parametrize('dead', [False, True])
@pytest.mark.parametrize('existing', [False, True])
def test_real_dispatch_preserves_role_and_tracking_before_private_reply(
        monkeypatch, key, module, action, stage, dead, existing):
    ctx, bot, tracking, events, order = install_step(
        monkeypatch, key, module, action, dead=dead, existing=existing)
    asyncio.run(components.component_handler(ctx, mongo=object()))
    assert bot.rest.add_role_to_member.await_count == (0 if existing else 1)
    tracking.assert_awaited_once()
    assert tracking.await_args.args[1:] == (NEW_GUILD_ID, 123, stage)
    assert order == (['tracking'] if existing else ['role', 'tracking'])
    assert ctx.interaction.execute.await_count == (0 if dead else 1)
    bot.rest.create_message.assert_not_awaited()
    ctx.respond.assert_not_awaited()
    assert not components.interaction_token_dead(ctx)
    if dead:
        events.assert_any_call('reply_skipped_token_expired')
        bot.rest.fetch_messages.assert_not_called()
    else:
        assert ctx.interaction.execute.await_args.kwargs['flags'] & hikari.MessageFlag.EPHEMERAL


@pytest.mark.parametrize('key,module,action,stage', STEPS)
def test_role_failure_on_late_click_still_reports_exact_failure(
        monkeypatch, key, module, action, stage):
    ctx, bot, tracking, events, order = install_step(
        monkeypatch, key, module, action, dead=True, fail_role=True)
    asyncio.run(components.component_handler(ctx, mongo=object()))
    tracking.assert_not_awaited()
    ctx.interaction.execute.assert_not_awaited()
    ctx.respond.assert_not_awaited()
    bot.rest.create_message.assert_awaited_once()
    alert = bot.rest.create_message.await_args.kwargs['content']
    user_line = next(line for line in alert.splitlines() if line.startswith('User message:'))
    assert user_line.endswith(' (not delivered: late click)')
    assert 'RuntimeError: Synthetic role grant failure' in alert
    events.assert_any_call('reply_skipped_token_expired')


@pytest.mark.parametrize('code', [10015, 10062, 99999])
@pytest.mark.parametrize('dead', [False, True])
def test_only_expired_reply_codes_skip_dispatcher_failure(monkeypatch, caplog, code, dead):
    name = 'late_click376_probe'
    async def fail(**kwargs):
        assert components.interaction_token_dead(kwargs['ctx']) is dead
        raise missing(code)
    template = components.registered_functions['join_family_acknowledge']
    monkeypatch.setitem(components.registered_functions, name, replace(template, name=name, fn=fail))
    ctx = SlottedContext(name, SimpleNamespace(rest=object()), dead)
    refuse = AsyncMock()
    events = Mock()
    monkeypatch.setattr(components, '_refuse', refuse)
    monkeypatch.setattr(components, 'gauntlet_event', events)
    asyncio.run(components.component_handler(ctx, mongo=object()))
    if dead and code in (10015, 10062):
        refuse.assert_not_awaited()
        events.assert_any_call('reply_skipped_token_expired')
        assert 'custom_id=' in caplog.text and 'user=123' in caplog.text
    else:
        refuse.assert_awaited_once()
        assert 'ref ' in refuse.await_args.args[1]
    assert not components.interaction_token_dead(ctx)


def test_expired_context_does_not_hide_unrelated_failure(monkeypatch):
    name = 'late_click376_value_error'
    async def fail(**kwargs):
        raise ValueError('Synthetic failure')
    template = components.registered_functions['join_family_acknowledge']
    monkeypatch.setitem(components.registered_functions, name, replace(template, name=name, fn=fail))
    ctx = SlottedContext(name, SimpleNamespace(rest=object()), True)
    refuse = AsyncMock()
    monkeypatch.setattr(components, '_refuse', refuse)
    asyncio.run(components.component_handler(ctx, mongo=object()))
    refuse.assert_awaited_once()
    assert 'ref ' in refuse.await_args.args[1]
    assert not components.interaction_token_dead(ctx)


def test_concurrent_live_click_has_its_own_reply_state(monkeypatch):
    name = 'late_click376_parallel'
    late_started = asyncio.Event()
    live_finished = asyncio.Event()
    async def handle(ctx, **kwargs):
        if components.interaction_token_dead(ctx):
            late_started.set()
            await live_finished.wait()
            assert components.interaction_token_dead(ctx)
        else:
            await late_started.wait()
            await ctx.interaction.execute(content='Live reply')
            live_finished.set()
    template = components.registered_functions['join_family_acknowledge']
    monkeypatch.setitem(components.registered_functions, name, replace(template, name=name, fn=handle))
    bot = SimpleNamespace(rest=object())
    late, live = SlottedContext(name, bot, True), SlottedContext(name, bot, False)
    async def run():
        await asyncio.gather(
            components.component_handler(late, mongo=object()),
            components.component_handler(live, mongo=object()),
        )
    asyncio.run(run())
    late.interaction.execute.assert_not_awaited()
    live.interaction.execute.assert_awaited_once()
    assert not components.interaction_token_dead(late)



def test_token_helper_is_false_outside_handler_scope():
    assert components.interaction_token_dead(None) is False
    assert components.interaction_token_dead(object()) is False


@pytest.mark.parametrize('code', [None, 99999])
def test_unidentified_defer_failure_follows_dispatch_error_path(monkeypatch, code):
    name = 'late_click376_unidentified_defer'
    handler = AsyncMock()
    template = components.registered_functions['join_family_acknowledge']
    monkeypatch.setitem(components.registered_functions, name, replace(template, name=name, fn=handler))
    ctx = SlottedContext(name, SimpleNamespace(rest=object()), False)
    error = missing(99999)
    if code is None:
        del error.code
    ctx.defer.side_effect = error
    refuse = AsyncMock()
    monkeypatch.setattr(components, '_refuse', refuse)
    # An intentionally malformed HTTP exception cannot format its own traceback.
    monkeypatch.setattr(components._log, 'exception', Mock())
    asyncio.run(components.component_handler(ctx, mongo=object()))
    handler.assert_not_awaited()
    refuse.assert_awaited_once()
    assert 'ref ' in refuse.await_args.args[1]
    assert components.interaction_token_dead(ctx) is False
