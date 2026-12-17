"""Server commands stay out of user-installed DMs; /fwa-base keeps its DM scope."""
import asyncio

import hikari
import lightbulb

from utils.command_scope import GUILD_ONLY, apply_server_install_default


def _builder(command):
    return asyncio.run(command.as_command_builder(hikari.Locale.EN_US, lambda _: {}))


def test_unset_commands_become_server_install_and_set_ones_are_kept():
    from extensions.commands.dm_base import DmBase

    group = lightbulb.Group("scope-test", "Scope test")

    class Plain(lightbulb.SlashCommand, name="scope-plain", description="Scope plain"):
        @lightbulb.invoke
        async def invoke(self, ctx) -> None: ...

    class Menu(lightbulb.UserCommand, name="Scope menu"):
        @lightbulb.invoke
        async def invoke(self, ctx) -> None: ...

    changed = apply_server_install_default([group, Plain, Menu, DmBase])
    assert changed == ["scope-test", "scope-plain", "Scope menu"]
    for command in (group, Plain, Menu):
        assert list(_builder(command).integration_types) == list(GUILD_ONLY)
        assert _builder(command).context_types is hikari.UNDEFINED
    assert list(_builder(DmBase).integration_types) == [hikari.ApplicationIntegrationType.USER_INSTALL]
    assert apply_server_install_default([group, Plain, Menu, DmBase]) == []


def test_fwa_group_is_server_install_after_default():
    from extensions.commands.fwa import fwa

    apply_server_install_default([fwa])
    assert list(_builder(fwa).integration_types) == list(GUILD_ONLY)


def test_main_applies_default_before_start():
    source = open("main.py", encoding="utf-8").read()
    load = source.index("await client.load_extensions(*all_extensions)")
    apply = source.index("apply_server_install_default(client.registered_commands)")
    start = source.index("await client.start()")
    assert load < apply < start
