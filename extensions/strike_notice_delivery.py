"""Discord transport for strike notices; uncertain attempts are never replayed."""
import asyncio
import re
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import aiohttp

import hikari

from utils.clan_directory import is_active_clan
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.strike_store import utc
from utils.strike_warning import warning_context
from utils.strike_notices import FOOTER, render_notice, sample_notice, serialize_notice


async def _destination(rest, channel_id):
    channel = await rest.fetch_channel(int(channel_id))
    if (int(getattr(channel, 'guild_id', 0)) != WARRIORS_UNITED_GUILD_ID or
            getattr(channel, 'type', None) not in (hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS)):
        raise ValueError('Select a text or announcement channel in Warriors United.')
    return channel


async def _current(store, event, test):
    if test or 'enabled_since' not in event:
        return True
    config = await store.get_settings(event['clan_tag']) or {}
    return bool(config.get('enabled') and config.get('channel_id') == event['channel_id'] and
                ('settings_version' not in event or config.get('version', 0) == event['settings_version']) and
                config.get('enabled_since') and utc(config['enabled_since']) == utc(event['enabled_since']))


async def send_notice(store, rest, event, rows, *, test=False, request_id=None, actor_id=None):
    """Claim before REST; persist each accepted part and permanently stop on ambiguity."""
    event_key = store.key(event['guild_id'], event['war_key'])
    phase = 'preparation'
    try:
        # send_test prepares its synthetic rows from this same context. Reuse
        # that read so a settings change cannot invalidate the sample warning.
        if not test or 'strike_limit' not in event:
            event = {**event, **await warning_context(store.db, event['guild_id'])}
        parts = render_notice(event, rows, test=test)
        if not parts:
            return None
        footer = (Path(__file__).resolve().parents[1] / FOOTER).read_bytes()
        phase = 'channel'
        await _destination(rest, event['channel_id'])
        phase = 'preparation'
        if not await _current(store, event, test):
            return None
        # Re-read eligibility before a new claim; an already claimed multipart
        # delivery retains its existing acknowledgement and cancellation rules.
        if not is_active_clan(await store.clan(event['clan_tag'])):
            return None
    except asyncio.CancelledError:
        raise
    except Exception:
        if not test:
            await store.record_delivery_problem(event['clan_tag'], event_key, preparation=phase != 'channel')
        raise
    try:
        receipt = await store.claim(event, rows, test=test, request_id=request_id, actor_id=actor_id)
        if receipt is None:
            key = 'test:' + str(UUID(str(request_id))) if test else store.key(event['guild_id'], event['war_key'])
            receipt = await store.get_delivery(key)
            if not test:
                await store.clear_delivery_problem(event['clan_tag'], event_key)
            return receipt
        if not test:
            await store.clear_delivery_problem(event['clan_tag'], event_key)
    except asyncio.CancelledError:
        if not test:
            await asyncio.shield(store.record_delivery_problem(event['clan_tag'], event_key, preparation=True))
        raise
    except Exception:
        if not test:
            await store.record_delivery_problem(event['clan_tag'], event_key, preparation=True)
        raise
    key, ids, mentioned = receipt['_id'], [], set()
    try:
        for index, part in enumerate(parts):
            if not await _current(store, event, test):
                return await store.finish(key, 'failed', ids, detail='Settings changed before the next part; delivery stopped.')
            allowed = {int(row['member_id']) for row in rows
                if row.get('link_status') != 'disputed' and row.get('link_reason') != 'owner_conflict'
                and isinstance(row.get('member_id'), (int, str)) and str(row['member_id']).isdigit()
                and int(row['member_id']) > 0}
            content = str(serialize_notice([part]))
            present = {int(value) for value in re.findall(r'<@(\d+)>', content)}
            users = [] if test else sorted((present & allowed) - mentioned)
            mentioned.update(users)
            async with asyncio.timeout(30):
                message = await rest.create_message(int(event['channel_id']), components=part,
                    flags=hikari.MessageFlag.IS_COMPONENTS_V2, mentions_everyone=False,
                    role_mentions=False, user_mentions=users, nonce=store.nonce(key, index),
                    attachment=hikari.Bytes(footer, 'Gold_Footer.png'))
            identity = getattr(message, 'id', None)
            if not isinstance(identity, (int, str)) or not str(identity).isdigit() or int(identity) <= 0:
                raise RuntimeError('Discord did not confirm the message.')
            ids.append(str(identity))
            await store.progress(key, ids)
    except asyncio.CancelledError:
        await asyncio.shield(store.finish(key, 'uncertain', ids,
            detail='Delivery interrupted. Check the channel; this notice will not be sent again.'))
        raise
    except (hikari.BadRequestError, hikari.ForbiddenError, hikari.NotFoundError):
        return await store.finish(key, 'failed', ids, detail='Discord rejected the notice.')
    except Exception as error:
        if getattr(error, 'status', None) in (400, 401, 403, 404, 429):
            return await store.finish(key, 'failed', ids, detail='Discord rejected the notice.')
        return await store.finish(key, 'uncertain', ids,
            detail='Delivery was not confirmed. Check the channel; this notice will not be sent again.')
    return await store.finish(key, 'sent', ids)


