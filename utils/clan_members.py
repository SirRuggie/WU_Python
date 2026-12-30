"""Pure presentation of current clan membership; no storage or Discord transport."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re
import unicodedata
from datetime import datetime, timezone

from utils.replacement_filters import compact_weight
from utils.town_halls import town_hall_emoji
from utils.war_lineup import chunk, safe_text
from utils.discord_links import profile_label
from utils.member_timezone_import import nickname_name
from utils.ints import strict_int
from utils.strike_store import stamp

SORT_LABELS = {'th': 'Town Hall', 'weight': 'Weight', 'role': 'Role',
               'last_seen': 'Last seen', 'missed_wars': 'Missed wars'}
ROW_CHARACTERS = 40
MIN_DISCORD_CHARACTERS = 8
_ROLES = {'leader': 0, 'coleader': 1, 'elder': 2, 'member': 3}
_ROLE_LABELS = {'leader': 'Leader', 'coleader': 'Co', 'elder': 'Elder'}
_GROUPS = {'leader': 'Leader', 'coleader': 'Co-leaders', 'elder': 'Elders', 'member': 'Members'}
_LIMIT = 3800


def _units(text):
    return len(text.encode('utf-16-le', errors='surrogatepass')) // 2


def _single_line(value, length):
    text = safe_text(' '.join(str(value or '').splitlines()), length)
    text = text.translate(str.maketrans({'[': '［', ']': '］', '\\': '╲', '~': '～'}))
    return re.sub(r'(?i)\b(https?)://', lambda match: match[1] + '\u200b://', text)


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
    if sort == 'last_seen':
        days = player.get('quiet_days')
        seen = player.get('last_seen_at')
        if strict_int(days) and days >= 0 and seen:
            return (0, -days, stamp(seen), *identity)
        return (1, 0, datetime.max.replace(tzinfo=timezone.utc), hall, *identity)
    if sort == 'missed_wars':
        missed = player.get('no_attack_wars')
        if strict_int(missed) and missed >= 0:
            return (0 if missed else 1, -missed, hall, *identity)
        return (2, 0, hall, *identity)
    if sort == 'weight':
        return (*weight_key, hall if weight is None else 0, *identity)
    if sort == 'role':
        return (_ROLES[_role(player.get('role'))], hall, *weight_key, *identity)
    return (hall, *weight_key, *identity)


@dataclass(frozen=True)
class DiscordProfile:
    name: str | None
    in_server: bool = True


def discord_name(value):
    """Strip a recognized final nickname zone before masked-link sanitization."""
    raw = str(value or '').strip()
    if '|' in raw and not raw.rsplit('|', 1)[1].strip():
        raw = raw.rsplit('|', 1)[0].strip()
    else:
        raw = nickname_name(raw)['name']
    return raw


def _clusters(text):
    """Keep marks, surrogate pairs, regional pairs and ZWJ sequences together."""
    clusters = []
    for char in text:
        previous = clusters[-1] if clusters else ''
        regional = '\U0001f1e6' <= char <= '\U0001f1ff'
        previous_regional = len(previous) == 1 and '\U0001f1e6' <= previous <= '\U0001f1ff'
        continuation = (unicodedata.category(char).startswith('M') or char == '\u200d'
                        or previous.endswith('\u200d') or '\U0001f3fb' <= char <= '\U0001f3ff'
                        or '\udc00' <= char <= '\udfff' and previous and '\ud800' <= previous[-1] <= '\udbff'
                        or regional and previous_regional)
        if continuation and clusters:
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


def _short_label(text, budget):
    if len(text) <= budget:
        return text
    # Keep at least eight visible name characters. A very long game name can
    # make the requested overall budget impossible without shortening it.
    wanted = max(MIN_DISCORD_CHARACTERS, budget - 1)
    result = ''
    for cluster in _clusters(text):
        if len(result) + len(cluster) > wanted:
            if len(result) < MIN_DISCORD_CHARACTERS:
                result += cluster
            break
        result += cluster
    return result + '…'


def _profile_rows(player, owners, names):
    ids = sorted({str(uid) for uid in owners.get(player.get('tag'), ())
                  if str(uid).isascii() and str(uid).isdigit() and 0 < len(str(uid)) <= 20})
    normalized = {str(uid): value for uid, value in names.items()}
    profiles = []
    for uid in ids:
        profile = normalized.get(uid)
        if isinstance(profile, DiscordProfile):
            raw = discord_name(profile.name) if profile.in_server else 'Not in server'
        else:
            raw = discord_name(profile)
        raw = re.sub(r'<@!?\d+>|@unknown-user|\b\d{15,20}\b', '', raw, flags=re.I)
        raw = re.sub(r'(?<!\d)' + re.escape(uid) + r'(?!\d)', '', raw)
        label = profile_label(raw, limit=max(len(raw), 64))
        profiles.append((uid, label, bool(raw) and not (isinstance(profile, DiscordProfile) and not profile.in_server), raw))
    return profiles


def _value(player, sort):
    if sort == 'last_seen':
        days = player.get('quiet_days')
        if not strict_int(days) or days < 0:
            return 'No data'
        prefix = '~' if player.get('last_seen_source') in ('clashperk_seed', 'clashking_seed') else ''
        return prefix + ('<1d' if not days else f'{days}d')
    if sort == 'missed_wars':
        missed = player.get('no_attack_wars')
        if not strict_int(missed) or missed < 0:
            return 'No data'
        return f'Missed {missed}' if missed else 'Attacked'
    weight = _weight(player)
    return compact_weight(weight) if weight is not None else 'No weight'


def _same_name(one, two):
    def normalized(value):
        return ' '.join(unicodedata.normalize('NFKC', value).split()).casefold()
    return normalized(one) == normalized(two)


def _row_lines(player, owners, names, *, include_role=True, limit=_LIMIT, sort='th'):
    game_name = _single_line(player.get('name'), 40)
    role_label = _ROLE_LABELS.get(_role(player.get('role'))) if include_role else None
    value = _value(player, sort)
    profiles = _profile_rows(player, owners, names)
    name_field = f'**{game_name}**'
    same = len(profiles) == 1 and _same_name(str(player.get('name') or ''), profiles[0][3])
    if same:
        label = profile_label(game_name, limit=max(len(game_name), 40))
        name_field = f'**[{label}](https://discord.com/users/{profiles[0][0]})**'
    fields = [f'{_hall_text(_hall(player))} {name_field}']
    if role_label:
        fields.append(role_label)
    fields.append(value)
    line = ' · '.join(fields)
    if same:
        return [line]
    labels = profiles or [(None, 'Not linked', False, '')]
    used = len(game_name) + len(value) + (len(role_label) if role_label else 0) + 3 * (2 + bool(role_label))
    lines = []
    for uid, label, compactable, _raw in labels:
        if uid and len(profiles) == 1 and compactable:
            label = _short_label(label, ROW_CHARACTERS - used)
        profile = f'[{label}](https://discord.com/users/{uid})' if uid else label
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
             f'{len(players)} of 50 members',
             ' '.join(f'{_hall_text(hall)}×{halls[hall]}' for hall in sorted(halls, reverse=True))]
    # Warnings are fixed application text, but cap and neutralize unexpected callers.
    lines.extend(_single_line(warning, 500) for warning in warnings if warning)
    if sort == 'role':
        return _role_parts(players, owners or {}, names or {}, '\n'.join(lines))
    for player in players:
        lines.extend(_row_lines(player, owners or {}, names or {}, sort=sort))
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
