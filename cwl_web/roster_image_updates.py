"""Automatic publication image updates through the existing delivery adapter."""
import asyncio
import hashlib
import json
import math
import re
from types import SimpleNamespace

from aiohttp import web

from utils.cwl_roster_image_store import ImageConflict, RosterImageStore, has_active_image_message
from utils.cwl_roster_messages import closing_message
from utils.cwl_roster_order import ordered_roster_clans
from utils.cwl_roster_sequence import persist_delivery_result
from .roster_image_posts import execute_delivery, groups_for, staff
from .server_management import discord, GUILD_ID, DiscordDeliveryUncertain


def nonce(job, kind, clan=''):
    value = f"{job['season_id']}:{job['pool']}:{job['target_version']}:{kind}:{clan}"
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def plan_steps(storage, job):
    publication = storage.publication(job['season_id'], job['target_version'])
    if not publication:
        raise ImageConflict('The published roster is unavailable')
    _, _, groups = groups_for(publication)
    clans = ordered_roster_clans(group for group in groups.values() if group['pool'] == job['pool'])
    posts = storage.posts(job['season_id'])['posts']
    previous = {post['clan_tag']: post for post in posts if post['pool'] == job['pool']}
    for post in previous.values():
        if post['status'] in ('sending', 'uncertain'):
            raise ImageConflict('Check Discord before updating unfinished clan images')
    closing = storage.closing_receipt(job['sequence_id']) if job.get('sequence_id') else None
    if closing and closing['status'] in ('sending', 'uncertain'):
        raise ImageConflict('Check Discord before updating the unfinished closing note')
    steps = []
    new = []
    for clan in clans:
        post = previous.get(clan['tag'])
        pending_conversion = bool(post and closing and closing['status'] == 'posted'
                                  and post['status'] == 'failed'
                                  and post.get('message_id') == closing.get('message_id'))
        item = {'kind': 'update' if has_active_image_message(post) and not pending_conversion else 'post',
                'clan_tag': clan['tag'], 'name': clan['name']}
        if item['kind'] == 'post':
            new.append(item)
        else:
            steps.append(item)
    current_tags = {clan['tag'] for clan in clans}
    dropped = []
    for tag, post in previous.items():
        failed_conversion = bool(closing and closing['status'] == 'posted' and post['status'] == 'failed'
                                 and post.get('message_id') == closing.get('message_id'))
        if tag not in current_tags and post.get('message_id') and post['status'] != 'dropped' and not failed_conversion:
            name = tag
            old = storage.publication(job['season_id'], post['posted_version'])
            if old:
                name = groups_for(old)[2].get(tag, {}).get('name', tag)
            dropped.append({'tag': tag, 'name': name, 'pool': job['pool']})
    steps.extend({'kind': 'drop', 'clan_tag': clan['tag'], 'name': clan['name']}
                 for clan in ordered_roster_clans(dropped))
    convert = bool(new and closing and closing['status'] == 'posted'
                   and closing['channel_id'] == job['channel_id'])
    if convert:
        new[0]['convert_closing'] = True
    steps.extend(new)
    if convert or (job.get('sequence_id') and (not closing or closing['status'] == 'failed')):
        steps.append({'kind': 'closing', 'clan_tag': '', 'name': 'Closing note'})
    for step in steps:
        step['request_id'] = nonce(job, step['kind'], step['clan_tag'])
    return steps


