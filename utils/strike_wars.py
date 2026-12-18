"""Read saved ClashPerk wars and accept only complete ended regular-war rosters.

The paginated war endpoint is a best-effort source. Its available depth is
measured for each clan; the importer never claims a full 60 days without rows.
"""
from __future__ import annotations
from utils.clan_directory import active_clan_query

import asyncio
from datetime import datetime, timedelta, timezone

import aiohttp

from utils.strike_store import tag, stamp, validate_war
from utils.strike_war_type import classify_war_type

from utils import clashperk_reads

TIMEOUT = clashperk_reads.TIMEOUT


def _date(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 10**11 else value, timezone.utc)
    if isinstance(value, str) and len(value) == 20 and value[8] == 'T' and value.endswith('Z'):
        return datetime.strptime(value, '%Y%m%dT%H%M%S.000Z').replace(tzinfo=timezone.utc)
    return stamp(value)


def normalize(raw: dict, clan_tag: str, *, now=None) -> dict:
    """Normalize one saved war; reject missing state, roster, or attack limit."""
    wanted = tag(clan_tag)
    sides = [raw.get('clan'), raw.get('opponent')]
    our = next((side for side in sides if isinstance(side, dict) and tag(side.get('tag', '')) == wanted), None)
    other = next((side for side in sides if isinstance(side, dict) and side is not our), None)
    if our is None or other is None:
        raise ValueError('Selected clan is missing from war.')
    state = raw.get('state')
    kind = raw.get('type', raw.get('warType'))
    if kind not in (None, 'regular', 'random'):
        raise ValueError('Not a regular war.')
    preparation = (_date(raw['preparationStartTime'])
                   if raw.get('preparationStartTime') else None)
    war_type = classify_war_type(_date(raw.get('startTime')) if raw.get('startTime') else None,
                                 preparation,
                                 war_tag=raw.get('tag'))
    if war_type != 'regular':
        raise ValueError(f'War preparation timing is {war_type}; not a regular war.')
    if state not in ('warEnded', 'ended'):
        raise ValueError('War is not ended.')
    team_size = raw.get('teamSize')
    roster = our.get('members')
    opposing_roster = other.get('members')
    if (not isinstance(team_size, int) or not isinstance(roster, list)
            or not isinstance(opposing_roster, list) or len(roster) != team_size
            or len(opposing_roster) != team_size):
        raise ValueError('Full war roster is unavailable.')
    members = []
    for member in roster:
        if not isinstance(member, dict) or 'tag' not in member:
            raise ValueError('War member is incomplete.')
        attacks = member.get('attacks', [])
        # CoC omits `attacks` for members with zero hits. A present invalid
        # value is different and cannot be silently counted as zero.
        if not isinstance(attacks, list):
            raise ValueError('War attack list is incomplete.')
        members.append({'tag': tag(member['tag']), 'name': member.get('name'),
                        'attacks': len(attacks)})
    if isinstance(our.get('attacks'), int) and our['attacks'] != sum(row['attacks'] for row in members):
        raise ValueError('War attack totals do not match roster.')
    war = {'clan_tag': wanted, 'clan_name': our.get('name'),
           'opponent_tag': tag(other['tag']), 'opponent_name': other.get('name'),
           'end_time': _date(raw['endTime']), 'preparation_start_time': preparation,
           'type': 'regular',
           'state': 'warEnded', 'attacks_per_member': raw.get('attacksPerMember'),
           'complete': True, 'members': members}
    validate_war(war, now=now)
    return war


def normalize_cwl(raw: dict, clan_tag: str, *, now=None) -> dict:
    """Accept a tagged, complete, ended one-attack league war for history only."""
    wanted = tag(clan_tag)
    war_tag = tag(raw.get('tag'))
    if raw.get('attacksPerMember') not in (None, 1):
        raise ValueError('Tagged war has an incompatible attack limit.')
    kind = raw.get('type', raw.get('warType'))
    if kind not in (None, 'cwl', 'league'):
        raise ValueError('Tagged war is not CWL.')
    if raw.get('state') not in ('warEnded', 'ended'):
        raise ValueError('CWL war is not ended.')
    sides = [raw.get('clan'), raw.get('opponent')]
    our = next((side for side in sides if isinstance(side, dict)
                and tag(side.get('tag', '')) == wanted), None)
    other = next((side for side in sides if isinstance(side, dict) and side is not our), None)
    team_size = raw.get('teamSize')
    if (our is None or other is None or not isinstance(team_size, int)
            or isinstance(team_size, bool) or not 1 <= team_size <= 50
            or not isinstance(our.get('members'), list)
            or not isinstance(other.get('members'), list)
            or len(our['members']) != team_size or len(other['members']) != team_size):
        raise ValueError('Full CWL war roster is unavailable.')
    for side in (our, other):
        total = 0
        seen = set()
        for member in side['members']:
            if not isinstance(member, dict):
                raise ValueError('CWL war member is incomplete.')
            player = tag(member.get('tag'))
            if player in seen:
                raise ValueError('CWL war roster has duplicate accounts.')
            seen.add(player)
            attacks = member.get('attacks', [])
            if not isinstance(attacks, list) or len(attacks) > 1:
                raise ValueError('CWL attack list is incomplete or exceeds one attack.')
            total += len(attacks)
        if isinstance(side.get('attacks'), int) and side['attacks'] != total:
            raise ValueError('CWL attack totals do not match roster.')
    war = {'clan_tag': wanted, 'clan_name': our.get('name'),
           'opponent_tag': tag(other['tag']), 'opponent_name': other.get('name'),
           'war_tag': war_tag, 'end_time': _date(raw['endTime']),
           'type': 'cwl', 'state': 'warEnded', 'attacks_per_member': 1,
           'complete': True,
           'members': [{'tag': tag(member['tag']), 'name': member.get('name'),
                        'attacks': len(member.get('attacks', []))}
                       for member in our['members']]}
    from utils.strike_store import validate_cwl_war
    validate_cwl_war(war, now=now)
    return war


