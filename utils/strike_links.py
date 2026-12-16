"""Strike-only ownership choices using provider candidates and server membership."""

from dataclasses import dataclass, field


class StrikeMemberRoles(list):
    """Keep the role resolver iterable while retaining a confirmed member lookup."""

    def __init__(self, role_ids=(), *, in_server, display_name=''):
        super().__init__(role_ids)
        self.in_server = bool(in_server)
        self.display_name = str(display_name or '')


@dataclass(frozen=True)
class StrikeOwner:
    member_id: int | None
    status: str
    reason: str | None = None
    candidates: dict[str, int] = field(default_factory=dict)
    display_name: str = ''
    roles: object = None
    pending: bool = False


def _member_id(value):
    if isinstance(value, bool):
        return None
    text = str(value or '')
    return int(text) if text.isascii() and text.isdigit() and int(text) > 0 else None


async def choose_owner(guild_id, player, links, role_resolver):
    """An in-server candidate wins alone; otherwise ClashPerk wins a known tie."""
    owners = getattr(links, 'owners', {})
    if player not in getattr(links, 'conflicts', ()):
        owner = _member_id(owners.get(player))
        return StrikeOwner(owner, 'linked' if owner is not None else 'unlinked')
    if player in getattr(links, 'multiple_provider_owners', ()):
        return StrikeOwner(None, 'unknown', 'multiple_provider_owners', pending=True)
    per_provider = getattr(links, 'provider_owners', {}).get(player, {})
    candidates = {label: _member_id(per_provider.get(provider))
                  for label, provider in (('clashking', 'ClashKing'), ('clashperk', 'ClashPerk'))}
    if role_resolver is None or any(value is None for value in candidates.values()):
        return StrikeOwner(None, 'unknown', 'membership_unavailable', pending=True)
    snapshots = {}
    for member_id in dict.fromkeys(candidates.values()):
        try:
            found = await role_resolver(int(guild_id), member_id)
        except Exception:
            found = None
        if found is None:
            return StrikeOwner(None, 'unknown', 'membership_unavailable', candidates=candidates, pending=True)
        snapshots[member_id] = found
    present = [member_id for member_id, found in snapshots.items()
               if getattr(found, 'in_server', True)]
    owner = present[0] if len(present) == 1 else candidates['clashperk']
    reason = 'in_server' if len(present) == 1 else 'clashperk_preferred'
    chosen = snapshots[owner]
    name = getattr(chosen, 'display_name', '') or 'Member'
    return StrikeOwner(owner, 'resolved_conflict', reason, candidates, name, chosen)
