"""Read the last regular-war misses and the bound current-war base positions."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
import re
import time
from types import SimpleNamespace
import weakref

from utils.fwa_war_plan_auto import war_token
from utils.fwa_war_plan_store import capture_binding, instant
from utils.strike_store import StrikeService, tag
from utils.strike_tracking import StrikeTracking

UNAVAILABLE = 'Last war data not available.'
EMPTY = 'Everyone attacked last war.'
IMPORTED_EMPTY = 'No missed attacks in the imported records.'
IMPORTED_MEMBERS_EMPTY = 'No missed attacks for current clan members in the imported records.'
IMPORTED_NOTE = '-# From imported records.'
CACHE_SECONDS = 30
_current_wars = OrderedDict()
_locks = weakref.WeakValueDictionary()


def _lock(key):
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


async def _current(coc, guild, clan, expected_token):
    key = (id(coc), int(guild), clan, expected_token)
    # Locks belong to their running loop. Cache entries retain client identity
    # until eviction so recycled object IDs cannot reuse another client's data.
    async with _lock((id(asyncio.get_running_loop()), *key)):
        previous = _current_wars.get(key)
        if (previous and previous['client'] is coc
                and previous['expires'] > time.monotonic()
                and instant(previous['binding']['war_end']) > datetime.now(timezone.utc)):
            return previous['binding'], previous['positions'], previous['members']
        war = await coc.get_clan_war(clan)

        async def observed_war(_clan):
            return war

        binding = await capture_binding(SimpleNamespace(get_clan_war=observed_war),
                                        clan, war.opponent.name)
        if not binding.get('bound') or war_token(binding) != expected_token:
            raise ValueError('Current war changed')
        if instant(binding['war_end']) <= datetime.now(timezone.utc):
            raise ValueError('Current war ended')
        size = getattr(war, 'team_size', None)
        members = getattr(war.clan, 'members', None)
        if (type(size) is not int or not 1 <= size <= 50
                or not isinstance(members, (list, tuple)) or len(members) != size):
            raise ValueError('Current war roster unavailable')
        positions = {}
        for member in members:
            member_tag = tag(member.tag)
            position = getattr(member, 'map_position', None)
            if (member_tag in positions or type(position) is not int
                    or not 1 <= position <= size or position in positions.values()):
                raise ValueError('Current war position unavailable')
            positions[member_tag] = position
        roster = await coc.get_clan(clan)
        roster_size = getattr(roster, 'member_count', None)
        roster_members = getattr(roster, 'members', None)
        if (tag(roster.tag) != clan or type(roster_size) is not int
                or not 1 <= roster_size <= 50
                or not isinstance(roster_members, (list, tuple))
                or len(roster_members) != roster_size):
            raise ValueError('Current clan roster unavailable')
        member_tags = {tag(member.tag) for member in roster_members}
        if len(member_tags) != roster_size:
            raise ValueError('Current clan roster duplicated')
        _current_wars[key] = {'client': coc, 'binding': binding, 'positions': positions,
                              'members': member_tags,
                              'expires': time.monotonic() + CACHE_SECONDS}
        _current_wars.move_to_end(key)
        while len(_current_wars) > 128:
            _current_wars.popitem(last=False)
        return binding, positions, member_tags


def _misses(snapshot, clan):
    if not isinstance(snapshot, dict):
        raise ValueError('Last war missing')
    war = snapshot.get('war')
    if (snapshot.get('status') not in {'observing', 'finalized'}
            or snapshot.get('manual_review_required')
            or not isinstance(war, dict) or war.get('type') != 'regular'
            or war.get('state') != 'warEnded' or war.get('complete') is not True
            or tag(war.get('clan_tag')) != clan
            or not war.get('opponent_tag') or not war.get('preparation_start_time')):
        raise ValueError('Last war incomplete')
    tag(war['opponent_tag'])
    instant(war['preparation_start_time'])
    size, members = war.get('team_size'), war.get('members')
    if (type(size) is not int or not 1 <= size <= 50
            or not isinstance(members, list) or len(members) != size):
        raise ValueError('Last war roster incomplete')
    misses, seen = [], set()
    for member in members:
        member_tag = tag(member['tag'])
        attacks, name = member.get('attacks'), member.get('name')
        if (member_tag in seen or type(attacks) is not int or not 0 <= attacks <= 2
                or not isinstance(name, str) or not name.strip()):
            raise ValueError('Last war member incomplete')
        seen.add(member_tag)
        if attacks == 0:
            misses.append((member_tag, name))
    return misses


def _escaped_name(name):
    name = ''.join(character for character in name if character.isprintable()).strip()
    if not name:
        raise ValueError('Last war name unavailable')
    name = name.replace('@', '@\u200b')
    return re.sub(r'([\\`*_{}\[\]()#+\-.!|<>~])', r'\\\1', name)


async def _saved_misses(mongo, guild, clan, snapshot, before):
    if not isinstance(snapshot, dict) or snapshot.get('status') not in {'incomplete', 'abandoned'}:
        return _misses(snapshot, clan), False
    war = snapshot.get('war')
    if (not isinstance(war, dict)
            or war.get('type') != 'regular'
            or tag(war.get('clan_tag')) != clan
            or not war.get('opponent_tag')
            or instant(war.get('end_time')) > instant(before)):
        raise ValueError('Last war incomplete')
    tag(war['opponent_tag'])
    rows = await StrikeService(mongo).imported_war_records(guild, clan, war)
    if not rows:
        raise ValueError('Last war import missing')
    # The import write path calls validate_war (complete=True) before saving
    # clashking_import rows. One row proves accepted complete source data, not
    # an unexpired preview or an atomic, exhaustive ledger import. Regular win
    # plans save only missed rows; neutral plans can save every member.
    misses = []
    for row in rows:
        attacks = row.get('missed_attacks')
        if not isinstance(attacks, int) or isinstance(attacks, bool) or not 0 <= attacks <= 2:
            raise ValueError('Last war imported attacks unavailable')
        if attacks == 2:
            name = row.get('player_name')
            if not isinstance(name, str) or not name.strip():
                raise ValueError('Last war imported name unavailable')
            misses.append((tag(row.get('player_tag')), name))
    return misses, True


async def missed_last_war(mongo, coc, guild, clan, expected_token) -> str:
    """Return escaped private-reply text using saved history and official CoC.

    Official clan membership and positions share a 30-second cache within the
    button's war binding. A failed refresh never uses stale roster evidence.
    History is read on each press so a newly saved final is immediately visible.
    """
    try:
        clan = tag(clan)
        if not isinstance(expected_token, str) or not re.fullmatch(r'[a-f0-9]{16}', expected_token):
            return UNAVAILABLE
        binding, positions, member_tags = await _current(coc, guild, clan, expected_token)
        snapshot = await StrikeTracking(mongo).latest_ended_regular(
            guild, clan, before=binding['preparation_start'])
        saved_misses, imported = await _saved_misses(
            mongo, guild, clan, snapshot, binding['preparation_start'])
        misses = [(member_tag, name) for member_tag, name in saved_misses
                  if member_tag in member_tags]
        if not misses:
            if imported:
                return IMPORTED_MEMBERS_EMPTY if saved_misses else IMPORTED_EMPTY
            return EMPTY
        result = '\n'.join(
            f"{_escaped_name(name)} — "
            + (f"#{positions[member_tag]}" if member_tag in positions else 'not in this war')
            for member_tag, name in misses)
        return result + '\n' + IMPORTED_NOTE if imported else result
    except Exception:
        return UNAVAILABLE
