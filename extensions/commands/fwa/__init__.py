import hikari
import lightbulb

# WARNING: this `loader` is SHARED by every /fwa command module (each does
# `from extensions.commands.fwa import loader, fwa`). lightbulb re-adds this loader to
# the client once per fwa module that loads, so ANY `@loader.listener(...)` attached to
# it fires once PER fwa module (~9x), not once. If you add a listener here, guard it to
# run a single time or put it on a module-local
# Loader instead. Commands and components are fine; event listeners are the trap.
loader = lightbulb.Loader()
# /fwa shows in DMs too so /fwa bases works there. Discord sets this per
# top-level command, so the other subcommands refuse outside the server.
fwa = lightbulb.Group(
    "fwa", "All FWA-related commands",
    integration_types=[hikari.ApplicationIntegrationType.GUILD_INSTALL, hikari.ApplicationIntegrationType.USER_INSTALL],
    contexts=[hikari.ApplicationContextType.GUILD, hikari.ApplicationContextType.BOT_DM,
              hikari.ApplicationContextType.PRIVATE_CHANNEL],
)

# Import all FWA modules
from . import bases
from . import chocolate
from . import links
from . import new_th_upgrade
from . import war_plans
from . import weight
from . import weight_save

__all__ = ["loader", "fwa"]