class ImageUpdateWorker:
    def __init__(self, app, authorize):
        self.app = app
        self.request = SimpleNamespace(app=app)
        self.storage = RosterImageStore(app['store'])
        self.authorize = authorize

    async def guard(self, job):
        if not self.storage.image_update_current(job):
            raise web.HTTPConflict(text='A newer publication replaced this update')
        if not await self.authorize(job):
            raise web.HTTPForbidden(text='Publish permission was removed')
        if not self.storage.image_update_current(job):
            raise web.HTTPConflict(text='A newer publication replaced this update')

    async def advance(self, item):
        storage = self.storage
        job = await storage.store.run_writer(lambda: storage.claim_image_update(
            item['season_id'], item['pool'], item['target_version']))
        if not job:
            return
        try:
            await self.guard(job)
            if job.get('confirmation_pending'):
                from .manage_bridge import _mongo
                from utils.cwl_web_bridge import get_roster_send_status
                async with _mongo(self.request) as mongo:
                    native = await get_roster_send_status(
                        mongo, GUILD_ID, job['cycle'], job['pool'])
                observed = {job['pool']: {**(native or {}), 'cycle': job['cycle'], 'pool': job['pool']}}
                job = await storage.store.run_writer(
                    lambda: storage.confirm_image_update(job, observed))
                if job['state'] != 'running':
                    return
            if not job.get('plan_json'):
                steps = plan_steps(storage, job)
                job = await storage.store.run_writer(lambda: storage.plan_image_update(job, steps))
            else:
                steps = json.loads(job['plan_json'])
            if not steps:
                await storage.store.run_writer(lambda: storage.finish_image_update(job))
                return
            while job['step'] < len(steps):
                step = steps[job['step']]
                await self.guard(job)
                admitted = await storage.store.run_writer(lambda: storage.begin_image_update_step(
                    job, step['request_id'], step['name']))
                if not admitted:
                    await self.stop_owned(job, 'The image update changed before delivery')
                    return
                try:
                    receipt = await self.deliver(job, step)
                except asyncio.CancelledError:
                    await persist_delivery_result(storage.store.run_writer(
                        lambda: storage.finish_image_update_step(
                            job, 'uncertain', 'Delivery interrupted; check Discord first')))
                    raise
                except Exception as exc:
                    active = storage.image_update(job['season_id'], job['pool'])
                    active_request = (active or {}).get('current_request_id') or step['request_id']
                    saved = (storage.closing_receipt(job['sequence_id']) if step['kind'] == 'closing'
                             else storage.receipt(active_request))
                    if saved and saved['request_id'] != active_request:
                        saved = None
                    if saved is None:
                        await storage.store.run_writer(lambda: storage.abandon_image_update_step(
                            job, active_request, str(getattr(exc, 'text', None) or 'Could not prepare the image')))
                        return
                    status = 'uncertain' if saved and saved['status'] in ('sending', 'uncertain') else 'failed'
                    if saved and saved['status'] == 'sending':
                        await persist_delivery_result(storage.store.run_writer(
                            lambda: storage.finish_image_update_closing(job, saved, 'uncertain', error='Check Discord before retrying')
                            if step['kind'] == 'closing'
                            else storage.finish(saved, 'uncertain', error='Check Discord before retrying')))
                    await persist_delivery_result(storage.store.run_writer(
                        lambda: storage.finish_image_update_step(
                            job, status, str(getattr(exc, 'text', None) or 'Could not finish the image update'))))
                    return
                status = receipt['status']
                if receipt.get('retry_after') is not None:
                    await storage.store.run_writer(lambda: storage.finish_image_update_step(
                        job, 'failed', 'Discord rate limit'))
                    wait = receipt['retry_after']
                    if isinstance(wait, bool) or not isinstance(wait, (float, int)) or not math.isfinite(wait) or wait < 0:
                        return
                    await asyncio.sleep(wait)
                    if not await self.authorize(job):
                        return
                    await storage.store.run_writer(lambda: storage.resume_image_update(
                        job['season_id'], job['pool'], job['target_version'], job['actor_id']))
                    return
                await persist_delivery_result(storage.store.run_writer(
                    lambda: storage.finish_image_update_step(job, status, receipt.get('error'))))
                if status not in ('posted', 'dropped'):
                    return
                refreshed = storage.image_update(job['season_id'], job['pool'])
                if not refreshed or refreshed['target_version'] != job['target_version']:
                    return
                job = refreshed
        except asyncio.CancelledError:
            raise
        except (web.HTTPException, ImageConflict) as exc:
            await self.stop_owned(job, str(getattr(exc, 'text', None) or exc))
        except Exception:
            await self.stop_owned(job, 'Could not prepare this image update. Retry after checking its status.')

    async def stop_owned(self, job, error):
        """Settle only the claimed version and token; a newer row cannot hide it."""
        state = 'stopped' if self.storage.image_update_current(job) else 'superseded'
        try:
            await self.storage.store.run_writer(
                lambda: self.storage.finish_image_update(job, state, error))
        except ImageConflict:
            # A settled receipt or another owner cannot be overwritten here.
            pass

    async def deliver(self, job, step):
        if step['kind'] == 'closing':
            return await self.closing(job, step)
        response = await execute_delivery(
            self.request, actor={'user_id': job['actor_id']}, sid=job['season_id'],
            pool=job['pool'], clan=step['clan_tag'], version=job['target_version'],
            nonce=step['request_id'], operation=step['kind'],
            before_call=lambda: self.guard(job),
            destination=job['channel_id'] if job.get('sequence_id') else None,
            conversion_job=job if step.get('convert_closing') else None, update_job=job,
        )
        value = json.loads(response.text)
        return value.get('post') or {'status': 'failed', 'error': value.get('error'),
                                    'retry_after': value.get('retry_after')}

    async def closing(self, job, step):
        storage = self.storage
        payload = closing_message()
        await self.guard(job)
        destination = await discord(self.request, 'GET', f"/channels/{job['channel_id']}")
        if str(destination.get('guild_id')) != str(GUILD_ID) or destination.get('type') not in (0, 5):
            raise web.HTTPForbidden(text='The announcement channel is unavailable')
        await self.guard(job)
        receipt, acquired = await storage.store.run_writer(
            lambda: storage.claim_image_update_closing(job, step['request_id'], payload))
        if not acquired:
            return receipt
        try:
            await self.guard(job)
            result = await discord(self.request, 'POST', f"/channels/{job['channel_id']}/messages",
                                   json={**payload, 'nonce': step['request_id'], 'enforce_nonce': True},
                                   roster_delivery=True, allow_redirects=False)
            message = str((result or {}).get('id') or '')
            if not re.fullmatch(r'\d{15,22}', message):
                raise DiscordDeliveryUncertain('Discord did not confirm a message ID')
        except web.HTTPTooManyRequests as exc:
            wait = float(json.loads(exc.text).get('retry_after', 1))
            return await persist_delivery_result(storage.store.run_writer(
                lambda: storage.finish_image_update_closing(job, receipt, 'failed',
                    error='Discord rate limit', retry_after=wait)))
        except asyncio.CancelledError:
            await persist_delivery_result(storage.store.run_writer(
                lambda: storage.finish_image_update_closing(job, receipt, 'uncertain',
                    error='Check Discord: the closing note may have posted')))
            raise
        except (DiscordDeliveryUncertain, TimeoutError):
            await persist_delivery_result(storage.store.run_writer(
                lambda: storage.finish_image_update_closing(job, receipt, 'uncertain',
                    error='Check Discord: the closing note may have posted')))
            return {'status': 'uncertain', 'error': 'Check Discord: the closing note may have posted'}
        except web.HTTPException as exc:
            return await persist_delivery_result(storage.store.run_writer(
                lambda: storage.finish_image_update_closing(job, receipt, 'failed', error=exc.text)))
        except Exception:
            return await persist_delivery_result(storage.store.run_writer(
                lambda: storage.finish_image_update_closing(job, receipt, 'uncertain',
                    error='Check Discord: the closing note may have posted')))
        return await persist_delivery_result(storage.store.run_writer(
            lambda: storage.finish_image_update_closing(job, receipt, 'posted', message)))


