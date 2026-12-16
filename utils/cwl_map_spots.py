"""CWL lineup spots derived from each side's raw map positions."""

import re


def cwl_map_spots(members, team_size):
    """Return stable 1-based spots only for a complete, valid CWL lineup.

    Raw Clash positions may have gaps or ties. A legacy saved lineup contains
    only map_position, which is already a spot and retains the same ordering.
    An explicit raw field takes precedence even when its value is unknown.
    """
    if (type(team_size) is not int or team_size not in (15, 30)
            or not isinstance(members, list) or len(members) != team_size):
        return {}
    ordered = []
    for member in members:
        if not isinstance(member, dict):
            return {}
        tag = member.get('tag')
        raw = (member.get('map_position_raw') if 'map_position_raw' in member
               else member.get('map_position'))
        if (not isinstance(tag, str) or re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', tag) is None
                or type(raw) is not int or raw < 1):
            return {}
        ordered.append((raw, tag))
    if len({tag for _, tag in ordered}) != team_size:
        return {}
    return {tag: spot for spot, (_, tag) in enumerate(sorted(ordered), 1)}
