"""HTTP adapters for permanent declaration records and Lazy return evidence."""
import asyncio
from aiohttp import web
from utils.cwl_declaration_misses import DeclarationConflict, DeclarationMissStore, cycle_value
from utils import lazy_cwl_store
from .providers import tag


async def summaries(request, tags, *, before_cycle=None, history=False):
    def read():
        with request.app['store'].read() as db:
            return DeclarationMissStore(db).summaries(tags, before_cycle=before_cycle, history=history)
    return await asyncio.to_thread(read)


async def roster_summary(request):
    from .app import _require
    _require(request, 'editor')
    try:
        raw = request.query.get('tags', '').split(',')
        if not 1 <= len(raw) <= 500 or not all(raw):
            raise ValueError('Select up to 500 accounts.')
        tags = [tag(value) for value in raw]
        before_cycle = cycle_value(request.query.get('before_cycle'))
        values = await summaries(request, tags, before_cycle=before_cycle)
        # Roster access exposes only the warning count and months.
        return web.json_response({'accounts': [{'tag': key, 'count': value['count'], 'months': value['months']}
                                              for key, value in values.items()]})
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc


async def account_history(request):
    from .server_management import require_manage
    await require_manage(request, 'strikes_read')
    try:
        value = tag(request.match_info['tag'])
        result = await summaries(request, [value], history=True)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response(result[value])


async def remove(request):
    from .app import _json, _session
    from .server_management import require_manage
    await require_manage(request, 'strikes_remove', write=True)
    data = await _json(request)
    if set(data) != {'cycle', 'tag', 'revision', 'reason'}:
        raise web.HTTPBadRequest(text='Refresh this declaration record.')
    try:
        player = tag(data['tag'])
        actor = _session(request)['user_id']
        await request.app['store'].run_tx(lambda db: DeclarationMissStore(db).remove(
            data['cycle'], player, data['revision'], data['reason'], actor))
    except DeclarationConflict as exc:
        raise web.HTTPConflict(text=str(exc)) from exc
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response({'ok': True})


async def fwa_accounts(request, cycle, *, locations=False, player_tags=None):
    """Return membership from the storage owner and current home-clan evidence."""
    from .server_management import mongo
    async with mongo(request) as db:
        async with asyncio.timeout(3):
            documents = await lazy_cwl_store.lists_for_cycle(db, cycle, section='FWA')
    result = {}
    by_home = {}
    for document in documents:
        home = document.get('clan_tag')
        for player in document.get('players') or []:
            value = player.get('tag')
            if value and home and (player_tags is None or value in player_tags):
                by_home.setdefault(home, set()).add(value)
                result[value] = {'state': 'unknown', 'away_days': None}
    if not locations:
        return result
    semaphore = asyncio.Semaphore(6)
    async def home_members(home):
        try:
            async with semaphore:
                roster = await asyncio.wait_for(request.app['providers'].clan_roster(home), timeout=6)
            return home, {row['tag'] for row in roster['members']}
        except Exception:
            return home, None
    homes_for_tag = {}
    for home, values in by_home.items():
        for value in values:
            homes_for_tag.setdefault(value, set()).add(home)
    for home, members in await asyncio.gather(*(home_members(home) for home in by_home)):
        if members is None:
            continue
        for value in by_home[home]:
            if len(homes_for_tag[value]) == 1:
                result[value] = {'state': 'home' if value in members else 'away', 'away_days': None}
    return result


async def return_status(request):
    from .app import _require, _sid
    from .bonus_raffle import (_state, cwl_flag_intents, cwl_cycle_after_activation,
                              cwl_flag_final_round_tags, proven_cwl_flag_intents)
    _require(request, 'editor')
    try:
        player = tag(request.query.get('tag'))
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    sid = _sid(request)
    def read():
        with request.app['store'].read() as db:
            state = _state(db, sid)
            account = next((row for row in state['accounts'] if row['tag'] == player and row['pool'] == 'lazy'), None)
            intents = cwl_flag_intents(db, sid, state['cycle'], account, allow_same_month=True) if account else {}
            final_tags = (cwl_flag_final_round_tags(db, sid, state['cycle'], account['assigned_clan_tag'])
                          if intents and not cwl_cycle_after_activation(state['cycle']) else [])
            return state, account, intents, final_tags
    current, account, intents, final_tags = await asyncio.to_thread(read)
    if account is None:
        raise web.HTTPNotFound(text='Select a Lazy CWL account from this season.')
    unknown = {'state': 'unknown', 'away_days': None}
    membership_known = True
    try:
        values = await fwa_accounts(request, current['cycle'], locations=True, player_tags={player})
    except Exception:
        values = {}
        membership_known = False
    result = {'tag': player, 'revision': current['revision'], 'return_status': values.get(player, unknown)}
    if not membership_known and any(intent['enabled'] for intent in intents.values()):
        result.update(strike_warning='Strike status unavailable', strike_warning_tag=player)
    intents = {flag: intent for flag, intent in intents.items()
               if not intent['enabled'] or player in values}
    if intents and not cwl_cycle_after_activation(current['cycle']) and not final_tags:
        intents = {}
    if intents:
        from .server_management import mongo
        from .strikes import service, GUILD_ID
        try:
            async with asyncio.timeout(5):
                async with mongo(request) as db:
                    ledger = await service(request, db)
                    intents = await proven_cwl_flag_intents(ledger, GUILD_ID, current['cycle'],
                        account['assigned_clan_tag'], final_tags, intents)
                    from datetime import datetime
                    saved = [await ledger.cwl_flag_saved(GUILD_ID, current['cycle'], player, flag, intent['enabled'],
                                                        occurred_at=datetime.fromisoformat(intent['occurred_at']))
                             for flag, intent in intents.items()]
            if not all(saved):
                result.update(strike_warning='Strike not saved', strike_warning_tag=player)
        except Exception:
            result.update(strike_warning='Strike status unavailable', strike_warning_tag=player)
    return web.json_response(result)


routes = [
    web.get('/api/cwl/seasons/{season_id}/bonus-raffle/return-status', return_status),
    web.get('/api/cwl/strikes/declaration-misses', roster_summary),
    web.get('/api/cwl/strikes/accounts/{tag}/declaration-misses', account_history),
    web.post('/api/cwl/strikes/declaration-misses/remove', remove),
]
