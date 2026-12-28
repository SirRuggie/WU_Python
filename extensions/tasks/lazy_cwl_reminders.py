"""Global Lazy CWL attack reminders, using the existing Discord transport."""

from utils.clan_directory import lazy_cwl_host_tag
import asyncio
import logging
from datetime import datetime, timezone

import coc
import hikari
import lightbulb

from extensions.tasks.war_reminders import send_occurrence
from utils import account_links, coc_maintenance, war_reminders as reminders
from utils.background import run_periodic, log_failure, cancel_and_wait
from utils.cwl_dashboard_state import read_lazy_hosting_clans
from utils.lazy_cwl_reminder_store import LazyCwlReminderStore, occurrence_key
from utils.mongo import MongoClient
from utils.war_reminder_health import settings_identity

loader = lightbulb.Loader()
_log = logging.getLogger(__name__)
_task = None
SCAN_INTERVAL_SECONDS = 60
FETCH_CONCURRENCY = 4


async def scan_clan(db, client, bot, links, config, clan):
    store = LazyCwlReminderStore(db)
    tag = clan['tag']
    send_config = {**config, '_id': tag, 'audience': 'remaining'}

    async def record(**values):
        return await store.record_status(
            tag, settings_updated_at=config.get('updated_at'),
            settings_version=config.get('version'), checked_at=datetime.now(timezone.utc), **values)

    async def still_current():
        if not await lazy_cwl_host_tag(db, tag):
            await record(error=None, detail='Awaiting in Family clans. No reminders are sent.',
                         war_end=None, war_start=None)
            return False
        hosts = await read_lazy_hosting_clans(db)
        if (hosts['season_id'] != config['_member_season_id']
                or hosts['cycle'] != config['_member_cycle']
                or tag not in {row['tag'] for row in hosts['clans']}
                or tag in await store.own_reminders_enabled([tag])):
            return False
        fresh = await store.get_settings()
        return bool(fresh and fresh.get('enabled') and not coc_maintenance.in_maintenance()
                    and settings_identity(fresh.get('updated_at'), fresh.get('version'))
                    == settings_identity(config.get('updated_at'), config.get('version')))

    try:
        if not await lazy_cwl_host_tag(db, tag):
            await record(error=None, detail='Awaiting in Family clans. No reminders are sent.',
                         war_end=None, war_start=None)
            return
        if tag in await store.own_reminders_enabled([tag]):
            await record(error=None, detail='Uses its own war reminders.', war_end=None, war_start=None)
            return
        if coc_maintenance.in_maintenance():
            await record(error='Maintenance', detail='Clash maintenance. Reminders continue when it ends.')
            return
        current = await client.get_current_war(tag)
        coc_maintenance.note_success()
        if coc_maintenance.in_maintenance():
            await record(error='Maintenance', detail='Clash maintenance. Reminders continue when it ends.')
            return
        is_cwl = (current is not None and getattr(current, 'is_cwl', False) is True
                  and bool(getattr(current, 'war_tag', None)))
        war = reminders.snapshot(current, tag) if is_cwl else None
        await record(error=None, detail='Tracking battle day' if war else 'Waiting for an active CWL war',
                     war_start=war['start'] if war else None, war_end=war['end'] if war else None)
        events = [event for event in reminders.due(war, send_config, datetime.now(timezone.utc))
                  if not await store.delivered_or_claimed(occurrence_key(tag, war['start'], event))]
        if not events:
            return
        members = reminders.pending(war, 'remaining')
        owners = await links.linked_owners([member['tag'] for member in members]) if members else {}
        channel = await bot.rest.fetch_channel(int(config['channel_id']))
        if (int(getattr(channel, 'guild_id', 0)) != reminders.GUILD_ID
                or channel.type not in (hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS)):
            raise ValueError('Reminder channel is not a text channel in this server.')
        # Catch-up after maintenance is deliberately skipped. due() bounds all
        # sends to the ordinary five-minute window and receipts survive restart.
        for event in events:
            await send_occurrence(store, bot, send_config, war, event, owners,
                                  key_function=occurrence_key, settings_check=still_current, clan_name=clan['name'])
    except asyncio.CancelledError:
        raise
    except coc.Maintenance:
        coc_maintenance.note_maintenance()
        await record(error='Maintenance', detail='Clash maintenance. Reminders continue when it ends.')
        return False
    except Exception as exc:
        log_failure(_log, 'lazy-cwl-reminders.clan', exc)
        await record(error=type(exc).__name__, detail='The bot could not check or send the reminders. Check the war log, account links and reminder channel.')
        return False


async def loop(db, client, bot):
    store = LazyCwlReminderStore(db)
    indexes_ready = False
    semaphore = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def scan():
        nonlocal indexes_ready
        if not indexes_ready:
            await store.ensure_indexes()
            indexes_ready = True
        config = await store.get_settings()
        if not config or not config.get('enabled'):
            return True
        hosts = await read_lazy_hosting_clans(db)
        config = {**config, '_member_season_id': hosts['season_id'], '_member_cycle': hosts['cycle']}

        async def run(clan):
            async with semaphore:
                try:
                    return await scan_clan(db, client, bot, account_links, config, clan)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log_failure(_log, 'lazy-cwl-reminders.state-update', exc)
                    return False
        tasks = []
        try:
            tasks = [asyncio.create_task(run(clan)) for clan in hosts['clans']]
            return all(result is not False for result in await asyncio.gather(*tasks))
        finally:
            await cancel_and_wait(tasks)

    await run_periodic('lazy-cwl-reminders', scan, SCAN_INTERVAL_SECONDS, logger=_log)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def start(event: hikari.StartedEvent, mongo: MongoClient = lightbulb.di.INJECTED,
                coc_client: coc.Client = lightbulb.di.INJECTED,
                bot: hikari.GatewayBot = lightbulb.di.INJECTED):
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(loop(mongo, coc_client, bot), name='lazy-cwl-reminders')


@loader.listener(hikari.StoppingEvent)
async def stop(event: hikari.StoppingEvent):
    if _task:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
