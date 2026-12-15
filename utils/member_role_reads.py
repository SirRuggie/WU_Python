"""Shared read-only Discord snapshot and configured member-role choices."""

import asyncio

import hikari

from utils import server_roles, town_halls


async def role_snapshot(rest, guild_id, user_id):
    """Read current role definitions and the target member without cache fallback."""
    async def member():
        try:
            return await rest.fetch_member(guild_id, user_id)
        except hikari.NotFoundError:
            return None

    roles, target = await asyncio.gather(rest.fetch_roles(guild_id), member())
    return {int(role.id): role for role in roles}, target


async def role_choices(mongo, guild_id, kind, *, town_hall_ids=()):
    """The My roles registries, with Town Hall ownership taking precedence."""
    if kind == "th":
        return [dict(role_id=str(item["role_id"]), label=f"TH{item['level']}",
                     short_line="", level=item["level"], emoji=item["emoji"])
                for item in await town_halls.role_choices(mongo, guild_id)]
    rows = await server_roles.panel_roles(mongo, guild_id)
    hidden = set(map(str, town_hall_ids))
    return [{**row, "role_id": str(row["role_id"])}
            for row in rows if str(row["role_id"]) not in hidden]
