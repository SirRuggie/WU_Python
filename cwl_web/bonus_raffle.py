"""Authorized HTTP adapters for staff-reviewed bonus raffles."""

from utils.cwl_roster_sequence import persist_delivery_result
import asyncio
import hashlib
import json
import logging
import re
import sqlite3
from copy import deepcopy
from aiohttp import web
from .participation_display import participation_json_response
from extensions.cwl_discord_transport import AnnouncementRejected, AnnouncementUnavailable, DiscordTransport
from utils.cwl_bonus_raffle_store import LazyPostConflict, CLAN_REP_ROLE_ID, LAZY_SEASON_POOL, REP_NOTE_MAX, SEASON_POOL_JOIN, RaffleConflict, RaffleStore
from utils.cwl_bonus_allowance import AllowanceStore
from utils.cwl_bonus_raffle import eligibility, lazy_eligibility
from utils.cwl_lazy_rule import RULE_SHORT, lazy_qualifies
from utils.cwl_main_bonuses import applies as main_rules_apply
from .bonuses import _view, _require_draft, _bump, _validate_revision, _cas


def _state(db, sid, *, for_preview=False):
    from .app import _fail
    from .participation_sync import settings_view, source_rows
    source_results = source_rows(db, sid, settings_view(db, sid)['cycle'])
    result = _view(db, sid, current_roster=True, source_results=source_results)
    if result is None:
        _fail(404, 'Season not found')
    store = RaffleStore(db, sid)
    # enrich_view sets FWA Rep odds from the saved family-wide account list.
    allowance = AllowanceStore(db, sid, result['cycle'])
    manual_clans = {row['clan_tag'] for row in db.execute(
        'SELECT DISTINCT clan_tag FROM bonus_raffle_manual_candidates WHERE season_id=?', (sid,))}
    groups = allowance.saved_groups(
        {c['tag'] for c in result['clans']} | allowance.main_host_tags() | manual_clans)
    rounds = {tag: len(json.loads(group['war_tags_json'])) for tag, group in groups.items()}
    for account in result['accounts']:
        account['season_rounds'] = rounds.get(account['assigned_clan_tag'])
    score_wars = allowance.saved_score_wars(
        tag for group in groups.values() for tags in json.loads(group['war_tags_json'])
        for tag in tags)
    allowances = {c['tag']: allowance.view(c['tag'], groups=groups, evidence=score_wars)
                  for c in result['clans']}
    if for_preview:
        result['allowances'] = allowances
    result = store.enrich_view(result, allowance=allowance, groups=groups,
                               score_wars=score_wars, source_results=source_results)
    for account in result['accounts']:
        if account['pool'] == 'lazy':
            account['exclusion'] = lazy_eligibility(account)
        elif result.get('main_rules_version') in (2, 5):
            evidence = account.get('main_rules') or {}
            lines = evidence.get('failures', []) + evidence.get('reasons', [])
            account['exclusion'] = '; '.join(row['message'] for row in lines) or None
    return {**result, 'policies': store.policies(), 'policy_sources': store.policy_sources(), 'draws': store.draws(),
            'allowances': {c['tag']: allowances[c['tag']] if c['tag'] in allowances else
                           allowance.view(c['tag'], groups=groups, evidence=score_wars)
                           for c in result['clans']}}


async def _account_response(request, result):
    """Decorate outgoing copies after policy and fingerprint calculations."""
    from .cwl_strike_records import fwa_accounts

    # Clan schedule metadata is consumed by the status adapter only.
    result = {key: value for key, value in result.items() if key != 'main_progress'}
    cycle = result.get('cycle')
    try:
        fwa = await fwa_accounts(request, cycle, locations=False) if cycle else {}
        fwa_known = True
    except Exception:
        fwa, fwa_known = {}, False

    def decorate(value, inherited_cycle):
        if isinstance(value, dict):
            own_cycle = value.get('cycle') or inherited_cycle
            copy = {key: decorate(child, own_cycle) for key, child in value.items()}
            if own_cycle == cycle and isinstance(value.get('tag'), str) and 'player_name' in value:
                copy['fwa_member'] = value['tag'] in fwa
                copy['fwa_membership_known'] = fwa_known
                copy['return_status'] = fwa.get(value['tag'], {'state': 'unknown', 'away_days': None})
            return copy
        if isinstance(value, list):
            return [decorate(child, inherited_cycle) for child in value]
        return deepcopy(value)

    return await participation_json_response(request, decorate(result, cycle))



async def _response(request, sid, *, strike_warning=None, strike_warning_tag=None):
    from .app import _store
    result: object
    def __response_transaction_1(db):
        nonlocal result
        result = _state(db, sid)
    await _store(request).run_read(__response_transaction_1)
    if strike_warning:
        result['strike_warning'] = strike_warning
        result['strike_warning_tag'] = strike_warning_tag
    return await _account_response(request, result)


def _selection(body):
    from .app import _fail
    if body.get('pool') not in ('main', 'lazy'):
        _fail(400, "Select Main or Lazy CWL")
    if not isinstance(body.get('clan_tag'), str) or len(body['clan_tag']) > 20:
        _fail(400, "Select a hosting clan")
    if body.get('slots') is not None and (type(body['slots']) is not int or not 1 <= body['slots'] <= 50):
        _fail(400, 'Enter 1–50 available bonuses, as shown in-game')
    return body['pool'], body['clan_tag'], body['slots']


async def state(request):
    from .app import _require, _sid, _store
    _require(request, 'editor')
    return await _response(request, _sid(request))


