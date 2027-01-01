"""Staff authorization and HTTP adaptation for roster image delivery."""
import re
from utils.cwl_roster_order import ordered_roster_clans
from aiohttp import web
from utils.cwl_roster_image_store import RosterImageStore, has_active_image_message
from utils.cwl_roster_sequence import cancel_image_claim, persist_delivery_result
from .server_management import discord, GUILD_ID


def staff(request, *, send=False):
    from .app import _require, _owner
    from .access_control import request_scopes
    actor = _require(request, 'editor')
    if send and not _owner(actor) and 'cwl_send' not in request_scopes(request, actor['user_id']):
        raise web.HTTPForbidden(text='You do not have permission for this CWL action.')
    return actor


def store(request):
    return RosterImageStore(request.app['store'])


async def channels(request):
    staff(request, send=True)
    return web.json_response({'channels': store(request).channels()})


async def configure(request):
    from .app import _json
    actor = staff(request, send=True)
    body = await _json(request)
    if set(body) != {'pool', 'channel_id'} or body.get('pool') not in ('main', 'lazy'):
        raise web.HTTPBadRequest(text="Select Main or Lazy and a text channel.")
    channel = body['channel_id']
    if not isinstance(channel, str) or not re.fullmatch(r'\d{15,22}', channel):
        raise web.HTTPBadRequest(text="Select a text channel in this server.")
    destination = await discord(request, 'GET', f'/channels/{channel}')
    if str(destination.get('guild_id')) != str(GUILD_ID) or destination.get('type') not in (0, 5):
        raise web.HTTPBadRequest(text="Select a text channel in this server.")
    return web.json_response((await store(request).store.run_writer(lambda: store(request).configure(body['pool'], channel, str(destination.get('name') or channel), actor['user_id']))))


