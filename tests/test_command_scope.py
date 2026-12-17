"""Server commands stay out of user-installed DMs; /fwa bases works in DMs."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import hikari
import lightbulb
import pytest

from utils.command_scope import GUILD_ONLY, SERVER_ONLY, apply_server_install_default, refuse_outside_server

U, P = hikari.ApplicationIntegrationType.USER_INSTALL, hikari.ApplicationContextType.PRIVATE_CHANNEL


def _builder(command):
    return asyncio.run(command.as_command_builder(hikari.Locale.EN_US, lambda _: {}))


def test_unset_commands_become_server_install_and_fwa_keeps_dms():
    from extensions.commands.fwa import fwa

    group = lightbulb.Group("scope-test", "Scope test")

    class Plain(lightbulb.SlashCommand, name="scope-plain", description="Scope plain"):
        @lightbulb.invoke
        async def invoke(self, ctx) -> None: ...

    class Menu(lightbulb.UserCommand, name="Scope menu"):
        @lightbulb.invoke
        async def invoke(self, ctx) -> None: ...

    assert apply_server_install_default([group, Plain, Menu, fwa]) == ["scope-test", "scope-plain", "Scope menu"]
    for command in (group, Plain, Menu):
        assert list(_builder(command).integration_types) == list(GUILD_ONLY)
        assert _builder(command).context_types is hikari.UNDEFINED
    assert U in _builder(fwa).integration_types and P in _builder(fwa).context_types
    assert apply_server_install_default([group, Plain, Menu, fwa]) == []


def test_main_applies_default_before_start():
    source = open("main.py", encoding="utf-8").read()
    load = source.index("await client.load_extensions(*all_extensions)")
    apply = source.index("apply_server_install_default(client.registered_commands)")
    assert load < apply < source.index("await client.start()")


@pytest.mark.parametrize("guild_id,refused", [(None, True), (644963518025826315, False)])
def test_refuse_outside_server(guild_id, refused):
    ctx = NS(guild_id=guild_id, respond=AsyncMock())
    assert asyncio.run(refuse_outside_server(ctx)) is refused
    if refused:
        ctx.respond.assert_awaited_once_with(SERVER_ONLY, ephemeral=True)
    else:
        ctx.respond.assert_not_awaited()


def test_every_other_fwa_subcommand_refuses_outside_server():
    import inspect
    from extensions.commands.fwa import chocolate, links, new_th_upgrade, war_plans, weight
    for module in (chocolate, links, new_th_upgrade, war_plans, weight):
        assert inspect.getsource(module).count("if await refuse_outside_server(ctx):") >= 1, module.__name__
    assert inspect.getsource(war_plans).count("if await refuse_outside_server(ctx):") == 2