async def retry(request):
    from .app import _json, _sid
    actor = staff(request, send=True)
    body = await _json(request)
    pool = request.match_info['pool']
    version = body.get('version')
    if set(body) != {'version'} or pool not in ('main', 'lazy') or type(version) is not int or version < 1:
        raise web.HTTPBadRequest(text='Select the current image update')
    storage = RosterImageStore(request.app['store'])
    try:
        await storage.store.run_writer(lambda: storage.resume_image_update(
            _sid(request), pool, version, actor['user_id']))
    except ImageConflict as exc:
        raise web.HTTPConflict(text=str(exc)) from None
    return web.json_response({'image_update': storage.image_update_status(_sid(request), pool)})


async def recover_closing(request):
    """Explicit check-first duplicate consent for the current automatic closing."""
    from .app import _json, _sid
    actor = staff(request, send=True)
    body = await _json(request)
    pool = request.match_info['pool']
    version = body.get('version')
    revision = body.get('recovery_revision')
    if (set(body) != {'version', 'recovery_revision', 'confirm_duplicate'}
            or pool not in ('main', 'lazy') or type(version) is not int or version < 1
            or not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{64}', revision)
            or body.get('confirm_duplicate') is not True):
        raise web.HTTPBadRequest(text='Check Discord first and confirm Post again anyway')
    storage = RosterImageStore(request.app['store'])
    jobs = request.app.get('roster_sequence_jobs')
    if jobs and f'update:{_sid(request)}:{pool}' in jobs.tasks:
        raise web.HTTPConflict(text='The current image update is still finishing')
    try:
        await storage.store.run_writer(lambda: storage.recover_image_update_closing(
            _sid(request), pool, version, actor['user_id'], revision, confirm_duplicate=True))
    except ImageConflict as exc:
        raise web.HTTPConflict(text=str(exc)) from None
    return web.json_response({'image_update': storage.image_update_status(_sid(request), pool)}, status=202)
