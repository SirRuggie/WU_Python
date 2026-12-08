"""Pure official-war snapshots and measured Components V2 war-board rendering."""
from datetime import datetime, timedelta, timezone
import hashlib
import math
import re

from hikari.impl import (
    LinkButtonBuilder as LinkButton,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    MessageActionRowBuilder as ActionRow,
    TextDisplayComponentBuilder as Text,
)

from utils.discord_components import gold_container, payload_budget, safe
from utils.town_halls import town_hall_emoji
from utils.dashboard_urls import WARS_URL
from utils.ints import strict_int
from utils.war_time import utc, war_identity

MAX_ATTACK_LINES = 25
MAX_COMPONENTS = 40
MAX_TEXT_UNITS = 4000
FOOTER = 'assets/Gold_Footer.png'


class MapPositionError(ValueError):
    """A rejected roster position, with player-free diagnostic values."""

    def __init__(self, side, positions):
        super().__init__('War map position is unavailable.')
        self.side = side
        self.positions = tuple(_position_repr(value) for value in sorted(
            positions, key=lambda value: (0, int(value)) if strict_int(value)
            else (1, _position_repr(value))))
        raw_values = sorted((type(value).__name__, repr(value)) for value in positions)
        self.signature = hashlib.sha256(repr(raw_values).encode()).hexdigest()


def _position_repr(value):
    if strict_int(value):
        return repr(int(value))
    if value is None or type(value) is bool:
        return repr(value)
    if type(value) is float:
        return repr(value)
    if type(value) is str and re.fullmatch(r'[+-]?[0-9]{1,32}', value):
        return repr(value)
    # An upstream type error must not put arbitrary external text in a log.
    return '<redacted str>' if isinstance(value, str) else '<unsupported value>'


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'War {label} is unavailable.')
    return value


