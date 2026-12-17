"""Shared limit-minus-one copy and read-only saved strike warning context."""
import re

from utils.ints import strict_int
from utils.strike_store import STRIKE_LIMIT, StrikeService
from utils.ticket_rollout import get_rollout


def strike_warning(active_strikes, strike_limit, help_desk_channel_id=None):
    """Return the removal warning only at the current saved limit minus one."""
    if (not strict_int(active_strikes) or not strict_int(strike_limit)
            or not 1 <= strike_limit <= 20 or active_strikes != strike_limit - 1):
        return None
    channel = str(help_desk_channel_id or '')
    if re.fullmatch(r'[1-9][0-9]{14,21}', channel):
        return f'⚠️ 1 more strike = removal. Appeal in <#{channel}>.'
    return '⚠️ 1 more strike = removal.'


async def warning_context(db, guild_id):
    """Read the saved limit and posted Warrior Desk binding without writes."""
    config = (await StrikeService(db).settings(guild_id)
              if getattr(db, 'strike_settings', None) is not None else {})
    limit = config.get('strike_limit', STRIKE_LIMIT)
    channel = None
    if getattr(db, 'ticket_rollout', None) is not None:
        rollout = await get_rollout(db)
        source = rollout.desk_intake if rollout.valid else None
        if source is not None and source.guild_id == int(guild_id):
            channel = str(source.channel_id)
    return {'strike_limit': limit, 'help_desk_channel_id': channel}
