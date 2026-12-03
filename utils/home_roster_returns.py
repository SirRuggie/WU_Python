"""Home snapshot integration through the saved return-list storage owner."""
import asyncio
from contextlib import asynccontextmanager


from utils import lazy_cwl_store as lists


async def linked_players(rows, lookup):
    """Omit disputed or unavailable owners while retaining every home player."""
    try:
        linked = await lookup([row['player_tag'] for row in rows]) if rows else []
    except Exception:
        linked = []
    owners = {}
    for player, uid, _ in linked or []:
        if str(uid).isdigit():
            owners.setdefault(player, set()).add(str(uid))
    return [dict(tag=row['player_tag'], name=row['name'], town_hall=row['town_hall'],
                 discord_id=int(next(iter(owners[row['player_tag']]))) if len(owners.get(row['player_tag'], ())) == 1 else None)
            for row in rows]


@asynccontextmanager
async def _no_guard():
    yield


async def _mutate(guard, operation):
    """Drain a started owner command before releasing its season guard."""
    async with guard():
        command = asyncio.create_task(operation())
        try:
            return await asyncio.shield(command)
        except asyncio.CancelledError:
            while not command.done():
                try:
                    await asyncio.shield(command)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not command.cancelled():
                command.exception()
            raise


async def fill_clan(mongo, *, home, name, players, saved_by, cycle, season_id, before_write=None,
                    mutation_guard=None):
    """Resume the pinned list and recover counts from its atomic Mongo receipt."""
    key = str(season_id)
    guard = mutation_guard or _no_guard
    receipt = await lists.home_fill(mongo, home, season_id)
    if receipt is not None:
        result = receipt['home_snapshot_fills'][key]
        if result.get('complete'):
            return {field: result[field] for field in ('created', 'added')}
        active = receipt
        if active.get('status') != 'active':
            raise lists.StaleListError()
    else:
        active = await lists.get_active(mongo, home, section='FWA')
    await lists.require_home_fill_index(mongo)
    if active is None:
        try:
            await _mutate(guard, lambda: lists.save_list(
                mongo, clan_tag=home, clan_name=name, players=players,
                saved_by=saved_by, section='FWA', cwl_season=cycle,
                home_snapshot_id=season_id, before_write=before_write))
            return {'created': 1, 'added': len(players)}
        except lists.AlreadySavedError:
            active = await lists.get_active(mongo, home, section='FWA')
    if active is None:
        raise lists.StaleListError()
    recovered = active.get('home_snapshot_fills', {}).get(key)
    if recovered and recovered.get('complete'):
        return {field: recovered[field] for field in ('created', 'added')}
    if active.get('cwl_season') != cycle:
        raise ValueError('The active return list belongs to a different season')
    await _mutate(guard, lambda: lists.begin_home_fill(
        mongo, home, season_id, active['_id'], before_write=before_write))
    for player in players:
        try:
            await _mutate(guard, lambda: lists.add_player(
                mongo, home, player, added_manually=False,
                expected_list_id=active['_id'], section='FWA',
                home_snapshot_id=season_id, before_write=before_write))
        except lists.PlayerAlreadyListedError:
            pass
    result = await _mutate(guard, lambda: lists.finish_home_fill(
        mongo, home, season_id, active['_id'], before_write=before_write))
    return {field: result[field] for field in ('created', 'added')}