def _percentage(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('War destruction is unavailable.')
    return float(value)


def _time(value):
    if not isinstance(value, datetime):
        value = getattr(value, 'time', value)
    if not isinstance(value, datetime):
        raise ValueError('War timing is unavailable.')
    return utc(value)


def _tag(value):
    if not isinstance(value, str) or not value.startswith('#') or len(value) > 16:
        raise ValueError('War account identity is unavailable.')
    return value


def _members(side, size, limit, *, side_name='clan'):
    source = getattr(side, 'members', None)
    if not isinstance(source, (list, tuple)) or len(source) != size:
        raise ValueError('War roster is incomplete.')
    positions = [getattr(member, 'map_position', None) for member in source]
    if (any(not strict_int(position) or position < 1 for position in positions)
            or len(set(positions)) != size):
        raise MapPositionError(side_name, positions)
    members = []
    for position, member in enumerate(sorted(source, key=lambda member: member.map_position), 1):
        attacks = getattr(member, 'attacks', None)
        if not isinstance(attacks, (list, tuple)) or len(attacks) > limit:
            raise ValueError('War attack list is incomplete.')
        members.append({
            'tag': _tag(member.tag), 'name': str(member.name),
            'position': position,
            'th': _integer(member.town_hall, 'Town Hall', 1, 99),
            'used': len(attacks),
        })
    if len({member['tag'] for member in members}) != size:
        raise ValueError('War roster contains duplicate members.')
    return members


def _attacks(side, members, opponents, limit):
    own = {member['tag']: member for member in members}
    targets = {member['tag']: member for member in opponents}
    attacks = []
    for member in side.members:
        for attack in member.attacks:
            attacker_tag = _tag(attack.attacker_tag)
            defender_tag = _tag(attack.defender_tag)
            if attacker_tag != member.tag or attacker_tag not in own or defender_tag not in targets:
                raise ValueError('War attack ownership is unavailable.')
            attacker, defender = own[attacker_tag], targets[defender_tag]
            stars = _integer(attack.stars, 'attack stars', 0, 3)
            attacks.append({
                'order': _integer(attack.order, 'attack order', 1, len(members) * limit * 2),
                'attacker_tag': attacker_tag, 'name': attacker['name'],
                'position': attacker['position'], 'th': attacker['th'],
                'defender_tag': defender_tag, 'defender_position': defender['position'],
                'defender_th': defender['th'], 'stars': stars,
                'destruction': _percentage(attack.destruction), 'triple': stars == 3,
            })
    if getattr(side, 'attacks_used', None) != len(attacks):
        raise ValueError('War attack count is incomplete.')
    return sorted(attacks, key=lambda attack: attack['order'])


def snapshot(war, clan_tag, *, round_number=None):
    """Capture one complete official response from the selected clan's side."""
    if war is None:
        return None
    state = getattr(war.state, 'value', war.state)
    if state == 'notInWar':
        return None
    if type(state) is not str or state not in ('preparation', 'inWar', 'warEnded'):
        raise ValueError('War state is unavailable.')
    side = war.clan if war.clan.tag == clan_tag else war.opponent
    opponent = war.opponent if side is war.clan else war.clan
    if side.tag != clan_tag or opponent.tag == clan_tag:
        raise ValueError('War does not contain the selected clan.')
    size = _integer(war.team_size, 'size', 1, 50)
    limit = _integer(war.attacks_per_member, 'attack allowance', 1, 2)
    start, end = _time(war.start_time), _time(war.end_time)
    if end <= start:
        raise ValueError('War timing is unavailable.')
    members = _members(side, size, limit)
    opponent_members = _members(opponent, size, limit, side_name='opponent')
    if {member['tag'] for member in members} & {member['tag'] for member in opponent_members}:
        raise ValueError('War rosters overlap.')
    attacks = _attacks(side, members, opponent_members, limit)
    defenses = _attacks(opponent, opponent_members, members, limit)
    if len({attack['order'] for attack in attacks + defenses}) != len(attacks) + len(defenses):
        raise ValueError('War attack order is duplicated.')
    best = {}
    for attack in attacks:
        previous = best.get(attack['defender_tag'], 0)
        attack['new_stars'] = max(0, attack['stars'] - previous)
        attack['earned_stars'] = min(previous, attack['stars'])
        best[attack['defender_tag']] = max(previous, attack['stars'])
    is_cwl = bool(getattr(war, 'is_cwl', False))
    war_type = getattr(war, 'type', 'cwl' if is_cwl else 'random')
    if war_type not in (None, 'friendly', 'random', 'cwl'):
        raise ValueError('War type is unavailable.')
    if is_cwl and limit != 1:
        raise ValueError('CWL attack allowance is unavailable.')
    if round_number is not None:
        _integer(round_number, 'CWL round', 1, 7)
    war_tag = getattr(war, 'war_tag', None) or ''
    if war_tag:
        _tag(war_tag)
    if is_cwl and not war_tag:
        raise ValueError('CWL war identity is unavailable.')
    return {
        'state': state, 'type': war_type, 'start': war_identity(start), 'end': end,
        'tag': _tag(side.tag), 'name': str(side.name),
        'opponent_tag': _tag(opponent.tag), 'opponent': str(opponent.name),
        'war_tag': war_tag, 'is_cwl': is_cwl, 'round_number': round_number,
        'team_size': size, 'limit': limit, 'members': members,
        'opponent_members': opponent_members, 'attacks': attacks,
        'stars': _integer(side.stars, 'stars', 0, size * 3),
        'destruction': _percentage(side.destruction),
        'opponent_stars': _integer(opponent.stars, 'stars', 0, size * 3),
        'opponent_destruction': _percentage(opponent.destruction),
        'attacks_used': len(attacks), 'opponent_attacks_used': len(defenses),
    }


def opponent_card(clan):
    """Snapshot optional opponent-clan facts without provider requests."""
    if clan is None:
        return None
    return {
        'level': getattr(clan, 'level', None), 'war_wins': getattr(clan, 'war_wins', None),
        'war_win_streak': getattr(clan, 'war_win_streak', None),
        'location': getattr(getattr(clan, 'location', None), 'name', None),
        'war_league': getattr(getattr(clan, 'war_league', None), 'name', None),
        'public_war_log': getattr(clan, 'public_war_log', None),
    }


def _kind(war):
    if war['is_cwl']:
        number = war.get('round_number')
        return f'CWL · Round {number} of 7' if number else 'CWL · Round unavailable'
    if war.get('type') == 'friendly':
        return 'Friendly war'
    return 'Regular war' if war.get('type', 'random') == 'random' else 'War'


def _header(war, opponent):
    heading = f"## {safe(war['name'])} vs {safe(war['opponent'])}"
    if war['state'] == 'preparation':
        lines = [heading, f"**War declared · {_kind(war)} · {war['team_size']} vs {war['team_size']}**",
                 f"Battle day <t:{int(war['start'].timestamp())}:F>"]
        if opponent:
            labels = (('level', 'Clan level'), ('war_wins', 'War wins'),
                      ('war_win_streak', 'Win streak'), ('location', 'Location'),
                      ('war_league', 'War league'))
            lines.extend(f'{label}: {safe(str(opponent[key]))}' for key, label in labels if opponent.get(key) is not None)
            public = opponent.get('public_war_log')
            lines.append('War log: ' + ('Public' if public is True else 'Private' if public is False else 'Not available'))
        else:
            lines.append('Opponent details not available.')
        return '\n'.join(lines)
    final = war['state'] in ('warEnded', 'ended', 'final')
    if final:
        ours = (war['stars'], war['destruction'])
        theirs = (war['opponent_stars'], war['opponent_destruction'])
        result = 'Win' if ours > theirs else 'Loss' if ours < theirs else 'Tie'
        status = f'**{result} · {_kind(war)} · Final result**'
    else:
        status = f"**{_kind(war)} · Ends <t:{int(war['end'].timestamp())}:R>**"
    available = war['team_size'] * war['limit']
    lines = [heading, status,
             f"★ {war['stars']} — {war['opponent_stars']} · {war['destruction']:.2f}% — {war['opponent_destruction']:.2f}%",
             f"Attacks used / available: {war['attacks_used']}/{available} — {war['opponent_attacks_used']}/{available}"]
    if final:
        missed = [f"{safe(member['name'], 40)} ({war['limit'] - member['used']} unused)"
                  for member in war['members'] if member['used'] < war['limit']]
        lines.append('**Missed attacks**\n' + (' · '.join(missed) if missed else 'All attacks used.'))
    else:
        lines.append('-# Stars: ★ new · ◈ already earned · ☆ not earned')
    return '\n'.join(lines)


def _attack_line(attack):
    own_th = town_hall_emoji(attack['th']) or f"TH{attack['th']}"
    target_th = town_hall_emoji(attack['defender_th']) or f"TH{attack['defender_th']}"
    stars = '◈' * attack['earned_stars'] + '★' * attack['new_stars'] + '☆' * (3 - attack['stars'])
    triple = ' 💥' if attack['triple'] else ''
    return (f"#{attack['position']} {own_th} {safe(attack['name'], 40)} → "
            f"#{attack['defender_position']} {target_th} {stars} · {attack['destruction']:g}%{triple}")


def _part(war, opponent, lines, index, *, footer):
    children = []
    if index == 0:
        children.append(Text(content=_header(war, opponent)))
        children.append(ActionRow(components=[LinkButton(url=WARS_URL, label='Wars')]))
    else:
        children.append(Text(content=f"### {safe(war['name'])} · Attacks continued"))
    if lines:
        children.append(Text(content='\n'.join(lines)))
    elif war['state'] != 'preparation':
        children.append(Text(content='No attacks yet.'))
    if footer:
        children.append(Media(items=[MediaItem(media=FOOTER)]))
    return [gold_container(children)]


def serialize_board(parts):
    return [[component.build()[0] for component in part] for part in parts]


def _fits(part):
    count, text = payload_budget(serialize_board([part])[0])
    return count <= MAX_COMPONENTS and text <= MAX_TEXT_UNITS


def render_board(war, opponent=None):
    """Pack whole attack lines, measuring the final nested Discord payload.

    A page holds at most 25 attacks. Reserve the footer on each measured candidate
    so the final page never overflows when the attack count changes. The worker
    fingerprints each resulting part and sends only changed payloads.
    """
    if war is None:
        return []
    rows = [] if war['state'] == 'preparation' else [_attack_line(attack) for attack in war['attacks']]
    pages = [[]]
    if not _fits(_part(war, opponent, [], 0, footer=True)):
        raise ValueError('War header exceeds the Discord message budget.')
    for line in rows:
        index = len(pages) - 1
        candidate = pages[-1] + [line]
        if len(candidate) > MAX_ATTACK_LINES or not _fits(_part(war, opponent, candidate, index, footer=True)):
            pages.append([])
            index += 1
            candidate = [line]
        if not _fits(_part(war, opponent, candidate, index, footer=True)):
            raise ValueError('War attack exceeds the Discord message budget.')
        pages[-1] = candidate
    return [_part(war, opponent, lines, index, footer=index == len(pages) - 1)
            for index, lines in enumerate(pages)]


def sample_snapshot(clan_name='Sample FWA Clan', *, scenario='battle'):
    """Synthetic data shared by preview and explicit test delivery."""
    sizes = {'prep': 0, 'battle': 25, 'part2': 26, 'full': 100, 'cwl': 15, 'end': 25}
    if scenario not in sizes:
        raise ValueError('Select a sample war.')
    count = sizes[scenario]
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    is_cwl = scenario == 'cwl'
    size, limit = (15, 1) if is_cwl else (50, 2)
    opposing_used = 0 if scenario == 'prep' else min(size, 21)
    members = [{'tag': f'#SAMPLE{i:02}', 'name': f'Sample Player {i}', 'position': i,
                'th': 16 + i % 4, 'used': min(limit, max(0, count - (i - 1) * limit))}
               for i in range(1, size + 1)]
    attacks = []
    for index in range(count):
        position = index // limit + 1
        attacks.append({'order': index + 1, 'attacker_tag': members[position - 1]['tag'],
                        'name': members[position - 1]['name'], 'position': position,
                        'th': members[position - 1]['th'], 'defender_tag': f'#TARGET{index % size + 1:02}',
                        'defender_position': index % size + 1, 'defender_th': 17,
                        'stars': 3, 'new_stars': 3 if index < size else 0,
                        'earned_stars': 0 if index < size else 3,
                        'destruction': 100.0, 'triple': True})
    return {'state': 'preparation' if scenario == 'prep' else 'warEnded' if scenario == 'end' else 'inWar',
            'type': 'cwl' if is_cwl else 'random',
            'start': now, 'end': now + timedelta(days=1), 'tag': '#P0Y', 'name': clan_name,
            'opponent_tag': '#Q2L', 'opponent': 'Sample Opponent',
            'war_tag': '#SAMPLEWAR' if is_cwl else '', 'is_cwl': is_cwl,
            'round_number': 3 if is_cwl else None, 'team_size': size, 'limit': limit,
            'members': members,
            'opponent_members': [
                {'tag': f'#TARGET{i:02}', 'name': f'Opponent {i}', 'position': i,
                 'th': 17, 'used': 1 if i <= opposing_used else 0}
                for i in range(1, size + 1)
            ],
            'attacks': attacks,
            'stars': min(size * 3, count * 3), 'destruction': min(100.0, count * 100 / size),
            'opponent_stars': 0 if scenario == 'prep' else 32,
            'opponent_destruction': 0.0 if scenario == 'prep' else 74.5,
            'attacks_used': count, 'opponent_attacks_used': opposing_used}
