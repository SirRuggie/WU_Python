"""Queued Discord transport for observations from the existing activity poll."""
import asyncio
import heapq
import itertools
import logging
import time
from dataclasses import replace

import hikari

from utils import constants
from utils.account_links import linked_owner_sets
from utils.background import run_periodic

log = logging.getLogger(__name__)
RETRY_SECONDS = 300
REQUEST_TIMEOUT = 30


class UpgradeAlertWorker:
    def __init__(self, mongo, client, rest, *, domain=None, owners=linked_owner_sets,
                 clock=time.monotonic):
        if domain is None:
            from utils import th_upgrade_alerts as domain
        self.domain = domain
        self.store = domain.ThUpgradeAlertStore(mongo)
        self.client = client
        self.rest = rest
        self.owners = owners
        self.clock = clock
        self.queue = []
        self.pending = set()
        self.sequence = itertools.count()
        self.warned_clans = set()

    def warn_channel(self, event):
        if event.clan_tag not in self.warned_clans:
            self.warned_clans.add(event.clan_tag)
            log.warning('Town Hall upgrade alert destination unavailable')

    def enqueue(self, event):
        """Called synchronously by polling, without waiting for Discord or links."""
        key = self.store.key(event)
        if key in self.pending:
            return
        if (not isinstance(event.channel_id, int) or isinstance(event.channel_id, bool)
                or event.channel_id <= 0):
            self.warn_channel(event)
            return
        event = replace(event, channel_id=int(event.channel_id))
        self.pending.add(key)
        heapq.heappush(self.queue, (self.clock(), next(self.sequence), event, 0))

    async def ping(self, event):
        owners = await self.owners([event.player_tag])
        candidates = owners.get(event.player_tag, set())
        reason = 'multiple_owners' if len(candidates) > 1 else 'no_link'
        if len(candidates) == 1:
            owner = next(iter(candidates))
            try:
                member = await self.rest.fetch_member(constants.WARRIORS_UNITED_GUILD_ID, int(owner))
            except hikari.NotFoundError:
                reason = 'owner_not_in_server'
            else:
                if (int(member.id) != int(owner)
                        or int(getattr(member, 'guild_id', constants.WARRIORS_UNITED_GUILD_ID))
                        != constants.WARRIORS_UNITED_GUILD_ID):
                    raise ValueError('Member identity mismatch')
                return f'<@{int(owner)}>', 'user', [int(owner)], False, None
        role = constants.FWA_REP_ROLE_ID
        return f'<@&{role}>', 'rep_role', False, [role], reason

    async def deliver(self, event, attempt):
        try:
            if not await self.store.active_fwa_clan(event.clan_tag) or not await self.store.event_enabled(event):
                return True
        except Exception:
            log.warning('Town Hall alert settings unavailable')
            return True
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                ping, kind, users, roles, reason = await self.ping(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            if attempt == 0:
                heapq.heappush(self.queue, (self.clock() + RETRY_SECONDS,
                    next(self.sequence), event, 1))
                return False
            role = constants.FWA_REP_ROLE_ID
            ping, kind, users, roles = f'<@&{role}>', 'rep_role', False, [role]
            reason = 'lookup_failed'

        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                channel = await self.rest.fetch_channel(event.channel_id)
            if (int(getattr(channel, 'guild_id', 0)) != constants.WARRIORS_UNITED_GUILD_ID
                    or int(getattr(channel, 'id', 0)) != event.channel_id
                    or getattr(channel, 'type', None) not in (
                        hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS,
                        hikari.ChannelType.GUILD_PUBLIC_THREAD, hikari.ChannelType.GUILD_PRIVATE_THREAD,
                        hikari.ChannelType.GUILD_NEWS_THREAD)):
                self.warn_channel(event)
                return True
            percent = self.domain.remaining_upgrades(event.player, self.client, event.town_hall)
            components = self.domain.build_alert(event, ping=ping, remaining_percent=percent,
                base=self.domain.upgrade_base(event.town_hall), ping_reason=reason)
            if not await self.store.event_enabled(event) or not await self.store.active_fwa_clan(event.clan_tag):
                return True
            if not await self.store.claim(event, event.channel_id, kind, ping_reason=reason):
                return True
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning('Town Hall upgrade alert preparation failed')
            return True

        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                enabled = await self.store.event_enabled(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.store.mark_suppressed(event)
            log.warning('Town Hall alert settings unavailable before send')
            return True
        if not enabled:
            await self.store.mark_suppressed(event)
            return True

        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                message = await self.rest.create_message(channel=event.channel_id,
                    components=components, nonce=self.store.nonce(event),
                    user_mentions=users, role_mentions=roles, mentions_everyone=False)
        except asyncio.CancelledError:
            raise
        except (hikari.BadRequestError, hikari.ForbiddenError, hikari.NotFoundError):
            await self.store.mark_failed(event)
            log.warning('Town Hall upgrade alert rejected')
        except Exception:
            # Discord may have accepted the message. Keep the durable claim.
            log.warning('Town Hall upgrade alert delivery uncertain')
        else:
            await self.store.mark_sent(event, int(message.id))
        return True

    async def tick(self):
        while self.queue and self.queue[0][0] <= self.clock():
            _, _, event, attempt = heapq.heappop(self.queue)
            complete = True
            try:
                complete = await self.deliver(event, attempt)
            finally:
                if complete:
                    self.pending.discard(self.store.key(event))

    async def run(self):
        await run_periodic('th-upgrade-alerts', self.tick, 1, logger=log)
