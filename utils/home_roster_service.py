"""Read-only upstream assembly for immutable home snapshots and staff views."""
import asyncio
from datetime import datetime, timezone

from utils import home_roster_snapshots as storage

MAX_CLANS = 200


async def family_rosters(providers, *, hosting_clans=()):
    directory = await providers.home_roster_directory()
    clans = directory.get('clans')
    if directory.get('status') != 'ok' or not isinstance(clans, list) or not clans or len(clans) > MAX_CLANS:
        raise ValueError('Family clan directory unavailable')
    names, fwa, cwl = {}, set(), set()
    for row in clans:
        value = storage.clan_tag(row['tag'])
        if value in names or not isinstance(row.get('name'), str):
            raise ValueError('Invalid family clan directory')
        names[value] = row['name']
        kind = str(row.get('type', '')).upper()
        if kind == 'FWA':
            fwa.add(value)
        elif kind == 'CWL':
            cwl.add(value)
    directory_tags = set(names)
    for row in hosting_clans:
        value = storage.clan_tag(row['tag'])
        name = row.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('Invalid season hosting clan')
        names.setdefault(value, name.strip())
        cwl.add(value)
    if len(names) > MAX_CLANS:
        raise ValueError('Season clan directory exceeds supported size')
    semaphore = asyncio.Semaphore(6)

    async def load(value):
        async with semaphore:
            response = await providers.clan_roster(value)
        if storage.clan_tag(response.get('tag')) != value or not isinstance(response.get('members'), list):
            raise ValueError('Clan roster unavailable')
        if value not in directory_tags:
            official_name = response.get('name')
            if not isinstance(official_name, str) or not official_name.strip():
                raise ValueError('Season hosting clan name unavailable')
            names[value] = official_name.strip()
        rows = storage.validate_players([dict(clan_tag=value, player_tag=m['tag'], name=m['name'],
                                             town_hall=m.get('town_hall'), role=m.get('role'), source='clan')
                                         for m in response['members']])
        if len(rows) > 50:
            raise ValueError('Incomplete clan roster')
        return value, rows

    rosters = dict(await asyncio.gather(*(load(value) for value in sorted(names))))
    # Contradictory simultaneous upstream membership must not become an arbitrary destination.
    membership = {}
    for home, rows in rosters.items():
        for row in rows:
            if row['player_tag'] in membership:
                raise ValueError('Conflicting family clan rosters')
            membership[row['player_tag']] = home
    return names, fwa, cwl, rosters, membership


async def collect(providers, cutoff, *, war_only=False, with_clans=False, all_war_players=False, hosting_clans=()):
    if all_war_players and not war_only:
        raise ValueError('All-war-player collection is limited to the December backfill')
    names, fwa, cwl, rosters, membership = await family_rosters(providers, hosting_clans=hosting_clans)
    if not fwa:
        raise ValueError('No FWA clans available')
    result = []
    for home in sorted(fwa):
        current = {} if war_only else {row['player_tag']: row for row in rosters[home]}
        war = await providers.home_roster_war(home, storage.utc(cutoff))
        if war is not None:
            if (war.get('type') != 'regular' or war.get('complete') is not True
                    or storage.clan_tag(war.get('clan_tag')) != home
                    or storage.utc(war.get('preparation_start_time')) >= storage.utc(cutoff)
                    or not isinstance(war.get('members'), list) or not war['members']
                    or type(war.get('team_size')) is not int or len(war['members']) != war['team_size']):
                raise ValueError('Incomplete last regular war roster')
            rows = storage.validate_players([dict(clan_tag=home, player_tag=row['tag'], name=row['name'],
                                                  town_hall=row.get('town_hall'), role=None, source='war')
                                              for row in war['members']])
            for row in rows:
                if row['player_tag'] not in current and (all_war_players or membership.get(row['player_tag']) in cwl):
                    current[row['player_tag']] = row
        elif war_only:
            raise ValueError('December war roster unavailable')
        result.extend(current.values())
    rows = storage.validate_players(result)
    return (rows, sorted(fwa)) if with_clans else rows


async def view(providers, home, rows, *, hosting_clans=()):
    names, fwa, _, rosters, membership = await family_rosters(providers, hosting_clans=hosting_clans)
    if home not in fwa:
        raise ValueError('Select an FWA clan')
    away = [dict(row) for row in rows if membership.get(row['player_tag']) != home]
    tags = [row['player_tag'] for row in away]
    try:
        linked = await providers.home_roster_links(tags) if tags else []
    except Exception:
        linked = None
    owners = {}
    for player, uid, _ in linked or []:
        if player in tags:
            owners.setdefault(player, set()).add(uid)
    unique_ids = {next(iter(ids)) for ids in owners.values() if len(ids) == 1}
    try:
        identities = await providers.home_roster_member_names(unique_ids) if unique_ids else {}
    except Exception:
        identities = {}
    for row in away:
        current = membership.get(row['player_tag'])
        row.update(current_clan_tag=current, current_clan_name=names.get(current),
                   source_label='In clan at publish' if row['source'] == 'clan' else 'In last war only',
                   discord_name=None, discord_mention=None)
        ids = owners.get(row['player_tag'], set())
        if linked is None:
            row['link_status'] = 'unavailable'
        elif len(ids) > 1:
            row['link_status'] = 'disputed'
        elif ids:
            uid = next(iter(ids))
            row['link_status'] = 'linked'
            row['discord_name'] = identities.get(uid) or 'Linked member'
            row['discord_mention'] = f'<@{uid}>'
        else:
            row['link_status'] = 'unlinked'
    return {'clan_tag': home, 'clan_name': names[home], 'players': away,
            'checked_at': datetime.now(timezone.utc).isoformat()}
