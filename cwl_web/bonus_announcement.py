"""Staff send of the combined Lazy CWL bonus announcement (all Lazy clans or one clan).

Reads approved draws and stored winners only. Sends Components V2 messages through the
shared announcement transport. Uncertain sends are never retried automatically.
"""

from utils.cwl_roster_sequence import persist_delivery_result
import asyncio
import hashlib
import logging
import re
from datetime import datetime
from pathlib import Path

from aiohttp import web

from extensions.cwl_discord_transport import AnnouncementRejected, AnnouncementUnavailable, DiscordTransport
from utils import cwl_bonus_announcement as render
from utils import cwl_bonus_history_image as history_image
from utils.cwl_bonus_raffle_store import RaffleStore, now
from .bonus_raffle import _bonus_status
from .bonuses import _require_draft
from .roster_owner_names import cached_owner_nicknames

API = '/api/cwl'
GUILD_ID = '644963518025826315'
FOOTER_PATH = Path(__file__).resolve().parents[1] / 'assets' / render.FOOTER_FILE
# The image shows the winners of the 3 seasons before this one (2026-11-13 decision).
HISTORY_SEASONS = 3


def _scope(scope, clan_tag):
    from .app import _fail
    if scope not in ('all', 'one'):
        _fail(400, 'Select All Lazy clans or One clan')
    if scope == 'one' and (not isinstance(clan_tag, str) or not re.fullmatch(r'#[0-9A-Z]{3,12}', clan_tag)):
        _fail(400, 'Select a Lazy clan')
    return scope, clan_tag if scope == 'one' else None


def collect(db, sid, scope, clan_tag):
    """Return (clan options, blockers, announcement data). Stored data only; no Discord call."""
    status = _bonus_status(db, sid)
    store = RaffleStore(db, sid)
    cycle = status['cycle']
    lazy = status['pools']['lazy']
    options = [{'tag': c['tag'], 'name': c['name'], 'draw_state': c['draw_state'],
                'ready': c['draw_state'] in ('approved', 'sent'),
                'posted_with_all': c.get('posted_with_all', False)} for c in lazy]
    blockers = []
    if not cycle:
        blockers.append('Select the CWL month in Results first.')
    if scope == 'one':
        chosen = [c for c in options if c['tag'] == clan_tag]
        if not chosen:
            blockers.append('This clan is not a Lazy clan with results this season.')
    else:
        chosen = options
        if not chosen:
            blockers.append('No Lazy clans have results this season.')
    for clan in chosen:
        if not clan['ready']:
            blockers.append(f"{clan['name']}: approve the winners first.")
    lengths = {row['tag']: row['months'] for row in store.sit_out_settings()}
    draws = [d for d in store.draws() if d['cycle'] == cycle and d['pool'] == 'lazy' and not d['cancelled_at']]
    current = {row['tag']: row for row in store.lazy_winners(cycle)} if cycle else {}
    clans = []
    for clan in chosen:
        if not clan['ready']:
            continue
        draw = next(d for d in draws if d['clan_tag'] == clan['tag'] and d['approved_at'])
        snapshot = draw['snapshot']
        winners = []
        for account in snapshot['winners']:
            if account['tag'] not in current:
                blockers.append(f"{clan['name']}: a winner was voided. Review the clan first.")
                continue
            winners.append({'tag': account['tag'], 'player_name': account.get('player_name') or '',
                            'user_id': account.get('user_id')})
        clans.append({'tag': clan['tag'], 'name': clan['name'], 'bonus_count': snapshot['slots'],
                      'sit_out_months': lengths.get(clan['tag'], 3), 'winners': winners})
    history = []
    for back in range(HISTORY_SEASONS, 0, -1):
        past = RaffleStore.shift_cycle(cycle, -back) if cycle else None
        if past:
            rows = sorted(store.lazy_winners(past), key=lambda r: r['tag'])
            history.append({'cycle': past, 'label': datetime.strptime(past, '%Y-%m').strftime('%B %Y'),
                            'winners': [{'tag': r['tag'], 'player_name': r['player_name'] or ''} for r in rows]})
    users = store.discord_users([w['tag'] for c in clans for w in c['winners'] if not w['user_id']])
    for clan in clans:
        for winner in clan['winners']:
            winner['user_id'] = winner['user_id'] or users.get(winner['tag'])
    data = {'cycle': cycle, 'history': history, 'clans': clans}
    return options, blockers, data


def _ping(value):
    return value in ('1', 'true', True)