async def send_test(store, rest, clan, channel_id, request_id, actor_id):
    context = await warning_context(store.db, WARRIORS_UNITED_GUILD_ID)
    event, rows = sample_notice(clan, **context)
    event.update(guild_id=WARRIORS_UNITED_GUILD_ID, channel_id=str(channel_id))
    return await send_notice(store, rest, event, rows, test=True, request_id=request_id, actor_id=actor_id)


class HTTPNoticeRest:
    """HTTP injection adapter; caller supplies the existing non-retrying Discord request."""
    def __init__(self, request):
        self.request = request
        self.footer = (Path(__file__).resolve().parents[1] / FOOTER).read_bytes()

    async def fetch_channel(self, channel_id):
        row = await self.request('GET', f'/channels/{int(channel_id)}')
        return SimpleNamespace(guild_id=row.get('guild_id', 0), type=row.get('type'))

    async def create_message(self, channel, **values):
        payload = {'components': [component.build()[0] for component in values['components']],
                   'flags': int(values['flags']), 'nonce': values['nonce'], 'enforce_nonce': True,
                   'allowed_mentions': {'parse': [], 'users': [str(user) for user in values['user_mentions']],
                                        'roles': [], 'replied_user': False},
                   'attachments': [{'id': 0, 'filename': 'Gold_Footer.png'}]}
        form = aiohttp.FormData()
        form.add_field('payload_json', json.dumps(payload), content_type='application/json')
        form.add_field('files[0]', self.footer, filename='Gold_Footer.png', content_type='image/png')
        row = await self.request('POST', f'/channels/{int(channel)}/messages', data=form, allow_redirects=False)
        identity = row.get('id')
        if not isinstance(identity, (str, int)) or not str(identity).isdigit() or int(identity) <= 0:
            raise RuntimeError('Discord did not confirm the message.')
        return SimpleNamespace(id=int(identity))


class NoticeRejected(RuntimeError):
    def __init__(self, status):
        super().__init__('Discord rejected the notice.')
        self.status = status


class NoticeUncertain(RuntimeError):
    pass


class BotNoticeRest(HTTPNoticeRest):
    """Feature-only single-attempt HTTP transport; GatewayBot retries are bypassed."""
    def __init__(self, token=None):
        self.token = os.getenv('DISCORD_TOKEN', '').strip() if token is None else token.strip()
        super().__init__(self._request_once)

    async def _request_once(self, method, path, **options):
        if not self.token:
            raise RuntimeError('Discord connection is unavailable.')
        if ((method == 'GET' and not re.fullmatch(r'/channels/[0-9]{15,22}', path)) or
                (method == 'POST' and not re.fullmatch(r'/channels/[0-9]{15,22}/messages', path)) or
                method not in ('GET', 'POST')):
            raise ValueError('Unsupported strike notice request.')
        options['allow_redirects'] = False
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as client:
                async with client.request(method, 'https://discord.com/api/v10' + path,
                        headers={'Authorization': 'Bot ' + self.token}, **options) as response:
                    if response.status in (400, 401, 403, 404, 429):
                        raise NoticeRejected(response.status)
                    if response.status not in (200, 201):
                        raise NoticeUncertain('Discord delivery was not confirmed.')
                    data = await response.json()
        except NoticeRejected:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise NoticeUncertain('Discord delivery was not confirmed.') from error
        if not isinstance(data, dict):
            raise NoticeUncertain('Discord response was not confirmed.')
        if method == 'POST' and str(data.get('channel_id')) != path.split('/')[2]:
            raise NoticeUncertain('Discord destination receipt was not confirmed.')
        return data


async def send_http_test(store, request, clan, channel_id, request_id, actor_id):
    """Authenticated HTTP calls this after permission, revision and destination checks."""
    return await send_test(store, HTTPNoticeRest(request), clan, channel_id, request_id, actor_id)
