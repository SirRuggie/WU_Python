"""Plain-text DM transport. Each mutating REST operation is attempted once."""
import asyncio
import json
from pathlib import Path

import aiohttp
import hikari

from extensions.strike_notice_delivery import NoticeUncertain
from utils.strike_notices import FOOTER, MY_STRIKES_URL


class DMRejected(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def refusal(error, *, membership=False):
    status = getattr(error, 'status', getattr(error, 'status_code', None))
    if isinstance(error, hikari.NotFoundError) or status == 404:
        return 'left_server' if membership else None
    if getattr(error, 'code', None) == 50007:
        return 'dms_closed'
    if isinstance(error, hikari.ForbiddenError) or status == 403:
        return 'failed' if membership else 'dms_closed'
    if status in (400, 401, 429):
        return 'failed'
    return None


class HTTPStrikeDMRest:
    """Injection adapter for the dashboard's existing non-retrying REST request."""
    def __init__(self, request):
        self.request = request

    async def send(self, guild_id, member_id, content):
        membership = True
        try:
            async with asyncio.timeout(30):
                await self.request('GET', f'/guilds/{int(guild_id)}/members/{int(member_id)}', allow_redirects=False)
                membership = False
                channel = await self.request('POST', '/users/@me/channels', json={'recipient_id': str(member_id)}, allow_redirects=False)
                channel_id = str(channel.get('id', ''))
                if not channel_id.isdigit():
                    raise NoticeUncertain('DM destination was not confirmed.')
                form = aiohttp.FormData()
                form.add_field('payload_json', json.dumps({'content': content,
                    'allowed_mentions': {'parse': [], 'users': [], 'roles': [], 'replied_user': False},
                    'components': [{'type': 1, 'components': [{'type': 2, 'style': 5,
                        'label': 'My strikes', 'url': MY_STRIKES_URL}]}],
                    'attachments': [{'id': 0, 'filename': 'Gold_Footer.png'}]}), content_type='application/json')
                footer = (Path(__file__).resolve().parents[1] / FOOTER).read_bytes()
                form.add_field('files[0]', footer, filename='Gold_Footer.png', content_type='image/png')
                message = await self.request('POST', f'/channels/{channel_id}/messages', data=form, allow_redirects=False)
                if not str(message.get('id', '')).isdigit() or str(message.get('channel_id')) != channel_id:
                    raise NoticeUncertain('DM receipt was not confirmed.')
                return message['id']
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = refusal(error, membership=membership)
            if reason:
                raise DMRejected(reason) from error
            raise


class BotStrikeDMRest:
    """Owned Hikari REST lifecycle with no ambiguous request retries.

    Local SDK _request only repeats explicit 429 refusals with this configuration:
    max_retries=0 disables timeout/connection/5xx replay, redirects are disabled,
    and a plain token string prevents TokenStrategy reauthentication replay.
    """
    def __init__(self, *, token=None, app_factory=None):
        import os
        self.token = os.getenv('DISCORD_TOKEN', '').strip() if token is None else str(token).strip()
        self.app_factory = app_factory or hikari.impl.RESTApp

    async def send(self, guild_id, member_id, content):
        if not self.token:
            raise RuntimeError('Discord connection is unavailable.')
        settings = hikari.impl.HTTPSettings(max_redirects=None,
            timeouts=hikari.impl.HTTPTimeoutSettings(total=15))
        app = self.app_factory(max_retries=0, max_rate_limit=15, http_settings=settings)
        started, membership = False, True
        try:
            async with asyncio.timeout(30):
                await app.start()
                started = True
                async with app.acquire(self.token, token_type=hikari.TokenType.BOT) as rest:
                    await rest.fetch_member(int(guild_id), int(member_id))
                    membership = False
                    channel = await rest.create_dm_channel(int(member_id))
                    footer = (Path(__file__).resolve().parents[1] / FOOTER).read_bytes()
                    row = hikari.impl.MessageActionRowBuilder()
                    row.add_link_button(MY_STRIKES_URL, label='My strikes')
                    message = await rest.create_message(channel.id, content=content, components=[row],
                        attachment=hikari.Bytes(footer, 'Gold_Footer.png'), mentions_everyone=False,
                        role_mentions=False, user_mentions=False)
                    identity = getattr(message, 'id', None)
                    if (not isinstance(identity, (str, int)) or not str(identity).isdigit() or int(identity) <= 0 or
                            str(getattr(message, 'channel_id', '')) != str(channel.id)):
                        raise NoticeUncertain('DM receipt was not confirmed.')
                    return identity
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = refusal(error, membership=membership)
            if reason:
                raise DMRejected(reason) from error
            raise
        finally:
            if started:
                # Always release the shared bucket task and HTTP session, even
                # when cancellation arrives after a possible accepted message.
                await asyncio.shield(app.close())