def previous_posts(db, sid, data):
    """Receipts overlapping the approved draws in this preview."""
    clans = {clan['tag'] for clan in data['clans']}
    approved = {draw['clan_tag']: str(draw['approved_at']) for draw in RaffleStore(db, sid).draws()
                if draw['pool'] == 'lazy' and draw['cycle'] == data['cycle']
                and draw['approved_at'] and not draw['cancelled_at']}
    return [record for record in RaffleStore(db, sid).lazy_post_records(data['cycle'], clans)
            if record['status'] == 'sending' or any(
                tag in clans and tag in approved and str(record['at']) >= approved[tag]
                for tag in record.get('clans') or [])]


async def preview(request):
    from .app import _require, _sid, _store, _fail
    _require(request, 'editor')
    sid = _sid(request)
    scope, clan_tag = _scope(request.query.get('scope'), request.query.get('clan_tag'))
    ping = _ping(request.query.get('ping'))
    blockers: object
    data: object
    options: object
    prior: object
    def _preview_transaction_1(db):
        nonlocal blockers, data, options, prior
        options, blockers, data = collect(db, sid, scope, clan_tag)
        prior = previous_posts(db, sid, data)
    await _store(request).run_tx(_preview_transaction_1)
    users = {w['user_id'] for c in data['clans'] for w in c['winners'] if w['user_id']}
    names = cached_owner_nicknames(request, users)
    fingerprint = render.fingerprint(data, ping)
    pages = []
    if data['clans']:
        # The fingerprint in the URL makes the browser fetch a new image when the winners change.
        history_url = f"{API}/seasons/{sid}/bonus-raffle/lazy-announcement/history.png?v={fingerprint[:16]}"
        try:
            pages = [render.preview_parts(p, history_url) for p in render.messages(data, names, preview=True, ping=ping)]
        except ValueError as exc:
            blockers.append(str(exc))
    return web.json_response({
        'cycle': data['cycle'], 'scope': scope, 'clan_tag': clan_tag, 'ping': ping,
        'clans': options, 'blockers': blockers, 'pages': pages,
        'history': [{'label': h['label'], 'count': len(h['winners'])} for h in data['history']],
        'clan_count': len(data['clans']),
        'ping_count': len(render.ping_users(data)) if ping else 0,
        'winner_count': sum(len(c['winners']) for c in data['clans']),
        'unlinked_count': sum(1 for c in data['clans'] for w in c['winners'] if not w['user_id']),
        'fingerprint': fingerprint, 'previous_posts': prior})


async def history_png(request):
    """Read-only PNG of the history image for the dashboard preview. Stored data only."""
    from .app import _require, _sid, _store
    _require(request, 'editor')
    sid = _sid(request)
    data: object
    def _history_png_transaction_1(db):
        nonlocal data
        _, _, data = collect(db, sid, 'all', None)
    await _store(request).run_tx(_history_png_transaction_1)
    return web.Response(body=history_image.render(data['history']), content_type='image/png',
                        headers={'Cache-Control': 'private, max-age=300'})


def _prior(db, sid, request_id):
    return RaffleStore(db, sid).lazy_post_attempt(request_id)


def _audit(db, sid, actor, record):
    RaffleStore(db, sid).record_lazy_post(actor, record)


def _url(channel_id, message_id):
    return f'https://discord.com/channels/{GUILD_ID}/{channel_id}/{message_id}'


