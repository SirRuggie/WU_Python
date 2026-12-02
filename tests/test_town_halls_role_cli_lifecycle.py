"""REST lifecycle coverage for the shared Town Hall/Server roles CLI read."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import hikari
import pytest

from tools import migrate_town_halls as migration
from utils import dashboard_access, role_permissions


@pytest.fixture
def role_read(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "fixture.fake.token")
    me = SimpleNamespace(id=42)
    guild = SimpleNamespace(id=123, owner_id=456)
    roles = [SimpleNamespace(id=10), SimpleNamespace(id=11)]
    member = SimpleNamespace(id=42)
    rest = SimpleNamespace(
        fetch_my_user=AsyncMock(return_value=me),
        fetch_guild=AsyncMock(return_value=guild),
        fetch_roles=AsyncMock(return_value=roles),
        fetch_member=AsyncMock(return_value=member),
    )
    grants = AsyncMock(return_value={"11"})
    monkeypatch.setattr(dashboard_access, "dashboard_role_grants", grants)
    selectable = Mock(return_value=True)
    monkeypatch.setattr(role_permissions, "role_is_self_selectable", selectable)
    return SimpleNamespace(rest=rest, grants=grants, selectable=selectable)


def fake_app(monkeypatch, rest):
    events = []

    class Client:
        async def __aenter__(self):
            events.append("client enter")
            return rest

        async def __aexit__(self, *_):
            events.append("client exit")

    app = SimpleNamespace(
        start=AsyncMock(side_effect=lambda: events.append("app start")),
        acquire=Mock(return_value=Client()),
        close=AsyncMock(side_effect=lambda: events.append("app close")),
    )
    monkeypatch.setattr(hikari, "RESTApp", Mock(return_value=app))
    return app, events


def test_shared_role_read_starts_app_and_closes_client_then_app(monkeypatch, role_read):
    app, events = fake_app(monkeypatch, role_read.rest)
    assert asyncio.run(migration.safe_discord_roles(object(), 123)) == {"10"}
    assert events == ["app start", "client enter", "client exit", "app close"]
    app.acquire.assert_called_once_with("fixture.fake.token", token_type=hikari.TokenType.BOT)
    role_read.rest.fetch_member.assert_awaited_once_with(123, 42)
    adapted, bot, selected_role = role_read.selectable.call_args.args
    assert adapted.get_role(10).id == selected_role.id == 10
    assert adapted.get_member(42).id == bot.get_me().id == 42


@pytest.mark.parametrize("error", [RuntimeError("fixture failure"), asyncio.CancelledError()])
def test_fetch_error_or_cancellation_closes_both_resources(monkeypatch, role_read, error):
    app, events = fake_app(monkeypatch, role_read.rest)
    role_read.rest.fetch_my_user.side_effect = error
    with pytest.raises(type(error)):
        asyncio.run(migration.safe_discord_roles(object(), 123))
    assert events == ["app start", "client enter", "client exit", "app close"]
    app.close.assert_awaited_once()
    role_read.grants.assert_not_awaited()


def test_acquire_failure_closes_started_app(monkeypatch, role_read):
    app, events = fake_app(monkeypatch, role_read.rest)
    app.acquire.side_effect = RuntimeError("fixture acquire failure")
    with pytest.raises(RuntimeError, match="fixture acquire failure"):
        asyncio.run(migration.safe_discord_roles(object(), 123))
    assert events == ["app start", "app close"]
    app.close.assert_awaited_once()


def test_start_failure_does_not_close_an_unstarted_app(monkeypatch, role_read):
    app, _ = fake_app(monkeypatch, role_read.rest)
    app.start.side_effect = RuntimeError("fixture startup failure")
    with pytest.raises(RuntimeError, match="fixture startup failure"):
        asyncio.run(migration.safe_discord_roles(object(), 123))
    app.acquire.assert_not_called()
    app.close.assert_not_awaited()


def test_missing_token_does_not_construct_a_rest_app(monkeypatch):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    factory = Mock()
    monkeypatch.setattr(hikari, "RESTApp", factory)
    with pytest.raises(ValueError, match="DISCORD_TOKEN is not set"):
        asyncio.run(migration.safe_discord_roles(object(), 123))
    factory.assert_not_called()


@pytest.mark.parametrize("error", [None, RuntimeError("fixture failure"), asyncio.CancelledError()])
def test_installed_hikari_app_lifecycle_without_network(monkeypatch, role_read, error):
    """Exercise real start/acquire/close while every request method is synthetic."""
    instances = []
    closed = []
    original_start = hikari.RESTApp.start
    original_close = hikari.RESTApp.close

    async def record_start(instance):
        instances.append(instance)
        await original_start(instance)

    async def record_close(instance):
        await original_close(instance)
        closed.append(instance)

    monkeypatch.setattr(hikari.RESTApp, "start", record_start)
    monkeypatch.setattr(hikari.RESTApp, "close", record_close)
    for name in ("fetch_my_user", "fetch_guild", "fetch_roles", "fetch_member"):
        monkeypatch.setattr(hikari.impl.RESTClientImpl, name, getattr(role_read.rest, name))
    monkeypatch.setattr(
        hikari.impl.RESTClientImpl, "_request",
        AsyncMock(side_effect=AssertionError("unexpected network request")),
    )
    if error is None:
        assert asyncio.run(migration.safe_discord_roles(object(), 123)) == {"10"}
    else:
        role_read.rest.fetch_my_user.side_effect = error
        with pytest.raises(type(error)):
            asyncio.run(migration.safe_discord_roles(object(), 123))
    assert len(instances) == 1 and type(instances[0]) is hikari.RESTApp
    assert closed == instances


def test_installed_hikari_waits_for_failed_fetch_siblings_before_closing(monkeypatch, role_read):
    """A failed role fetch cannot leave sibling reads using a closed client."""
    events = []
    original_client_close = hikari.impl.RESTClientImpl.close
    original_app_close = hikari.RESTApp.close

    async def client_close(instance):
        events.append("client close")
        await original_client_close(instance)

    async def app_close(instance):
        events.append("app close")
        await original_app_close(instance)

    async def scenario():
        started = 0
        siblings_started = asyncio.Event()

        async def sibling():
            nonlocal started
            started += 1
            if started == 2:
                siblings_started.set()
            try:
                await asyncio.Future()
            finally:
                # Cleanup itself suspends so cancellation must be awaited.
                await asyncio.sleep(0)
                events.append("sibling stopped")

        async def failed_roles():
            await siblings_started.wait()
            raise RuntimeError("fixture roles unavailable")

        async def request(_client, route, **_kwargs):
            assert route.method == "GET"
            if route.compiled_path == "/users/@me":
                return {"id": "42", "username": "fixture", "discriminator": "0",
                        "avatar": None, "bot": True, "mfa_enabled": False, "flags": 0}
            if route.compiled_path == "/guilds/123/roles":
                return await failed_roles()
            assert route.compiled_path in {"/guilds/123", "/guilds/123/members/42"}
            return await sibling()

        monkeypatch.setattr(hikari.impl.RESTClientImpl, "_request", request)
        with pytest.raises(RuntimeError, match="fixture roles unavailable"):
            await migration.safe_discord_roles(object(), 123)

    monkeypatch.setattr(hikari.impl.RESTClientImpl, "close", client_close)
    monkeypatch.setattr(hikari.RESTApp, "close", app_close)
    monkeypatch.setattr(
        hikari.impl.RESTClientImpl, "_request",
        AsyncMock(side_effect=AssertionError("unexpected network request")),
    )
    asyncio.run(scenario())
    assert events == ["sibling stopped", "sibling stopped", "client close", "app close"]
    role_read.grants.assert_not_awaited()


def test_installed_hikari_deserializes_role_reads_and_enforces_policy(monkeypatch):
    """Only the HTTP boundary and the owned grants read use synthetic responses."""
    monkeypatch.setenv("DISCORD_TOKEN", "fixture.fake.token")
    user = {"id": "42", "username": "fixture", "discriminator": "0", "avatar": None,
            "bot": True, "mfa_enabled": False, "flags": 0}

    def role(identifier, position, permissions=0, managed=False):
        return {"id": str(identifier), "name": "Fixture role", "color": 0, "hoist": False,
                "position": position, "permissions": str(permissions), "managed": managed,
                "mentionable": False}

    roles = [role(123, 0), role(10, 1), role(11, 2), role(12, 3, 8),
             role(13, 4, managed=True), role(14, 11), role(50, 10, 268435456)]
    guild = {"id": "123", "name": "Fixture guild", "icon": None, "features": [],
             "splash": None, "owner_id": "456", "afk_channel_id": None, "afk_timeout": 300,
             "verification_level": 0, "default_message_notifications": 0,
             "explicit_content_filter": 0, "mfa_level": 0, "application_id": None,
             "system_channel_id": None, "system_channel_flags": 0, "rules_channel_id": None,
             "vanity_url_code": None, "description": None, "banner": None, "premium_tier": 0,
             "preferred_locale": "en-US", "public_updates_channel_id": None, "nsfw_level": 0,
             "max_members": 100, "max_presences": None, "roles": roles, "emojis": [], "stickers": []}
    member = {"user": user, "roles": ["50"], "joined_at": None}
    responses = {"/users/@me": user, "/guilds/123": guild, "/guilds/123/roles": roles,
                 "/guilds/123/members/42": member}
    requested = []

    async def request(_client, route, **_kwargs):
        requested.append((route.method, route.compiled_path))
        assert route.method == "GET"
        return responses[route.compiled_path]

    monkeypatch.setattr(hikari.impl.RESTClientImpl, "_request", request)
    monkeypatch.setattr(dashboard_access, "dashboard_role_grants", AsyncMock(return_value={"11"}))
    assert asyncio.run(migration.safe_discord_roles(object(), 123)) == {"10"}
    assert set(requested) == {("GET", path) for path in responses}
