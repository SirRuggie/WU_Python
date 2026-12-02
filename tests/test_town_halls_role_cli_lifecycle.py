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
