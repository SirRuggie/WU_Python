"""Keep server commands out of user-installed DMs.

With User Install on, Discord offers every command that has no
integration_types in DMs and group DMs too. Those commands expect a server, so
mark them as server-install only. Commands that set their own value (such as
/fwa-base) keep it. Contexts stay unset, so bot DMs work as before.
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