async def fetch_saved_wars(clan_tag: str, *, days=7, session=None) -> dict:
    return await fetch_history_report(clan_tag, days, session=session)


async def fetch_family_wars(mongo, *, days=7, limit=8) -> dict:
    clans = await mongo.clans.find(active_clan_query({'tag': {'$type': 'string'}}), {'tag': 1, 'name': 1}).to_list(length=None)
    semaphore = asyncio.Semaphore(limit)
    async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
        async def one(clan):
            async with semaphore:
                try:
                    return await fetch_saved_wars(clan['tag'], days=days, session=session)
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError):
                    return {'clan_tag': clan.get('tag'), 'wars': [], 'error': 'War history unavailable',
                            'complete_90_days': False}
        coverage = await asyncio.gather(*(one(clan) for clan in clans))
    return {'wars': [war for item in coverage for war in item['wars']], 'coverage': coverage}


async def fetch_history_report(clan_tag: str, days: int = 7, *, session=None) -> dict:
    if session is None:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as owned:
            return await fetch_history_report(clan_tag, days, session=owned)
    """Page summaries and validate complete details within the requested window."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    found, cwl_found, skipped = {}, {}, []
    oldest_raw = None
    source_count = 0
    before = None
    visited = set()
    for _page in range(100):
        payload = await clashperk_reads.war_page(tag(clan_tag), before=before, session=session)
        if payload is None:
            break
        summaries = payload.get('items')
        if not isinstance(summaries, list) or any(not isinstance(row, dict) for row in summaries):
            raise RuntimeError('War history unavailable')
        source_count += len(summaries)
        page_oldest = None
        for summary in summaries:
            try:
                ended = _date(summary['endTime'])
                page_oldest = min(page_oldest, ended) if page_oldest else ended
                oldest_raw = min(oldest_raw, ended) if oldest_raw else ended
                if ended < cutoff or ended > now:
                    continue
                kind = summary.get('warType')
                if kind == 2:
                    skipped.append({'end_time': ended.isoformat(), 'reason': 'Friendly war.', 'ignored': True})
                    continue
                if summary.get('state') not in ('warEnded', 'ended'):
                    continue
                if kind not in (1, 3):
                    raise ValueError('Unknown war type.')
                identifier = summary.get('id')
                if not isinstance(identifier, (str, int)) or isinstance(identifier, bool):
                    raise ValueError('War detail identifier missing.')
                raw = await clashperk_reads.war_detail(tag(clan_tag), identifier, session=session)
                if raw is None:
                    raise ValueError('Full war roster is unavailable.')
                raw = {**raw, 'warType': 'regular' if kind == 1 else 'cwl'}
                raw.pop('type', None)
                if kind == 3:
                    raw['tag'] = summary.get('warTag') or raw.get('warTag') or raw.get('tag')
                    war = normalize_cwl(raw, clan_tag, now=now)
                    key = f"{war['clan_tag']}:{war['war_tag']}:{war['end_time'].isoformat()}"
                    cwl_found[key] = war
                else:
                    war = normalize(raw, clan_tag, now=now)
                    key = f"{war['clan_tag']}:{war['opponent_tag']}:{war['end_time'].isoformat()}"
                    found[key] = war
                if not cutoff <= war['end_time'] <= now:
                    (cwl_found if kind == 3 else found).pop(key)
            except (ValueError, KeyError, TypeError, OverflowError):
                skipped.append({'end_time': str(summary.get('endTime', 'unknown')),
                                'reason': 'War data is incomplete or invalid.', 'ignored': False})
        next_before = payload.get('next')
        if not summaries or page_oldest is not None and page_oldest < cutoff or next_before is None:
            break
        if isinstance(next_before, bool) or not isinstance(next_before, (str, int)) or str(next_before) in visited:
            raise RuntimeError('War history unavailable')
        visited.add(str(next_before))
        before = next_before
    else:
        raise RuntimeError('War history unavailable')
    return {'clan_tag': tag(clan_tag),
            'wars': sorted(found.values(), key=lambda row: row['end_time'], reverse=True),
            'cwl_wars': sorted(cwl_found.values(), key=lambda row: row['end_time'], reverse=True),
            'skipped': skipped, 'oldest_available': oldest_raw, 'requested_since': cutoff,
            'complete_90_days': bool(oldest_raw and oldest_raw <= cutoff),
            'source_count': source_count, 'source': 'clashperk'}


async def fetch_history(clan_tag: str, days: int = 7, *, session=None) -> list[dict]:
    return (await fetch_history_report(clan_tag, days, session=session))['wars']
