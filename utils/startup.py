"""Startup helpers shared by the bot entry point and its tests."""

from __future__ import annotations

import ast
import asyncio
import os
from collections.abc import Iterable
from pathlib import Path

import coc

from utils import coc_compat


COMMANDS_ROOT = Path("extensions/commands")

# Development-only command modules retained for future visual testing. Removing
# a module stem here re-enables its normal loader discovery.
DISABLED_PREVIEW_EXTENSIONS = frozenset({
    "cards_bulk_preview",
    "cards_preview",
    "poll_bar_preview",
})

# Features switched off but kept in the tree. The Clash of Cards event
# ended in September 2026; remove its three entries here to run it again.
RETIRED_EXTENSIONS = frozenset({
    "extensions.commands.cards",
    "extensions.commands.clan.list",
    "extensions.commands.clan.info_hub.info",
    "extensions.tasks.cards_sticky",
    "extensions.tasks.cards_deadlines",
})

# The one guild that ever sees the permanent `/tickets` thread-ticket group.
# Owner decision: registered only in Warriors United (644963518025826315) so
# the legacy servers never see it. The old `/ticket` group is retired.
# See docs/deployment.md "Configuration".
TICKETS_GUILD_ID_DEFAULT = 644963518025826315


def tickets_guild_id() -> int:
    """``TICKETS_GUILD_ID`` from the environment, read fresh on every call.

    Reading this at call time (rather than caching it in a module constant)
    matters because ``main.py`` calls ``load_dotenv()`` before importing the
    command extensions; a module-level read would run before the `.env` file
    is loaded and the documented override would never take effect. An unset,
    unparseable, or non-positive value must not crash extension loading for
    the whole bot; it falls back to the configured default guild and prints
    a warning.
    """
    raw = os.getenv("TICKETS_GUILD_ID", "").strip()
    if not raw:
        return TICKETS_GUILD_ID_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        print(
            f"[Startup] TICKETS_GUILD_ID={raw!r} is not an integer; "
            f"using default {TICKETS_GUILD_ID_DEFAULT}"
        )
        return TICKETS_GUILD_ID_DEFAULT
    if value <= 0:
        print(
            f"[Startup] TICKETS_GUILD_ID={raw!r} must be a positive guild ID; "
            f"using default {TICKETS_GUILD_ID_DEFAULT}"
        )
        return TICKETS_GUILD_ID_DEFAULT
    return value


def _binds_loader(module_path: Path) -> bool:
    """Return whether a module exposes a top-level name named ``loader``.

    Lightbulb treats every Python file passed to ``load_extensions`` as an
    extension candidate.  The command tree also contains renderers, parsers,
    and other helpers, so walking every ``.py`` file produces warning noise and
    imports modules that were never intended to be entry points.

    All extension entry points in this repository either create ``loader`` or
    import a shared package loader.  Inspecting the syntax avoids importing a
    helper merely to discover that it has no loader.
    """
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id == "loader" for target in targets):
                return True
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if (alias.asname or alias.name.rsplit(".", 1)[-1]) == "loader":
                    return True
    return False


def load_cogs(disallowed: set[str], disallowed_folders: set[str] | None = None) -> list[str]:
    """Discover command extension entry points, in deterministic order."""
    disallowed_folders = disallowed_folders or set()
    file_list: list[str] = []

    for full_path in sorted(COMMANDS_ROOT.rglob("*.py")):
        relative = full_path.relative_to(COMMANDS_ROOT)
        if full_path.name.startswith("__"):
            continue
        if any(part in disallowed_folders for part in relative.parts[:-1]):
            continue
        if (
            full_path.stem in disallowed
            or full_path.stem in DISABLED_PREVIEW_EXTENSIONS
        ):
            continue

        module_parts = (*COMMANDS_ROOT.parts, *relative.with_suffix("").parts)
        module_name = ".".join(module_parts)
        if module_name in RETIRED_EXTENSIONS:
            continue
        if not _binds_loader(full_path):
            continue

        file_list.append(module_name)

    return file_list


def unique_extensions(*groups: Iterable[str]) -> list[str]:
    """Merge extension groups without changing first-load order."""
    return list(dict.fromkeys(extension for group in groups for extension in group))


def active_extensions(extensions: Iterable[str]) -> list[str]:
    """Return ``extensions`` in order, minus anything in ``RETIRED_EXTENSIONS``.

    ``RETIRED_EXTENSIONS`` is the single switch for a retired feature: its
    modules stay in the explicit extension lists so the code documents what
    exists; ``load_cogs`` skips them at discovery and this filter is the last
    guard before ``load_extensions``.
    """
    return [extension for extension in extensions if extension not in RETIRED_EXTENSIONS]


def create_clash_client(*, loop: asyncio.AbstractEventLoop | None = None) -> coc.Client:
    """Create coc.py on the active bot loop.

    coc.py 3.10 still falls back to ``asyncio.get_event_loop()`` in its
    constructor.  Python 3.12 warns when that happens before ``bot.run()`` has
    installed a loop, and a future Python release will make it an error.
    """
    active_loop = loop or asyncio.get_running_loop()
    coc_compat.apply()
    return coc.Client(
        loop=active_loop,
        base_url="https://api.clashofclans.com/v1",
        load_game_data=coc.LoadGameData(default=False),
        raw_attribute=True,
    )


async def create_authenticated_clash_client(
    api_token: str, *, loop: asyncio.AbstractEventLoop | None = None
) -> coc.Client:
    """Create and authenticate the official API client before boot continues."""
    token = api_token.strip()
    if not token:
        raise RuntimeError("COC_API_TOKEN is required for the official Clash API.")

    client = create_clash_client(loop=loop)
    await client.login_with_tokens(token)
    return client