async def send(request):
    from .app import _require, _sid, _store, _json, _fail
    actor = _require(request, 'editor')['user_id']
    body = await _json(request)
    required = {'scope', 'clan_tag', 'ping', 'channel_id', 'request_id', 'fingerprint'}
    if (set(body) not in (required, required | {'repost'})
            or type(body.get('repost', False)) is not bool):
        _fail(400, 'Review the announcement and select a channel')
    scope, clan_tag = _scope(body['scope'], body['clan_tag'])
    channel_id, request_id, ping = body['channel_id'], body['request_id'], body['ping']
    if not isinstance(channel_id, str) or not re.fullmatch(r'[0-9]{15,22}', channel_id):
        _fail(400, 'Select an announcement channel')
    if (not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{24}', request_id)
            or type(ping) is not bool or not isinstance(body['fingerprint'], str) or len(body['fingerprint']) != 64):
        _fail(400, 'Review the announcement again')
    sid = _sid(request)
    store = _store(request)
    transport = request.app.get('announcement_transport') or DiscordTransport()
    claim = ('lazy', sid, request_id)
    reserved = False

    def checked(db):
        _require_draft(db, sid, _fail)
        prior = _prior(db, sid, request_id)
        if prior:
            done = next((row for row in reversed(prior)
                         if row.get('status') in ('sent', 'failed', 'uncertain')), None)
            if done:
                if done['status'] == 'uncertain':
                    receipt = next(row for row in RaffleStore(db, sid).lazy_post_records()
                                   if row['request_id'] == request_id)
                    return None, web.json_response({
                        'error': 'This post has an uncertain outcome. Check Discord before posting again.',
                        'code': 'already_posted', 'previous_posts': [receipt],
                    }, status=409)
                return None, web.json_response(done)
            _fail(409, 'This send was already requested. Check Discord before you send again.')
        _, blockers, data = collect(db, sid, scope, clan_tag)
        if blockers:
            _fail(409, blockers[0])
        overlapping = previous_posts(db, sid, data)
        if any(row['status'] == 'sending' for row in overlapping):
            return None, web.json_response({
                'error': 'Another post is being sent. Check Discord.',
                'previous_posts': overlapping,
            }, status=409)
        posted = [row for row in overlapping if row['status'] in ('sent', 'uncertain')]
        if posted and not body.get('repost'):
            return None, web.json_response({
                'error': 'This announcement was already posted. Check Discord before posting again.',
                'code': 'already_posted', 'previous_posts': posted,
            }, status=409)
        if render.fingerprint(data, ping) != body['fingerprint']:
            _fail(409, 'The announcement changed. Review the preview again.')
        return data, None

    data: object
    done: object
    def _send_transaction_1(db):
        nonlocal data, done
        data, done = checked(db)
    await store.run_tx(_send_transaction_1)
    if done is not None:
        return done
    try:
        channel = await transport.get_channel(channel_id)
    except (AnnouncementRejected, AnnouncementUnavailable, ValueError):
        _fail(503, 'Channel unavailable or outside this server. Select a usable server channel.')
    if channel['id'] != channel_id:
        _fail(503, 'Discord channel lookup did not match')
    try:
        pages = render.messages(data, ping=ping)
    except ValueError as exc:
        _fail(409, str(exc))
    files = {render.FOOTER_FILE: FOOTER_PATH.read_bytes(), history_image.FILE_NAME: history_image.render(data['history'])}
    record = {'request_id': request_id, 'scope': scope, 'clan_tag': clan_tag, 'ping': ping,
              'channel_id': channel_id, 'cycle': data['cycle'], 'clans': [c['tag'] for c in data['clans']],
              'pages': len(pages), 'at': now()}

    def _send_transaction_2(db):
        nonlocal done, reserved
        _, done = checked(db)
        if done is not None:
            return
        # Overlap checking and the durable claim share one transaction.
        _audit(db, sid, actor, {**record, 'status': 'sending'})
        reserved = True
        store.bonus_delivery_started(claim)

    sent = []
    try:
        await store.run_tx(_send_transaction_2)
        if done is not None:
            return done
        status, failure = 'sent', None
        try:
            for index, payload in enumerate(pages):
                nonce = hashlib.blake2s(f'lazy-bonus:{sid}:{request_id}:{index}'.encode(), digest_size=12).hexdigest()
                attached = [(name, files[name]) for name in render.attachments(payload)]
                sent.append(await transport.send_components(channel_id, payload, nonce, files=attached))
        except asyncio.CancelledError:
            interrupted = {**record, 'status': 'uncertain',
                           'failure': 'Delivery interrupted. Check Discord first. The post can be there.',
                           'message_ids': sent, 'urls': [_url(channel_id, message) for message in sent]}
            def _interrupted_transaction(db):
                _audit(db, sid, actor, interrupted)
            try:
                await persist_delivery_result(store.run_tx(_interrupted_transaction))
            except (Exception, asyncio.CancelledError):
                logging.getLogger(__name__).warning('Interrupted Lazy bonus receipt cleanup unavailable')
            raise
        except Exception as exc:
            status = 'failed' if isinstance(exc, AnnouncementRejected) and not sent else 'uncertain'
            failure = ('Discord rejected the message. Check channel permissions.' if status == 'failed'
                       else 'Delivery stopped. Check Discord before you send again; this will not resend automatically.')
        result = {**record, 'status': status, 'failure': failure,
                  'message_ids': sent, 'urls': [_url(channel_id, m) for m in sent]}
        def _send_transaction_3(db):
            _audit(db, sid, actor, result)
        await persist_delivery_result(store.run_tx(_send_transaction_3))
        return web.json_response(result)
    finally:
        if reserved:
            # A later successful storage operation closes only this completed
            # attempt if its terminal outcome could not be saved.
            store.bonus_delivery_finished(claim, message_ids=sent)


def routes():
    base = API + '/seasons/{season_id}/bonus-raffle/lazy-announcement'
    return [web.get(base, preview), web.post(base, send), web.get(base + '/history.png', history_png)]
