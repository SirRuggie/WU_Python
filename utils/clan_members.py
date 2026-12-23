"""Pure presentation of current clan membership; no storage or Discord transport."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re

from utils.replacement_filters import compact_weight
from utils.town_halls import town_hall_emoji
from utils.war_lineup import chunk, owner_links, safe_text

SORT_LABELS = {'th': 'Town Hall', 'weight': 'Weight', 'role': 'Role'}
_ROLES = {'leader': 0, 'coleader': 1, 'elder': 2, 'member': 3}
_ROLE_LABELS = {'leader': 'Leader', 'coleader': 'Co-leader', 'elder': 'Elder'}
_GROUPS = {'leader': 'Leader', 'coleader': 'Co-leaders', 'elder': 'Elders', 'member': 'Members'}
_LIMIT = 3800


def _units(text):
    return len(text.encode('utf-16-le', errors='surrogatepass')) // 2


def _single_line(value, length):
    return safe_text(' '.join(str(value or '').splitlines()), length)


def _role(value):
    value = getattr(value, 'value', value)
    normalized = str(value or '').replace('-', '').replace('_', '').replace(' ', '').lower()
    if normalized == 'admin':
        return 'elder'
    return normalized if normalized in _ROLES else 'member'


def _hall(player):
    value = player.get('town_hall')
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 100 else 0


def _weight(player):
    value = player.get('weight')
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 500000 else None


def _hall_text(hall):
    return town_hall_emoji(hall) or f'TH{hall}'


def _sort_key(player, sort):
    weight = _weight(player)
    weight_key = (weight is None, -(weight or 0))
    identity = (str(player.get('name') or '').casefold(), str(player.get('tag') or ''))
    hall = -_hall(player)
    if sort == 'weight':
        return (*weight_key, hall if weight is None else 0, *identity)
    if sort == 'role':
        return (_ROLES[_role(player.get('role'))], hall, *weight_key, *identity)
    return (hall, *weight_key, *identity)


def _profiles(player, owners, names):
    """Use the lineup profile renderer, with a mention-free unresolved label."""
    tag = player.get('tag')
    ids = sorted({str(uid) for uid in owners.get(tag, ())
                  if str(uid).isascii() and str(uid).isdigit() and 0 < len(str(uid)) <= 20})
    if not ids:
        return ['Not linked']
    normalized_names = {str(uid): name for uid, name in names.items()}
    links = []
    for uid in ids:
        name = normalized_names.get(uid)
        # Some stale caches contain a mention or an unresolved ID as part of a
        # larger label. Keep human text while ensuring those fallbacks never leak.
        name = re.sub(r'<@!?\d+>|@unknown-user|\b\d{15,20}\b', '', str(name or ''), flags=re.I)
        name = re.sub(r'(?<!\d)' + re.escape(uid) + r'(?!\d)', '', name)
        name = ' '.join(name.split()) or None
        links.append(owner_links({tag: {uid}}, tag, {uid: name}, missing_name='Discord profile'))
    return links


def _row_lines(player, owners, names, *, include_role=True, limit=_LIMIT):
    fields = [f"{_hall_text(_hall(player))} **{_single_line(player.get('name'), 40)}**"]
    role_label = _ROLE_LABELS.get(_role(player.get('role')))
    if include_role and role_label:
        fields.append(role_label)
    weight = _weight(player)
    fields.append(compact_weight(weight) if weight is not None else 'No weight')
    line = ' · '.join(fields)
    lines = []
    for profile in _profiles(player, owners, names):
        if _units(line) + _units(profile) + 3 > limit:
            lines.append(line)
            line = profile
        else:
            line += ' · ' + profile
    lines.append(line)
    return lines


@dataclass(frozen=True)
class RolePart:
    """One role response part with explicit group boundaries for Discord."""
    header: str
    groups: tuple[str, ...]

    def __str__(self):
        return '\n'.join(piece for piece in (self.header, *self.groups) if piece)


def _role_parts(players, owners, names, header):
    totals = Counter(_role(player.get('role')) for player in players)
    headings = {
        role: f'### {_GROUPS[role]} · {total}'
        for role, total in totals.items()
    }
    longest_heading = max((_units(value + ' (continued)') for value in headings.values()), default=0)
    # Leave enough space for the first message's header and a complete group
    # heading plus row segment, including long rows with many profile links.
    row_limit = _LIMIT - _units(header) - longest_heading - 2
    parts = []
    part_header = header
    sections = []

    def size_with(section):
        return _units('\n'.join(piece for piece in (part_header, *sections, section) if piece))

    def finish():
        nonlocal part_header, sections
        parts.append(RolePart(part_header, tuple(sections)))
        part_header, sections = '', []

    for role in _ROLES:
        group = [player for player in players if _role(player.get('role')) == role]
        if not group:
            continue
        rows = [
            line
            for player in group
            for line in _row_lines(player, owners, names, include_role=False, limit=row_limit)
        ]
        heading = headings[role]
        section = heading + '\n' + rows[0]
        if size_with(section) > _LIMIT:
            finish()
        for line in rows[1:]:
            candidate = section + '\n' + line
            if size_with(candidate) > _LIMIT:
                sections.append(section)
                finish()
                section = heading + ' (continued)\n' + line
            else:
                section = candidate
        sections.append(section)
    if part_header or sections:
        finish()
    return parts


def render_parts(clan_name, players, sort, owners, names, *, warnings=()):
    """Render bounded Components V2 text parts without dropping linked profiles."""
    if sort not in SORT_LABELS:
        raise ValueError('Unknown member sort.')
    players = sorted(list(players), key=lambda player: _sort_key(player, sort))
    halls = Counter(_hall(player) for player in players)
    lines = [f'## {_single_line(clan_name, 40)}',
             f'{len(players)} of 50 members · Sorted by {SORT_LABELS[sort]}',
             ' · '.join(f'{_hall_text(hall)} ×{halls[hall]}' for hall in sorted(halls, reverse=True))]
    # Warnings are fixed application text, but cap and neutralize unexpected callers.
    lines.extend(_single_line(warning, 500) for warning in warnings if warning)
    if sort == 'role':
        return _role_parts(players, owners or {}, names or {}, '\n'.join(lines))
    for player in players:
        lines.extend(_row_lines(player, owners or {}, names or {}))
    # Discord budgets UTF-16 units. Pre-pack whole lines using that conservative
    # budget, then reuse the lineup chunker without splitting profile links.
    blocks, current = [], ''
    for line in lines:
        candidate = f'{current}\n{line}' if current else line
        if current and _units(candidate) > _LIMIT:
            blocks.append(current)
            current = line
        else:
            current = candidate
    if current:
        blocks.append(current)
    return [part for block in blocks for part in chunk([block], limit=_LIMIT)]
