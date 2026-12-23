"""Read-only last-war lineups in map order from stored official war snapshots."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

LOOKBACK_DAYS = 45
# CWL rounds of one season end within about 8 days of each other.
SEASON_SPAN = timedelta(days=12)
PROJECTION = {'clan_tag': 1, 'end_time': 1, 'war.type': 1, 'war.clan_name': 1,
              'war.opponent_name': 1, 'war.state': 1, 'war.members.tag': 1, 'war.members.name': 1,
              'war.members.town_hall': 1, 'war.members.map_position': 1}


def _utc(value):
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _position(member):
    value = member.get('map_position')
    return value if isinstance(value, int) and not isinstance(value, bool) else 10_000


STATES = {'preparation': 'Preparation', 'inWar': 'In war', 'warEnded': 'Ended'}
KINDS = {'cwl': 'CWL', 'regular': 'Regular war'}


async def load_lineups(collection, guild_id: int, kind: str, *, now=None, clan_tag=None, index=0):
    """Return one lineup per clan, in map order.

    ``index`` 0 is the current (latest) war of the clan, 1 the previous war,
    2 the war before that. ``kind`` is 'cwl', 'regular' or 'any'. For a CWL
    war, accounts that played an earlier round of the same season but not
    the selected round are listed in ``bench``.
    """
    now = _utc(now or datetime.now(timezone.utc))
    types = ['cwl', 'regular'] if kind == 'any' else [kind]
    query = {'guild_id': int(guild_id), 'war.type': {'$in': types},
             'end_time': {'$gte': now - timedelta(days=LOOKBACK_DAYS)}}
    if clan_tag:
        query['clan_tag'] = clan_tag
    rows = await collection.find(query, PROJECTION).to_list(length=None)
    by_clan = {}
    for row in rows:
        if row.get('war', {}).get('members'):
            by_clan.setdefault(row['clan_tag'], []).append(row)
    lineups = []
    for tag, wars in by_clan.items():
        wars.sort(key=lambda row: _utc(row['end_time']), reverse=True)
        if index >= len(wars):
            continue
        picked = wars[index]
        war_type = picked['war'].get('type')
        members = sorted(picked['war']['members'], key=_position)
        bench = {}
        if war_type == 'cwl':
            seen = {member['tag'] for member in members}
            cutoff = _utc(picked['end_time']) - SEASON_SPAN
            for row in wars[index + 1:]:
                if _utc(row['end_time']) < cutoff:
                    break
                if row['war'].get('type') != 'cwl':
                    continue
                for member in row['war']['members']:
                    if member['tag'] not in seen:
                        bench.setdefault(member['tag'], member)
        lineups.append({'clan_tag': tag,
                        'clan_name': picked['war'].get('clan_name') or tag,
                        'opponent_name': picked['war'].get('opponent_name'),
                        'type': war_type, 'state': picked['war'].get('state'),
                        'index': index, 'available': len(wars),
                        'end_time': _utc(picked['end_time']),
                        'members': members,
                        'bench': sorted(bench.values(), key=lambda m: str(m.get('name') or '').lower())})
    lineups.sort(key=lambda item: str(item['clan_name']).lower())
    return lineups


def player_tags(lineups):
    return sorted({member['tag'] for lineup in lineups
                   for member in lineup['members'] + lineup['bench']})


async def owners_for(tags, *, lookup=None, fallback=None):
    """Return (tag -> set of Discord IDs, complete). Never raises on link outages."""
    from utils.account_links import LinksUnavailable, lookup_links
    from utils.clash_links import resolve_discord_ids
    owners = {}
    try:
        for tag, uid, _ in await (lookup or lookup_links)(player_tags=tags):
            owners.setdefault(tag, set()).add(uid)
        return owners, True
    except LinksUnavailable:
        pass
    found = await (fallback or resolve_discord_ids)(tags)
    for tag, uid in (found or {}).items():
        owners.setdefault(tag, set()).add(uid)
    return owners, False


def safe_text(value, length):
    return (str(value or '').replace('@', '＠').replace('<', '‹').replace('>', '›')
            .replace('`', 'ˋ').replace('*', '∗').replace('_', '＿')[:length])


_safe = safe_text


def owner_links(owners, player_tag, names, *, missing_name=None):
    ids = owners.get(player_tag) or ()
    if not ids:
        return 'Not linked'
    # A masked profile link reads the same for every viewer and opens the profile
    # (same as the join/leave log); a bare mention shows @unknown-user to many.
    return ' · '.join(profile_link(uid, names.get(uid), missing_name=missing_name)
                      for uid in sorted(ids))


def profile_link(uid, name, *, missing_name=None):
    from utils.discord_links import profile_label
    label = profile_label(name, 40, fallback='') if name else ''
    if not label and missing_name is not None:
        label = profile_label(missing_name, 40, fallback='')
    return f'[{label}](https://discord.com/users/{uid})' if label else f'<@{uid}>'


_owners = owner_links
_profile = profile_link


def _row(prefix, member, owners, names):
    hall = member.get('town_hall')
    hall_text = f' · TH{hall}' if isinstance(hall, int) else ''
    return (f"{prefix} **{_safe(member.get('name') or member['tag'], 20)}**{hall_text} · "
            f"{_owners(owners, member['tag'], names)}")


def discord_ids(owners):
    return sorted({uid for ids in owners.values() for uid in ids})


def lineup_blocks(lineups, owners, names=None, *, now=None):
    """Render one text block per clan.

    owners maps tag -> set of Discord IDs; names maps Discord ID -> name text.
    """
    names = names or {}
    now = _utc(now or datetime.now(timezone.utc))
    blocks = []
    for lineup in lineups:
        ended = int(lineup['end_time'].timestamp())
        which = ('Current war', 'Previous war', 'Two wars ago')[min(lineup['index'], 2)]
        state = ('Ended' if lineup['end_time'] <= now
                 else STATES.get(lineup.get('state'), 'Ended'))
        heading = (f"## {_safe(lineup['clan_name'], 40)}\n"
                   f"{which} · {KINDS.get(lineup.get('type'), 'War')} · {state} · "
                   f"{'ended' if state == 'Ended' else 'ends'} <t:{ended}:D>")
        if lineup.get('opponent_name'):
            heading += f" · vs {_safe(lineup['opponent_name'], 30)}"
        lines = [heading]
        for member in lineup['members']:
            position = member.get('map_position')
            label = f'`#{position:>2}`' if isinstance(position, int) else '`# ?`'
            lines.append(_row(label, member, owners, names))
        if lineup['bench']:
            lines.append('**Earlier CWL rounds only**')
            lines.extend(_row('•', member, owners, names) for member in lineup['bench'])
        blocks.append('\n'.join(lines))
    return blocks


def chunk(blocks, limit=3800):
    """Pack blocks into messages under the Components V2 text limit."""
    messages, current = [], ''
    for block in blocks:
        parts = [block]
        if len(block) > limit:
            parts, piece = [], ''
            for line in block.split('\n'):
                if piece and len(piece) + len(line) + 1 > limit:
                    parts.append(piece)
                    piece = ''
                piece = f'{piece}\n{line}' if piece else line
            parts.append(piece)
        for part in parts:
            if current and len(current) + len(part) + 2 > limit:
                messages.append(current)
                current = ''
            current = f'{current}\n\n{part}' if current else part
    if current:
        messages.append(current)
    return messages