def _draw_state(draws, cycle, pool, clan_tag):
    # The newest draw per pool and clan wins; a cancelled draw only shows when nothing replaced it.
    matching = [d for d in draws if d['cycle'] == cycle and d['pool'] == pool and d['clan_tag'] == clan_tag]
    live = next((d for d in matching if not d['cancelled_at']), None)
    if live is None:
        return 'cancelled' if matching else 'none'
    if live['delivery'] and live['delivery']['status'] == 'sent':
        return 'sent'
    return 'approved' if live['approved_at'] else 'saved'


def _lazy_state(draws, cycle, clan_tag, announced):
    state = _draw_state(draws, cycle, 'lazy', clan_tag)
    if state != 'approved' or clan_tag not in announced:
        return state
    live = next(d for d in draws if d['cycle'] == cycle and d['pool'] == 'lazy'
                and d['clan_tag'] == clan_tag and not d['cancelled_at'])
    # A draw approved after the last shared post is still waiting for its own post.
    return 'sent' if announced[clan_tag] >= str(live['approved_at']) else state


def _lazy_announced(db, sid, cycle):
    """Clan tag -> latest time a shared Lazy bonus post for this cycle was sent."""
    sent = {}
    for record in RaffleStore(db, sid).lazy_post_records(cycle):
        if record['status'] != 'sent':
            continue
        for tag in record.get('clans') or []:
            sent[tag] = max(sent.get(tag, ''), str(record['at']))
    return sent


def lazy_post_conflict_response(error):
    payload = {'error': str(error), 'previous_posts': error.records}
    if not error.sending:
        payload['code'] = 'already_posted'
    return web.json_response(payload, status=409)


def _bonus_status(db, sid):
    # Read-only summary from stored results; Lazy counts omit FWA Rep weighting.
    view = _state(db, sid)
    # The shared Lazy post writes no per-draw delivery; it still finishes each clan it named.
    announced = (_lazy_announced(db, sid, view['cycle'])
                 if any(d['pool'] == 'lazy' and d.get('approved_at') for d in view['draws']) else {})
    all_announced = {}
    for record in RaffleStore(db, sid).lazy_post_records(view['cycle']):
        if record['status'] == 'sent' and record.get('scope') == 'all':
            for tag in record.get('clans') or []:
                all_announced[tag] = max(all_announced.get(tag, ''), str(record['at']))
    minimum = view['policies']['main']
    split_counts = main_rules_apply(view['cycle'])
    winners = RaffleStore(db, sid).winner_counts(view['cycle']) if split_counts else {}
    pools = {'main': [], 'lazy': []}
    for pool in pools:
        by_clan = {}
        for account in view['accounts']:
            if account['pool'] == pool and account.get('assigned_clan_tag'):
                by_clan.setdefault(account['assigned_clan_tag'], []).append(account)
        names = {c['tag']: c['name'] for c in view['clans']}
        for tag, accounts in by_clan.items():
            if pool == 'lazy':
                meets = (sum(1 for a in accounts if a.get('source_complete') and not a.get('source_no_show')
                             and type(a.get('attacks')) is int and 0 <= a['attacks'] <= 7
                             and type(a.get('stars')) is int and 0 <= a['stars'] <= a['attacks'] * 3
                             and lazy_qualifies(a['attacks'], a['stars'])) if split_counts else
                         sum(1 for a in accounts if lazy_eligibility(a) is None))
            elif view.get('main_rules_version') in (2, 5):
                meets = None if minimum is None else sum(1 for a in accounts if not a.get('source_no_show') and (a.get('main_outcome', {}).get('state') == 'meets_rule' if split_counts else a.get('main_rules', {}).get('eligible')))
            else:
                meets = None if minimum is None else sum(1 for a in accounts if eligibility(a, minimum) is None)
            # Did not join is a final result, so it never leaves results open.
            if pool == 'main' and view.get('main_rules_version') in (2, 5):
                complete = sum(1 for account in accounts if account.get('main_exclusion') or account.get('source_no_show') or
                               (bool(account.get('main_rules')) and not account['main_rules'].get('reasons')))
                active = all(bool(account.get('main_rules')) for account in accounts)
            else:
                complete = sum(1 for account in accounts if account.get('source_complete') or account.get('source_no_show'))
                active = all(account.get('host_valid') for account in accounts) if pool == 'lazy' else True
            pools[pool].append({
                'tag': tag, 'name': names.get(tag) or accounts[0].get('assigned_clan_name') or tag,
                'active': active,
                'candidates': len(accounts), 'meets_rule': meets,
                **({'eligible': (sum(1 for account in accounts if not account.get('source_no_show') and account.get('main_rules', {}).get('eligible'))
                             if pool == 'main' and view.get('main_rules_version') in (2, 5) else
                             sum(1 for account in accounts if lazy_eligibility(account) is None) if pool == 'lazy' else meets),
                'progress': view.get('main_progress', {}).get(tag) if pool == 'main' else None,
                'winners': winners.get((pool, tag), 0)} if split_counts else {}),
                'results_state': 'captured' if complete == len(accounts) else 'partial' if complete else 'not_checked',
                'allowance_ready': view['allowances'].get(tag, {}).get('status') == 'ready',
                'draw_state': _lazy_state(view['draws'], view['cycle'], tag, announced)
                if pool == 'lazy' else _draw_state(view['draws'], view['cycle'], pool, tag),
                'shared_post': next((record for record in RaffleStore(db, sid).lazy_post_coverage(view['cycle'], [tag], draws=view['draws']) if record['status'] in ('sending', 'sent', 'uncertain')), None) if pool == 'lazy' else None,
                'posted_with_all': (pool == 'lazy' and tag in all_announced
                                    and _lazy_state(view['draws'], view['cycle'], tag, all_announced) == 'sent'),
            })
        pools[pool].sort(key=lambda c: (c['name'].lower(), c['tag']))
    return {'season_id': sid, 'cycle': view['cycle'], 'archived': view['season_status'] == 'archived',
            'main_minimum': minimum, 'pools': pools}


