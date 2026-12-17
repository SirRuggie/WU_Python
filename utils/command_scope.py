"""Keep server commands out of user-installed DMs.

With User Install on, Discord offers every command that has no
integration_types in DMs and group DMs too. Those commands expect a server, so
mark them as server-install only. Commands that set their own value (such as
/fwa, which allows DMs for /fwa bases) keep it. Contexts stay unset, so bot DMs work as before.
"""
import hikari
import lightbulb

GUILD_ONLY = (hikari.ApplicationIntegrationType.GUILD_INSTALL,)


def apply_server_install_default(commands) -> list[str]:
    changed = []
    for command in commands:
        if isinstance(command, lightbulb.Group):
            if command.integration_types is hikari.UNDEFINED:
                # Group is a frozen dataclass; set the field before sync.
                object.__setattr__(command, "integration_types", GUILD_ONLY)
                changed.append(command.name)
            continue
        data = getattr(command, "_command_data", None)
        if data is not None and data.integration_types is hikari.UNDEFINED:
            object.__setattr__(data, "integration_types", GUILD_ONLY)
            changed.append(data.name)
    return changed

SERVER_ONLY = "Use this in the server."


async def refuse_outside_server(ctx) -> bool:
    """Answer and return True when a server command runs in a DM."""
    interaction = getattr(ctx, "interaction", None)
    if getattr(ctx, "guild_id", None) is None and getattr(interaction, "guild_id", None) is None:
        await ctx.respond(SERVER_ONLY, ephemeral=True)
        return True
    return False