async def posts(request):
    from .app import _sid, _season
    staff(request)
    sid = _sid(request)
    def _posts_transaction_1(db):
        _season(db, sid)
    await request.app['store'].run_tx(_posts_transaction_1)
    storage = store(request)
    await storage.store.run_writer(lambda: storage.reconcile_image_updates(sid=sid))
    result = storage.posts(sid)
    from .roster_image_destination import new_post_destination
    image_updates = {pool: storage.image_update_status(sid, pool) for pool in ('main', 'lazy')}
    if any(status is not None for status in image_updates.values()):
        result['image_updates'] = image_updates
    result['destinations'] = {}
    result['closings'] = {}
    for pool in ('main', 'lazy'):
        sequence = storage.pool_sequence(sid, pool)
        closing = storage.closing_receipt(sequence['sequence_id']) if sequence else None
        if closing and closing['status'] == 'posted':
            result['closings'][pool] = {'sequence_id': sequence['sequence_id'], 'message_id': closing['message_id']}
        try:
            result['destinations'][pool] = {'channel_id': await new_post_destination(request, sid, pool)}
        except web.HTTPException as exc:
            result['destinations'][pool] = {'channel_id': None, 'reason': exc.text}
    publication = storage.publication(sid)
    result['clans'] = [] if publication is None else [{k: v for k, v in group.items() if k != 'accounts'} | {'count': len(group['accounts']), 'pages': (len(group['accounts']) + 14) // 15} for group in ordered_roster_clans(groups_for(publication)[2].values())]
    return web.json_response(result)


def routes():
    from .roster_image_updates import retry, recover_closing
    return [web.post('/api/cwl/seasons/{season_id}/roster-image-update/{pool}/retry', retry),
            web.post('/api/cwl/seasons/{season_id}/roster-image-update/{pool}/recover-closing', recover_closing),
            web.get('/api/cwl/roster-image-channels', channels),
            web.put('/api/cwl/roster-image-channels', configure),
            web.get('/api/cwl/seasons/{season_id}/roster-image-posts', posts),
            web.post('/api/cwl/seasons/{season_id}/roster-image-posts/{tag}', deliver),
            web.post('/api/cwl/seasons/{season_id}/roster-image-posts/{tag}/{operation}', deliver)]


def public_receipt(receipt):
    keys = ('request_id', 'operation', 'season_id', 'pool', 'clan_tag', 'channel_id', 'message_id', 'status', 'error', 'posted_version', 'target_version', 'posted_at')
    return {key: receipt.get(key) for key in keys}


def delivery_response(receipt):
    status = receipt['status']
    if receipt.get('retry_after') is not None:
        return web.json_response({'retry_after': receipt['retry_after'], 'error': 'Discord rate limit'}, status=429)
    code = 200 if status in ('posted', 'dropped', 'dismissed') else 409 if status == 'sending' else 503 if status == 'uncertain' else 400
    return web.json_response({'post': public_receipt(receipt), 'error': receipt.get('error') or ('Another post for this clan is in progress' if status == 'sending' else None)}, status=code)


def groups_for(publication):
    season, pub, accounts = publication
    import json
    clans = {c['tag']: c for c in json.loads(pub['clans_json'])}
    groups = {}
    for account in accounts:
        clan = account['assigned_clan_tag']
        if not clan:
            continue
        group = groups.setdefault(clan, {'tag': clan, 'name': account['assigned_clan_name'] or clan,
            'pool': clans.get(clan, {}).get('pool') or account['pool'],
            'capacity': clans.get(clan, {}).get('capacity'),
            'league': clans.get(clan, {}).get('cwl_league') or 'League unavailable', 'accounts': []})
        group['accounts'].append(account)
    return season, pub, groups


async def deliver(request):
    from .app import _json, _sid
    from .providers import tag as parse_tag
    actor = staff(request, send=True)
    body = await _json(request)
    if (set(body) - {'confirm_duplicate'} != {'pool', 'version', 'request_id'}
            or body.get('pool') not in ('main', 'lazy')
            or ('confirm_duplicate' in body and body['confirm_duplicate'] is not True)):
        raise web.HTTPBadRequest(text="Select a pool and published version.")
    version, nonce = body['version'], body['request_id']
    if type(version) is not int or version < 1 or not isinstance(nonce, str) or not re.fullmatch(r'[a-f0-9]{24}', nonce):
        raise web.HTTPBadRequest(text='Invalid version or request ID.')
    sid, pool = _sid(request), body['pool']
    try:
        clan = parse_tag(request.match_info['tag'])
    except ValueError:
        raise web.HTTPBadRequest(text='Invalid clan tag.') from None
    operation = request.match_info.get('operation', 'post')
    if operation not in ('post', 'update', 'drop', 'dismiss'):
        raise web.HTTPNotFound()
    return await execute_delivery(
        request, actor=actor, sid=sid, pool=pool, clan=clan, version=version,
        nonce=nonce, operation=operation, confirm_duplicate=body.get('confirm_duplicate', False),
    )


async def execute_delivery(request, *, actor, sid, pool, clan, version, nonce, operation,
                           confirm_duplicate=False, before_call=None, destination=None,
                           conversion_job=None, update_job=None):
    """The shared manual and automatic image delivery transaction and transport."""
    import asyncio
    import json
    import math
    import aiohttp
    from .roster_images import metadata, render
    from .server_management import DiscordDeliveryUncertain, DiscordItemNotFound
    from utils.cwl_roster_image_store import ImageConflict

    async def transport(method, path, **kwargs):
        if before_call is not None:
            await before_call()
        return await discord(request, method, path, **kwargs)

    storage = store(request)
    if operation == 'dismiss':
        try:
            return delivery_response((await storage.store.run_writer(lambda: storage.dismiss(sid, pool, clan, version, actor['user_id']))))
        except ImageConflict as exc:
            raise web.HTTPConflict(text=str(exc)) from None
    old_request = storage.receipt(nonce)
    if old_request:
        if (old_request['season_id'], old_request['pool'], old_request['clan_tag'], old_request['target_version'], old_request['operation']) != (sid, pool, clan, version, operation):
            raise web.HTTPConflict(text='Request ID belongs to a different action')
        if old_request.get('replacement_request_id'):
            old_request = storage.receipt(old_request['replacement_request_id'])
        return delivery_response(old_request)
    publication = storage.publication(sid)
    if not publication:
        raise web.HTTPConflict(text='Publish the roster before posting images')
    season, pub, groups = groups_for(publication)
    if pub['version'] != version:
        raise web.HTTPConflict(text='A newer roster is published. Refresh before posting images.')
    previous = storage.current(sid, pool, clan)
    if operation == 'post' and conversion_job is None and has_active_image_message(previous):
        raise web.HTTPConflict(text='This clan already has a message · use Update')
    if operation == 'post' and previous and previous['status'] == 'uncertain' and not confirm_duplicate:
        raise web.HTTPConflict(text='This clan may already have posted · confirm Post again anyway')
    if previous and previous['status'] in ('posted', 'dropped') and previous['posted_version'] == version:
        if (operation == 'drop') == (previous['status'] == 'dropped'):
            return delivery_response(previous)
    frozen = None
    conversion_recovery = False
    if previous and previous['status'] == 'uncertain':
        uncertain = storage.receipt(previous['request_id'])
        returned_clan = (uncertain and uncertain['operation'] == 'drop' and operation == 'update'
                         and version > uncertain['target_version'] and clan in groups and groups[clan]['pool'] == pool)
        removed_clan = (uncertain and uncertain['operation'] == 'update' and operation == 'drop'
                        and version > uncertain['target_version'] and (clan not in groups or groups[clan]['pool'] != pool))
        # A failed closing-to-clan PATCH is an edit of a known message. Staff
        # can explicitly check and update that same message without creating a
        # second post. Ordinary uncertain POSTs still need duplicate consent.
        sequence = storage.pool_sequence(sid, pool) if before_call is None and operation == 'update' else None
        closing = storage.closing_receipt(sequence['sequence_id']) if sequence else None
        conversion_recovery = (uncertain and uncertain['operation'] == 'post'
                               and uncertain.get('message_id') and sequence
                               and sequence.get('announcement_message_id') and closing
                               and closing['status'] == 'posted'
                               and uncertain['target_version'] <= version
                               and previous['message_id'] == uncertain['message_id'] == closing['message_id']
                               and previous['channel_id'] == uncertain['channel_id'] == closing['channel_id'])
        if uncertain and uncertain['operation'] != operation and not (returned_clan or removed_clan or conversion_recovery):
            raise web.HTTPConflict(text="Try the post again yourself before you change this message.")
    if previous and previous['status'] in ('uncertain', 'failed'):
        prior = storage.receipt(previous['request_id'])
        if prior and prior['operation'] == operation and prior['target_version'] == version:
            frozen = json.loads(prior['payload_json'])
    if operation == 'drop':
        if (clan in groups and groups[clan]['pool'] == pool) or not previous or not previous['message_id']:
            raise web.HTTPConflict(text='Only a previously posted clan no longer hosting can be marked dropped.')
        group = {'name': clan, 'tag': clan, 'pool': pool, 'league': '', 'accounts': []}
        if not frozen:
            old = storage.publication(sid, previous['posted_version'])
            if old:
                group = groups_for(old)[2].get(clan, group)
    else:
        group = groups.get(clan)
        if not group or group['pool'] != pool:
            raise web.HTTPBadRequest(text='This clan is not in the published pool.')
    if operation == 'post':
        if previous and previous['status'] in ('failed', 'uncertain'):
            # Recovery of an older post stays in its original destination.
            channel = previous['channel_id']
        else:
            from .roster_image_destination import new_post_destination
            channel = destination or await new_post_destination(request, sid, pool)
        message_id = None
    else:
        if not previous or not previous['message_id']:
            raise web.HTTPConflict(text='No posted message to edit.')
        channel, message_id = previous['channel_id'], previous['message_id']
    found_destination = await transport('GET', f'/channels/{channel}')
    if str(found_destination.get('guild_id')) != str(GUILD_ID) or found_destination.get('type') not in (0, 5):
        raise web.HTTPBadRequest(text="Select a text channel in this server.")
    if frozen is None:
        if operation != 'drop':
            await metadata(request, group)
            league = group.get('cwl_league')
            if (group.get('cwl_league_stale') or not isinstance(league, str)
                    or not league.strip() or league.strip().casefold() == 'league unavailable'):
                group['league'] = storage.posted_league(sid, pool, clan) or 'League unavailable'
            else:
                group['league'] = league.strip()
        from utils.cwl_roster_messages import clan_image_message, clan_name
        payload = ({'content': f"{clan_name(group['name'])} is no longer hosting · Roster v{version}",
                    'allowed_mentions': {'parse': []}, 'attachments': [], 'components': []}
                   if operation == 'drop' else clan_image_message(group['name'], clan))
        frozen = {'payload': payload, 'season_label': season['label'], 'name': group['name'], 'league': group['league']}
    if frozen['payload'].get('allowed_mentions') != {'parse': []}:
        raise web.HTTPConflict(text='Roster images must disable mentions')
    images = []
    if operation != 'drop':
        # Retry inputs come from the receipt and immutable publication rows, never live metadata.
        group = {**group, 'name': frozen['name'], 'league': frozen['league']}
        pages = math.ceil(len(group['accounts']) / 15)
        if pages > 10:
            raise web.HTTPBadRequest(text='This roster is too large to send.')
        images = await asyncio.gather(*(asyncio.to_thread(render, {'label': frozen['season_label']}, pub, group, page) for page in range(1, pages + 1)))
    completed_claim = []
    def claim_image():
        if conversion_job is not None:
            result = storage.claim_closing_conversion(conversion_job, clan, nonce, frozen)
        else:
            result = storage.claim(sid, pool, clan, version, nonce, operation, channel, message_id, frozen, actor['user_id'], confirm_duplicate=confirm_duplicate, announcement_channel=channel if operation == 'post' else None,
                                   **({'image_update_job': update_job} if update_job is not None else {}))
        completed_claim.append(result)
        return result
    try:
        # Recheck after rendering; current announcement state may have changed.
        if operation == 'post' and not (previous and previous['status'] in ('failed', 'uncertain')):
            from .roster_image_destination import new_post_destination
            if (destination or await new_post_destination(request, sid, pool)) != channel:
                raise ImageConflict('The announcement destination changed; review again')
        receipt, acquired = await storage.store.run_writer(claim_image)
    except asyncio.CancelledError:
        if completed_claim and completed_claim[0][1]:
            await cancel_image_claim(storage, completed_claim[0][0], error='Check Discord: this clan may have posted')
        raise
    except ImageConflict as exc:
        raise web.HTTPConflict(text=str(exc)) from None
    if not acquired:
        return delivery_response(receipt)
    if conversion_job is not None:
        message_id = receipt['message_id']
    payload = dict(frozen['payload'])
    if operation == 'post':
        payload.update(nonce=nonce, enforce_nonce=True)
    payload['attachments'] = [{'id': i, 'filename': f'roster-{clan[1:]}-{i+1}.png'} for i in range(len(images))]
    method = 'PATCH' if conversion_job is not None else 'POST' if operation == 'post' else 'PATCH'
    path = f'/channels/{channel}/messages' + (f'/{message_id}' if message_id else '')
    async def send_message():
        if images:
            form = aiohttp.FormData()
            form.add_field('payload_json', json.dumps(payload))
            for i, png in enumerate(images):
                form.add_field(f'files[{i}]', png, filename=payload['attachments'][i]['filename'], content_type='image/png')
            return await transport(method, path, data=form, roster_delivery=True, allow_redirects=False)
        return await transport(method, path, json=payload, roster_delivery=True, allow_redirects=False)
    reposted = False
    try:
        try:
            result = await send_message()
        except DiscordItemNotFound as exc:
            if conversion_recovery or exc.discord_code != 10008 or (operation != 'update' and conversion_job is None):
                raise
            completed_replacement = []
            def replace_deleted():
                replacement = (storage.finish_closing_conversion(conversion_job, receipt, 'failed', deleted=True)
                               if conversion_job is not None else storage.repost_deleted(receipt))
                completed_replacement.append(replacement)
                return replacement
            try:
                receipt = await storage.store.run_writer(replace_deleted)
            except asyncio.CancelledError:
                if completed_replacement:
                    receipt = completed_replacement[0]
                raise
            method, path, message_id = 'POST', f'/channels/{channel}/messages', None
            payload.update(nonce=receipt['request_id'], enforce_nonce=True)
            reposted = True
            result = await send_message()
        message_id = str((result or {}).get('id') or message_id or '')
        if not re.fullmatch(r'\d{15,22}', message_id):
            raise DiscordDeliveryUncertain('Discord did not return a message ID')
    except web.HTTPTooManyRequests as exc:
        wait = float(json.loads(exc.text).get('retry_after', 1))
        (await persist_delivery_result(storage.store.run_writer(lambda: storage.finish(receipt, 'failed', error='Discord rate limit', retry_after=wait))))
        return web.json_response({'retry_after': wait, 'error': 'Discord rate limit'}, status=429)
    except web.HTTPNotFound as exc:
        deleted = isinstance(exc, DiscordItemNotFound) and exc.discord_code == 10008
        error = 'Message was deleted in Discord' if deleted else 'Channel or message not found in Discord'
        return delivery_response((await persist_delivery_result(storage.store.run_writer(lambda: storage.finish(receipt, 'dropped' if operation == 'drop' and deleted else 'failed', error=error, clear_message=operation == 'update' and deleted)))))
    except asyncio.CancelledError:
        await cancel_image_claim(storage, receipt, error='Check Discord: this clan may have posted')
        raise
    except (DiscordDeliveryUncertain, aiohttp.ClientError, TimeoutError):
        return delivery_response((await persist_delivery_result(storage.store.run_writer(lambda: storage.finish(receipt, 'uncertain', error='Check Discord: this clan may have posted')))))
    except web.HTTPException as exc:
        return delivery_response((await persist_delivery_result(storage.store.run_writer(lambda: storage.finish(receipt, 'failed', error=exc.text)))))
    def finish_confirmed():
        if conversion_job is not None and not reposted:
            return storage.finish_closing_conversion(conversion_job, receipt, 'posted', message_id)
        return storage.finish(receipt, 'dropped' if operation == 'drop' else 'posted', message_id,
                              error='Reposted (old message was deleted)' if reposted else None)
    result = await persist_delivery_result(storage.store.run_writer(finish_confirmed))
    return delivery_response(result)