async def bonus_status(request):
    from .app import _require, _sid, _store
    _require(request, 'editor')
    sid = _sid(request)
    result: object
    def _bonus_status_transaction_1(db):
        nonlocal result
        result = _bonus_status(db, sid)
    await _store(request).run_read(_bonus_status_transaction_1)
    return web.json_response(result)


async def refresh_results(request):
    from .app import _require, _sid, _store
    from .participation_sync import sync_season
    _require(request, 'editor')
    sid = _sid(request)
    await sync_season(request.app, sid, force=True)
    return await _response(request, sid)


async def main_settings(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    sid = _sid(request)
    body = await _json(request)
    if set(body) not in ({'clan_tag', 'channel_id', 'revision'}, {'clan_tag', 'months', 'channel_id', 'revision'}):
        _fail(400, 'Select a Main clan and clan chat channel')
    if (not isinstance(body['clan_tag'], str) or not isinstance(body['channel_id'], str)
            or (body['channel_id'] and not re.fullmatch(r'[1-9][0-9]{14,21}', body['channel_id']))):
        _fail(400, 'Select a Main clan and a valid channel')
    if body['channel_id']:
        transport = request.app.get('announcement_transport') or DiscordTransport()
        try:
            channel = await transport.get_channel(body['channel_id'])
            if channel.get('id') != body['channel_id']:
                _fail(503, 'Discord channel lookup did not match')
        except (AnnouncementRejected, AnnouncementUnavailable):
            _fail(503, 'Channel unavailable or outside this server')
    try:
        def update(db):
            _require_draft(db, sid, _fail)
            _cas(db, sid, _validate_revision(body, _fail), _fail)
            from utils.cwl_main_bonuses import applies
            if not applies(_state(db, sid)['cycle']):
                _fail(400, 'Main settings apply from January 2027')
            RaffleStore(db, sid).save_main_settings(body['clan_tag'], None, body['channel_id'], actor)
            _bump(db, sid, actor)
            return _state(db, sid)
        result = await _store(request).run_tx(update)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _account_response(request, result)


async def main_exclusion(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    sid = _sid(request)
    body = await _json(request)
    if (set(body) != {'tag', 'reason', 'revision'} or not isinstance(body['tag'], str)
            or not isinstance(body['reason'], str) or len(body['reason'].strip()) > 500):
        _fail(400, 'Select an account and give an exclusion reason of up to 500 characters')
    try:
        def update(db):
            _require_draft(db, sid, _fail)
            _cas(db, sid, _validate_revision(body, _fail), _fail)
            RaffleStore(db, sid).save_main_exclusion(_state(db, sid), body['tag'], body['reason'], actor)
            _bump(db, sid, actor)
            return _state(db, sid)
        result = await _store(request).run_tx(update)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _account_response(request, result)


async def policy(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    if set(body) == {'clan_tag', 'sit_out_months', 'revision'}:
        if not isinstance(body['clan_tag'], str) or type(body['sit_out_months']) is not int or not 0 <= body['sit_out_months'] <= 6:
            _fail(400, 'Select a Lazy clan and a sit-out length of 0–6 months')
        sid = _sid(request)
        try:
            result: object
            def _policy_transaction_2(db):
                nonlocal result
                _require_draft(db, sid, _fail)
                _cas(db, sid, _validate_revision(body, _fail), _fail)
                RaffleStore(db, sid).save_sit_out(body['clan_tag'], body['sit_out_months'], actor)
                _bump(db, sid, actor)
                result = _state(db, sid)
            await _store(request).run_tx(_policy_transaction_2)
        except RaffleConflict as exc:
            _fail(409, str(exc))
        return await _account_response(request, result)
    if set(body) != {'pool', 'minimum', 'revision'} or body['pool'] not in ('main', 'lazy') or type(body['minimum']) is not int or not 0 <= body['minimum'] <= 7:
        _fail(400, "Select a CWL pool and a minimum of 0–7 attacks")
    if body['pool'] == 'lazy':
        _fail(400, f'Lazy CWL uses a fixed rule: {RULE_SHORT}.')
    sid = _sid(request)
    result: object
    def _policy_transaction_1(db):
        nonlocal result
        _require_draft(db, sid, _fail)
        _cas(db, sid, _validate_revision(body, _fail), _fail)
        RaffleStore(db, sid).save_policy(body['pool'], body['minimum'])
        _bump(db, sid, actor)
        result = _state(db, sid)
    await _store(request).run_tx(_policy_transaction_1)
    return await _account_response(request, result)


def _main_rules_context(db, sid, clan_tag):
    from .app import _fail
    view = _state(db, sid)
    if view['cycle'] != '2026-12':
        _fail(400, 'Preview new rules is available for December 2026 Main CWL only')
    accounts = [a for a in view['accounts']
                if a['pool'] == 'main' and a['assigned_clan_tag'] == clan_tag]
    if not accounts:
        _fail(400, 'Select a Main clan from this season')
    # Age-derived display state can replace the saved refresh failure. Keep
    # the persisted failure context scoped to this retrospective read only.
    refresh = db.execute(
        'SELECT status,warning FROM participation_sync_settings WHERE season_id=? AND cycle=?',
        (sid, view['cycle']),
    ).fetchone()
    view['preview_sync_status'] = dict(refresh) if refresh is not None else {}
    group = db.execute(
        'SELECT state,war_tags_json FROM participation_group_observations '
        'WHERE season_id=? AND cycle=? AND clan_tag=?',
        (sid, view['cycle'], clan_tag),
    ).fetchone()
    owner = AllowanceStore(db, sid, view['cycle'])
    try:
        sources = owner.saved_war_sources(clan_tag=clan_tag)
    except ValueError:
        _fail(409, 'Saved war evidence is inconsistent. Review the season results')
    rounds = json.loads(group['war_tags_json']) if group else []
    war_tags = list(sources)
    round_matches = [[tag for tag in row if tag in war_tags] for row in rounds]
    # A final war cannot stand in for two different CWL rounds. Retain the
    # real round numbers as missing evidence when saved group rows repeat it.
    matched_tags = [tag for tags in round_matches for tag in tags]
    repeated_tags = {tag for tag in matched_tags if matched_tags.count(tag) > 1}
    if len(war_tags) > 28:
        _fail(409, 'Saved war evidence is inconsistent. Review the season results')
    observations = {
        row['war_tag']: {'ended': bool(row['ended']), 'members': json.loads(row['attacks_json'])}
        for row in db.execute(
            'SELECT war_tag,ended,attacks_json FROM participation_war_observations '
            'WHERE season_id=? AND cycle=? AND clan_tag=?', (sid, view['cycle'], clan_tag),
        )
    }
    saved = owner.saved_war_details(sources)
    from utils.cwl_participation_status import saved_removed_group_wars
    group_final = bool(group and group['state'] == 'ENDED') or bool(
        saved_removed_group_wars(db, sid, view['cycle'], clan_tag, pool='main'))
    context = {
        'view': view, 'war_tags': war_tags, 'observations': observations,
        'sources': sources,
        'saved': {tag: saved[tag] for tag in war_tags if tag in saved},
        'expected_wars': len(rounds) if group_final else 0,
        'war_numbers': {tag: number for number, tags in enumerate(round_matches, 1)
                        for tag in tags if tag not in repeated_tags},
        'missing_rounds': [number for number, tags in enumerate(round_matches, 1)
                           if len(tags) != 1 or any(tag in repeated_tags for tag in tags)],
    }
    return context


async def main_rules_preview(request):
    """Re-read saved December war tags without changing any durable state."""
    from .app import _require, _owner, _sid, _store, _fail, request_scopes
    from .providers import ProviderUnavailable, tag as normalize_tag
    from utils.cwl_bonus_allowance import final_war_details
    from utils.cwl_main_bonus_preview import preview_main_rules
    actor = _require(request, 'editor')
    if not _owner(actor) and 'cwl_bonuses' not in request_scopes(request, actor['user_id']):
        _fail(403, 'Bonuses access required')
    if (set(request.query) - {'clan_tag', 'minimum'} or 'clan_tag' not in request.query
            or len(request.query.getall('clan_tag')) != 1):
        _fail(400, 'Select a Main clan')
    minimum_override = 'minimum' in request.query
    minimum = None
    if minimum_override:
        values = request.query.getall('minimum')
        if len(values) != 1 or values[0] not in ('', '0', '1', '2', '3', '4', '5', '6', '7'):
            _fail(400, 'Enter a preview minimum of 0–7 attacks')
        minimum = int(values[0]) if values[0] else None
    try:
        clan_tag = normalize_tag(request.query['clan_tag'])
    except (ValueError, TypeError):
        _fail(400, 'Select a valid Main clan')
    sid = _sid(request)
    store = _store(request)
    context = await store.run_read(lambda db: _main_rules_context(db, sid, clan_tag))
    fingerprint = _json_context_hash(context)
    semaphore = asyncio.Semaphore(3)

    async def one(war_tag):
        async with semaphore:
            try:
                war = await asyncio.wait_for(request.app['providers'].league_war(war_tag), timeout=10)
                if not isinstance(war, dict) or war.get('tag') != war_tag:
                    return war_tag, None
                if war.get('season') not in (None, '', '2026-12'):
                    return war_tag, None
                details = final_war_details(war)
                if details is None:
                    return war_tag, None
                source = context['sources'][war_tag]
                if (tuple(sorted(details[key]['tag'] for key in ('clan', 'opponent')))
                        != source['side_tags'] or details['team_size'] != source['team_size']):
                    return war_tag, None
                return war_tag, details
            except (ProviderUnavailable, ValueError, KeyError, TypeError, TimeoutError):
                return war_tag, None

    missing = [tag for tag in context['war_tags'] if tag not in context['saved']]
    tasks = [asyncio.create_task(one(tag)) for tag in missing]
    try:
        if tasks:
            await asyncio.wait(tasks, timeout=45)
        fetched = [(tag, task.result()[1] if task.done() and not task.cancelled() else None)
                   for tag, task in zip(missing, tasks)]
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    wars, unavailable = dict(context['saved']), []
    for war_tag, war in fetched:
        if war is None:
            unavailable.append({'war_tag': war_tag, 'message': 'War data no longer available'})
        if war is not None:
            wars[war_tag] = war
    # Fetching can overlap a roster or result edit. Return a fresh review instead
    # of presenting eligibility against two different staff states.
    current_fingerprint = await store.run_read(
        lambda db: _json_context_hash(_main_rules_context(db, sid, clan_tag)))
    if current_fingerprint != fingerprint:
        _fail(409, 'Results or roster changed while loading. Open the preview again')
    view = context['view']
    if minimum_override:
        view = {**view, 'policies': {**view['policies'], 'main': minimum}}
    result = preview_main_rules(
        season_id=sid, view=view, clan_tag=clan_tag,
        war_tags=context['war_tags'], wars=wars, observations=context['observations'],
        expected_wars=context['expected_wars'], unavailable_wars=unavailable,
        war_numbers=context['war_numbers'], missing_rounds=context['missing_rounds'],
    )
    return await _account_response(request, result)


def _json_context_hash(context):
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()


async def preview(request):
    from .app import _require, _sid, _store, _json, _fail
    _require(request, 'editor')
    body = await _json(request)
    if set(body) != {'pool', 'clan_tag', 'slots'}:
        _fail(400, 'Expected CWL pool, hosting clan and bonus count')
    selection = _selection(body)
    sid = _sid(request)
    result: object
    def _preview_transaction_1(db):
        nonlocal result
        _require_draft(db, sid, _fail)
        result = RaffleStore(db, sid).preview(_state(db, sid, for_preview=True), *selection, enriched=True)
    await _store(request).run_read(_preview_transaction_1)
    return await _account_response(request, result)


async def draw(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    if set(body) != {'pool', 'clan_tag', 'slots', 'fingerprint'} or not isinstance(body.get('fingerprint'), str) or len(body['fingerprint']) != 64:
        _fail(400, 'Review qualifying accounts before drawing')
    selection = _selection(body)
    sid = _sid(request)
    try:
        result: object
        def _draw_transaction_1(db):
            nonlocal result
            _require_draft(db, sid, _fail)
            RaffleStore(db, sid).draw(_state(db, sid), *selection, body['fingerprint'], actor)
            result = _state(db, sid)
        await _store(request).run_tx(_draw_transaction_1)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _account_response(request, result)


def _draw_id(request):
    from .app import _fail
    try:
        return int(request.match_info['draw_id'])
    except ValueError:
        _fail(400, 'Invalid saved draw')


async def approve(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    if await _json(request) != {}:
        _fail(400, 'Unexpected approval fields')
    sid, draw_id = _sid(request), _draw_id(request)
    try:
        prior: object
        result: object
        def _approve_transaction_1(db):
            nonlocal result
            _require_draft(db, sid, _fail)
            prior = RaffleStore(db, sid).get(draw_id)
            RaffleStore(db, sid).approve(draw_id, _state(db, sid), actor)
            if not prior['approved_at']:
                _bump(db, sid, actor)
            result = _state(db, sid)
        await _store(request).run_tx(_approve_transaction_1)
    except (RaffleConflict, sqlite3.IntegrityError) as exc:
        _fail(409, str(exc) if isinstance(exc, RaffleConflict) else 'Bonus selections changed. Refresh and review')
    return await _account_response(request, result)


async def cancel(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    if set(body) != {'reason'} or not isinstance(body['reason'], str) or not 1 <= len(body['reason'].strip()) <= 500:
        _fail(400, 'Explain why this draw needs to be cancelled (up to 500 characters)')
    sid = _sid(request)
    try:
        result: object
        def _cancel_transaction_1(db):
            nonlocal result
            _require_draft(db, sid, _fail)
            RaffleStore(db, sid).cancel(_draw_id(request), actor, body['reason'].strip())
            result = _state(db, sid)
        await _store(request).run_tx(_cancel_transaction_1)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _account_response(request, result)


async def send(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    if set(body) not in ({'channel_id'}, {'channel_id', 'retry'}) or type(body.get('retry', False)) is not bool or not isinstance(body['channel_id'], str) or not body['channel_id'].isdigit() or not 15 <= len(body['channel_id']) <= 22:
        _fail(400, "Select an announcement channel")
    channel_id = body['channel_id']
    sid, draw_id = _sid(request), _draw_id(request)
    transport = request.app.get('announcement_transport') or DiscordTransport()
    claimed_delivery = None
    known_pages = {}
    async def interrupt_claim():
        if claimed_delivery:
            _store(request).bonus_delivery_finished(('main', sid, draw_id, claimed_delivery), page_results=known_pages.items())
            try:
                await persist_delivery_result(_store(request).run_tx(
                    lambda db: RaffleStore(db, sid).interrupt_main_delivery(draw_id, expected_attempt=claimed_delivery)))
            except (Exception, asyncio.CancelledError):
                logging.getLogger(__name__).warning('Main bonus receipt cleanup unavailable')
    try:
        prior: object
        def _send_transaction_2(db):
            _require_draft(db, sid, _fail)
            prior = RaffleStore(db, sid).get(draw_id)
            if prior['pool'] == 'lazy':
                RaffleStore(db, sid).require_lazy_post_available(prior['cycle'], [prior['clan_tag']])
            if prior['delivery'] and not (prior['delivery']['status'] == 'failed' and body.get('retry') is True):
                return _state(db, sid)
        _outcome = await _store(request).run_tx(_send_transaction_2)
        if _outcome is not None:
            return await _account_response(request, _outcome)
        channel = await transport.get_channel(channel_id)
        if channel['id'] != channel_id:
            _fail(503, 'Discord channel lookup did not match')
        messages: object
        def _send_transaction_3(db):
            nonlocal messages, claimed_delivery
            _require_draft(db, sid, _fail)
            messages = RaffleStore(db, sid).reserve_delivery(draw_id, channel_id, actor, retry=body.get('retry', False))
            saved = RaffleStore(db, sid).get(draw_id)['snapshot']
            if saved['pool'] == 'lazy' or (saved['pool'] == 'main' and saved.get('rules_version') in (None, 1, 2, 5)):
                claimed_delivery = RaffleStore(db, sid).main_delivery_attempt(draw_id)
                _store(request).bonus_delivery_started(('main', sid, draw_id, claimed_delivery))
        await _store(request).run_tx(_send_transaction_3)
    except asyncio.CancelledError:
        await interrupt_claim()
        raise
    except LazyPostConflict as exc:
        return lazy_post_conflict_response(exc)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    except (AnnouncementRejected, AnnouncementUnavailable):
        _fail(503, "Channel unavailable or outside this server. Select a usable server channel")
    except Exception:
        await interrupt_claim()
        raise
    try:
        try:
            for index, message in messages:
                nonce = hashlib.blake2s(f'bonus:{sid}:{draw_id}:{index}'.encode(), digest_size=12).hexdigest()
                with _store(request).read() as db:
                    snapshot = RaffleStore(db, sid).get(draw_id)['snapshot']
                if snapshot['pool'] == 'main' and snapshot.get('rules_version') in (2, 5):
                    users = sorted({str(row['user_id']) for row in snapshot['winners']
                                    if re.fullmatch(r'[1-9][0-9]{14,21}', str(row.get('user_id') or '')) and f"<@{row['user_id']}>" in message})
                    payload = {'content': message, 'allowed_mentions': {'parse': [], 'roles': [], 'users': users}, 'tts': False}
                    message_id = await transport.send_components(channel_id, payload, nonce)
                else:
                    message_id = await transport.send(channel_id, message, nonce)
                known_pages[index] = message_id
                def _send_transaction_5(db):
                    RaffleStore(db, sid).page_sent(draw_id, index, message_id)
                await persist_delivery_result(_store(request).run_tx(_send_transaction_5))
        except asyncio.CancelledError:
            await interrupt_claim()
            raise
        except Exception as exc:
            rejected = isinstance(exc, AnnouncementRejected)
            def _send_transaction_6(db):
                RaffleStore(db, sid).finish_delivery(draw_id, 'failed' if rejected else 'uncertain',
                    'Delivery stopped. Check Discord and the receipts below; this announcement will not resend automatically.')
            await persist_delivery_result(_store(request).run_tx(_send_transaction_6))
        else:
            def _send_transaction_4(db):
                RaffleStore(db, sid).finish_delivery(draw_id, 'sent')
            await persist_delivery_result(_store(request).run_tx(_send_transaction_4))
        result: object
        def _send_transaction_1(db):
            nonlocal result
            result = _state(db, sid)
        await _store(request).run_tx(_send_transaction_1)
        return await _account_response(request, result)
    except Exception:
        await interrupt_claim()
        raise
    finally:
        if claimed_delivery:
            _store(request).bonus_delivery_finished(('main', sid, draw_id, claimed_delivery), page_results=known_pages.items())


def _review_body(body, keys):
    from .app import _fail
    from .providers import tag
    if set(body) != keys:
        _fail(400, 'Invalid bonus review fields')
    revision = _validate_revision(body, _fail)
    try:
        value = tag(body['tag'])
    except (ValueError, TypeError):
        _fail(400, 'Enter a valid player tag')
    return value, revision


def cwl_cycle_after_activation(cycle):
    from datetime import datetime, timezone
    from utils.cwl_strike_rollout import cwl_strikes_enabled_for
    try:
        cycle_start = datetime.strptime(cycle, '%Y-%m').replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return False
    return cwl_strikes_enabled_for(cycle_start)


def cwl_flag_final_round_tags(db, sid, cycle, clan):
    row = db.execute('SELECT war_tags_json FROM participation_group_observations '
                     'WHERE season_id=? AND cycle=? AND clan_tag=? AND state=?',
                     (sid, cycle, clan, 'ENDED')).fetchone()
    try:
        rounds = json.loads(row['war_tags_json']) if row else []
        last_round = rounds[-1]
    except (KeyError, IndexError, TypeError, ValueError):
        return []
    if (not isinstance(last_round, list) or not last_round
            or any(not isinstance(tag, str) or not re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', tag) for tag in last_round)):
        return []
    return sorted(set(last_round))


def cwl_flag_intents(db, sid, cycle, account, *, allow_same_month=False):
    """Read ended-group intent; same-month callers must verify final-war time."""
    from utils.cwl_participation_status import ended_group_clans
    eligible = (account['assigned_clan_tag'] in ended_group_clans(db, sid, cycle)
                and (allow_same_month or cwl_cycle_after_activation(cycle)))
    return RaffleStore(db, sid).cwl_flag_intents(account['tag']) if eligible else {}


async def proven_cwl_flag_intents(ledger, guild, cycle, clan, final_tags, intents):
    if cwl_cycle_after_activation(cycle):
        return intents
    if not final_tags:
        return {}
    try:
        async with asyncio.timeout(5):
            proven = await ledger.cwl_final_round_after_activation(guild, cycle, clan, final_tags)
    except Exception:
        return {}
    return intents if proven else {}


async def account_review(request):
    from .app import _require, _sid, _store, _json, _fail
    from .cwl_strike_records import fwa_accounts
    from .strikes import service, GUILD_ID
    from .server_management import mongo
    from datetime import datetime
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    required = {'tag', 'override_reason', 'revision'}
    optional = {'flags', 'clear_flags', 'retry_strike', 'fwa_membership_known'}
    if not required <= set(body) or set(body) - required - optional:
        _fail(400, 'Invalid bonus review fields')
    tag, revision = _review_body(body, set(body))
    requested = body.get('flags')
    clear_flags = body.get('clear_flags', [])
    allowed = {'missed_sync', 'lingering', 'left_family'}
    if (('flags' in body and (not isinstance(requested, list)
                             or any(not isinstance(flag, str) for flag in requested)
                             or len(requested) > 3 or len(set(requested)) != len(requested)
                             or not set(requested) <= allowed))
            or not isinstance(clear_flags, list) or any(not isinstance(flag, str) for flag in clear_flags)
            or len(clear_flags) > 3 or len(set(clear_flags)) != len(clear_flags)
            or not set(clear_flags) <= allowed
            or (clear_flags and (requested is None or set(clear_flags) & set(requested)))
            or ('fwa_membership_known' in body and type(body['fwa_membership_known']) is not bool)
            or ('retry_strike' in body and type(body['retry_strike']) is not bool)
            or not isinstance(body['override_reason'], str) or len(body['override_reason']) > 500):
        _fail(400, "Select valid flags and an override reason of at most 500 characters")
    sid = _sid(request)
    locks = request.app.setdefault('cwl_flag_review_locks', {})
    # The lock spans the durable save and its one reconciliation attempt. The
    # newest save cannot be overtaken by an older set/clear response.
    async with locks.setdefault(tag, asyncio.Lock()):
        cycle = None
        prior_flags = []
        def read(db):
            nonlocal cycle, prior_flags
            current = _state(db, sid)
            cycle = current['cycle']
            prior_flags = RaffleStore(db, sid).account_reviews().get(tag, {}).get('flags', [])
        await _store(request).run_tx(read)
        save_flags = list(prior_flags if requested is None else requested)
        # A list from an older page is not proof that a hidden flag was cleared.
        explicit_clears = set(clear_flags)
        if body.get('fwa_membership_known') is False:
            explicit_clears.clear()
        save_flags = sorted(set(save_flags) | (set(prior_flags) - explicit_clears))
        current_fwa_member = False
        cwl_flags = {'missed_sync', 'lingering'}
        if cwl_flags & (set(save_flags) | set(prior_flags) | explicit_clears):
            try:
                fwa = await fwa_accounts(request, cycle)
            except Exception:
                if cwl_flags & (set(requested or []) | explicit_clears):
                    _fail(503, 'FWA return membership could not be checked. Try again.')
                fwa = {}
            current_fwa_member = tag in fwa
            if not current_fwa_member:
                if cwl_flags & set(requested or []):
                    _fail(400, 'Missed sync and Lingering apply to FWA return-list accounts only')
                # Hidden historical flags remain unchanged on visible-only edits.
                save_flags = sorted(set(save_flags) | (set(prior_flags) & cwl_flags))
        intents = {}
        final_tags = []
        account = None
        try:
            def save(db):
                nonlocal intents, account, final_tags
                _require_draft(db, sid, _fail)
                _cas(db, sid, revision, _fail)
                current = _state(db, sid)
                account = next((a for a in current['accounts'] if a['tag'] == tag), None)
                if not account or account['pool'] != 'lazy':
                    _fail(400, "Select a Lazy CWL account from this season")
                if _draw_state(current['draws'], cycle, 'lazy', account['assigned_clan_tag']) not in ('none', 'cancelled'):
                    _fail(409, 'The clan’s draw is saved. Infractions are read only.')
                owner = RaffleStore(db, sid)
                owner.save_account_review(tag, save_flags, body['override_reason'], actor)
                reviewed_flags = set(requested or []) | explicit_clears
                intents = {flag: intent for flag, intent in cwl_flag_intents(db, sid, cycle, account, allow_same_month=True).items()
                           if (flag in reviewed_flags or (body.get('retry_strike') is True and body.get('fwa_membership_known') is not False))
                           and (not intent['enabled'] or current_fwa_member)}
                if intents and not cwl_cycle_after_activation(cycle):
                    final_tags = cwl_flag_final_round_tags(db, sid, cycle, account['assigned_clan_tag'])
                _bump(db, sid, actor)
            await _store(request).run_tx(save)
        except RaffleConflict as exc:
            _fail(409, str(exc))
        if intents and not cwl_cycle_after_activation(cycle) and not final_tags:
            intents = {}
        warning = None
        try:
            if intents:
                async with mongo(request) as db:
                    ledger = await service(request, db)
                    intents = await proven_cwl_flag_intents(ledger, GUILD_ID, cycle, account['assigned_clan_tag'], final_tags, intents)
                    for flag, intent in intents.items():
                        if not intent['occurred_at']:
                            continue
                        await ledger.set_cwl_flag(GUILD_ID, cycle, tag, flag, intent['enabled'], int(intent['actor_id'] if intent['enabled'] else actor),
                            occurred_at=datetime.fromisoformat(intent['occurred_at']),
                            player_name=account.get('player_name'), clan_tag=account.get('assigned_clan_tag'),
                            **({'known_set_intent': True} if not intent['enabled'] else {}))
        except Exception:
            warning = 'Strike not saved'
        return await _response(request, sid, strike_warning=warning, strike_warning_tag=tag if warning else None)


async def rep_accounts(request):
    """Add (POST), edit the note of (PATCH) or remove (DELETE) one FWA Rep account."""
    from .app import _require, _sid, _store, _json, _fail
    from .providers import ProviderUnavailable
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    keys = {'POST': {'tag', 'note', 'revision'}, 'PATCH': {'tag', 'note', 'rep_revision', 'revision'},
            'DELETE': {'tag', 'rep_revision', 'revision'}}[request.method]
    tag, revision = _review_body(body, keys)
    if 'note' in keys and (not isinstance(body['note'], str) or len(body['note'].strip()) > REP_NOTE_MAX):
        _fail(400, f'Enter a note of up to {REP_NOTE_MAX} characters')
    if 'rep_revision' in keys and (type(body['rep_revision']) is not int or body['rep_revision'] < 1):
        _fail(400, 'Refresh the FWA Rep accounts and try again')
    sid = _sid(request)
    def _rep_accounts_transaction_1(db):
        _require_draft(db, sid, _fail)
        _cas(db, sid, revision, _fail)
    await _store(request).run_tx(_rep_accounts_transaction_1)
    identity = None
    if request.method == 'POST':
        provider = request.app['providers']
        try:
            account, owner = await asyncio.wait_for(asyncio.gather(provider.player(tag), provider.linked_owner(tag)), timeout=20)
        except (ProviderUnavailable, TimeoutError, KeyError):
            _fail(503, 'Could not verify this player. Try again shortly')
        if account.get('tag') != tag:
            _fail(503, 'Player lookup did not match the requested tag')
        identity = {'tag': tag, 'player_name': account.get('name') or tag, 'town_hall': account.get('town_hall'), 'user_id': owner}
    try:
        store: object
        def _rep_accounts_transaction_2(db):
            _require_draft(db, sid, _fail)
            _cas(db, sid, revision, _fail)
            store = RaffleStore(db, sid)
            if request.method == 'POST':
                store.add_rep_account(identity, body['note'], actor)
            elif request.method == 'PATCH':
                store.update_rep_note(tag, body['note'], body['rep_revision'], actor)
            else:
                store.remove_rep_account(tag, body['rep_revision'], actor)
            _bump(db, sid, actor)
        await _store(request).run_tx(_rep_accounts_transaction_2)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _response(request, sid)


async def clan_rep_members(request):
    """Read-only: Discord members with the FWA Clan Rep role, to find rep accounts."""
    from .app import _require, _sid, _store, _fail
    from .manage_roles import searchable_members, member_option
    _require(request, 'editor')
    sid = _sid(request)
    def _clan_rep_members_transaction_1(db):
        if db.execute('SELECT 1 FROM seasons WHERE id=?', (sid,)).fetchone() is None:
            _fail(404, 'Season not found')
    await _store(request).run_tx(_clan_rep_members_transaction_1)
    try:
        rows = await asyncio.wait_for(searchable_members(request), timeout=25)
    except (web.HTTPException, TimeoutError):
        _fail(503, 'Discord members could not be loaded. Try again')
    members = []
    for row in rows:
        if row.get('user', {}).get('bot') or CLAN_REP_ROLE_ID not in {str(role) for role in row.get('roles', [])}:
            continue
        option = member_option(row)
        members.append({key: option.get(key) for key in ('id', 'display_name', 'username', 'avatar_url')})
    members.sort(key=lambda m: (str(m['display_name']).lower(), m['id']))
    return web.json_response({'members': members})


async def manual_candidates(request):
    from .app import _require, _sid, _store, _json, _fail
    from .providers import ProviderUnavailable, tag as normalize_tag
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    removing = request.method == 'DELETE'
    tag, revision = _review_body(body, {'tag', 'revision'} if removing else {'tag', 'clan_tag', 'reason', 'revision'})
    sid = _sid(request)
    def _manual_candidates_transaction_1(db):
        _require_draft(db, sid, _fail)
        _cas(db, sid, revision, _fail)
    await _store(request).run_tx(_manual_candidates_transaction_1)
    identity = None
    if not removing:
        if not isinstance(body['reason'], str) or not 1 <= len(body['reason'].strip()) <= 500:
            _fail(400, 'Explain why this player is being added (up to 500 characters)')
        try:
            clan_tag = normalize_tag(body['clan_tag'])
        except (ValueError, TypeError):
            _fail(400, "Select an active Lazy hosting clan")
        host: object
        def _manual_candidates_transaction_2(db):
            host = db.execute(f"SELECT c.tag FROM clans c JOIN lineup l ON c.tag=l.tag {SEASON_POOL_JOIN} WHERE l.season_id=? AND c.tag=? AND c.archived=0 AND {LAZY_SEASON_POOL}", (sid, clan_tag)).fetchone()
            if not host:
                _fail(400, "Select an active Lazy hosting clan in this season")
        await _store(request).run_tx(_manual_candidates_transaction_2)
        provider = request.app['providers']
        try:
            account, owner = await asyncio.wait_for(asyncio.gather(provider.player(tag), provider.linked_owner(tag)), timeout=20)
        except (ProviderUnavailable, TimeoutError, KeyError):
            _fail(503, 'Could not verify this player and Discord link. Try again shortly')
        if account.get('tag') != tag:
            _fail(503, 'Player lookup did not match the requested tag')
        identity = {'tag': tag, 'player_name': account.get('name'), 'town_hall': account.get('town_hall'), 'user_id': owner}
    try:
        store: object
        def _manual_candidates_transaction_3(db):
            _require_draft(db, sid, _fail)
            _cas(db, sid, revision, _fail)
            store = RaffleStore(db, sid)
            if removing:
                store.remove_manual_candidate(tag, actor)
            else:
                store.add_manual_candidate(identity, clan_tag, body['reason'].strip(), actor)
            _bump(db, sid, actor)
        await _store(request).run_tx(_manual_candidates_transaction_3)
    except RaffleConflict as exc:
        _fail(409, str(exc))
    return await _response(request, sid)


def routes():
    from .app import API
    base = API + '/seasons/{season_id}/bonus-raffle'
    return [web.get(base + '/main-rules-preview', main_rules_preview),
            web.patch(base + '/main-settings', main_settings),
            web.patch(base + '/main-exclusion', main_exclusion),
            web.patch(base + '/account-review', account_review),
            web.get(base + '/clan-rep-members', clan_rep_members),
            web.post(base + '/rep-accounts', rep_accounts),
            web.patch(base + '/rep-accounts', rep_accounts),
            web.delete(base + '/rep-accounts', rep_accounts),
            web.post(base + '/manual-candidates', manual_candidates),
            web.delete(base + '/manual-candidates', manual_candidates),
            web.get(base, state), web.get(API + '/seasons/{season_id}/bonus-status', bonus_status),
            web.post(base + '/refresh-results', refresh_results), web.patch(base + '/policy', policy),
            web.post(base + '/preview', preview), web.post(base + '/draw', draw),
            web.post(base + '/{draw_id}/approve', approve), web.post(base + '/{draw_id}/cancel', cancel), web.post(base + '/{draw_id}/send', send)]
