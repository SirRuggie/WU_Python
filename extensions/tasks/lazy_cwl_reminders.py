"""Global Lazy CWL attack reminders, using the existing Discord transport."""

from utils.clan_directory import lazy_cwl_host_tag
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import coc
import hikari
import lightbulb
from pymongo.errors import OperationFailure

from extensions.tasks.war_reminders import send_occurrence
from utils import account_links, coc_maintenance, war_reminders as reminders
from utils.background import run_periodic, log_failure, cancel_and_wait
from utils import cwl_dashboard_state as dashboard
from utils.cwl_dashboard_state import read_lazy_hosting_clans
from utils.lazy_cwl_reminder_store import LazyCwlReminderStore, occurrence_key
from utils.mongo import MongoClient
from utils.war_reminder_health import settings_identity, timestamp

loader = lightbulb.Loader()
_log = logging.getLogger(__name__)
_task = None
SCAN_INTERVAL_SECONDS = 60
FETCH_CONCURRENCY = 4


MAINTENANCE_DETAIL = 'Clash maintenance. Times in this period are not sent later.'


def _validator_rejection(error):
    return isinstance(error, OperationFailure) and error.code == 121


def _saved_war(state):
    start, end = timestamp(state.get('war_start')), timestamp(state.get('war_end'))
    if start is None or end is None or end <= start:
        return None
    return {'start': start, 'end': end}


def _window_checks(prior, war, config, now, reason, pending, *, finished=None):
    """Keep one bounded observation for each configured window of this war."""
    if not war:
        return {}
    same_war = timestamp(prior.get('war_start')) == war['start']
    checks = dict(prior.get('miss_checks') or {}) if same_war else {}
    scheduled = dict(reminders.scheduled_events(war, config))
    checks = {event: row for event, row in checks.items()
              if event in scheduled and isinstance(row, dict)
              and timestamp(row.get('scheduled_at')) == scheduled[event]}
    for event, at in scheduled.items():
        observed = max(now, at)
        overlaps = (reason is not None and finished is not None and now <= finished
                    and now < at + timedelta(minutes=5) and finished >= at)
        if at <= now < at + timedelta(minutes=5) or overlaps:
            checks[event] = {'scheduled_at': at, 'checked_at': observed,
                             'reason': reason, 'pending': pending}
    return checks


async def _record_misses(store, tag, clan_name, config, prior, war, checks, now, *, host_eligible, eligibility_check):
    since = timestamp(prior.get('miss_tracking_since'))
    active_since = timestamp(prior.get('host_active_since'))
    updated = timestamp(config.get('updated_at'))
    if not host_eligible or not war or since is None or active_since is None or updated is None:
        return
    events = [(event, at) for event, at in reminders.scheduled_events(war, config)
              if at >= max(since, active_since, updated) and now >= at + timedelta(minutes=5)]
    if not events or not await eligibility_check():
        return
    for event, at in events:
        observed = checks.get(event) or {}
        checked_at = timestamp(observed.get('checked_at'))
        in_window = (timestamp(observed.get('scheduled_at')) == at and checked_at is not None
                     and at <= checked_at < at + timedelta(minutes=5))
        if in_window:
            if observed.get('pending') is False or observed.get('reason') is None:
                continue
            reason = observed['reason']
        else:
            if 'members' in war and not reminders.pending(war, 'remaining'):
                continue
            prior_checked = timestamp(prior.get('checked_at'))
            if (timestamp(prior.get('war_start')) != war['start']
                    or prior.get('war_pending') is not True
                    or prior_checked is None or prior_checked > at):
                continue
            reason = 'Not running'
        if not await store.delivered_or_claimed(occurrence_key(tag, war['start'], event)):
            await store.claim_missed(tag, config, war, event, at, reason, now, clan_name=clan_name)


async def scan_clan(db, client, bot, links, config, clan, *, host_reader=None, snapshot_error=False):
    store = LazyCwlReminderStore(db)
    tag = clan['tag']
    send_config = {**config, '_id': tag, 'audience': 'remaining'}
    prior = await store.get_status(tag) or {}
    war = _saved_war(prior)
    pending = prior.get('war_pending') if war else None
    reason = None
    detail = 'Waiting for an active CWL war'
    eligible = True
    cancelled = False
    rejected = False
    rollover_pending = False
    proof_unavailable = False
    stage = 'Clash'
    now = datetime.now(timezone.utc)
    prior_identity = (prior.get('member_season_id'), prior.get('member_cycle'))
    current_identity = (config['_member_season_id'], config['_member_cycle'])
    active_since = timestamp(prior.get('host_active_since'))
    if prior_identity != current_identity or prior.get('host_eligible') is not True:
        active_since = now
        war, pending = None, None

    async def hosts_now():
        if host_reader is None:
            return await read_lazy_hosting_clans(db)
        return await host_reader(db, cycle=config['_member_cycle'], season_id=config['_member_season_id'])

    async def still_current(*, for_send=True):
        nonlocal eligible, reason, detail, proof_unavailable
        if not await lazy_cwl_host_tag(db, tag):
            eligible = False
            detail = 'Awaiting in Family clans. No reminders are sent.'
            return False
        try:
            hosts = await hosts_now()
        except dashboard.DashboardDurabilityError:
            proof_unavailable = True
            reason = 'Dashboard data'
            return False
        if (hosts['season_id'] != config['_member_season_id']
                or hosts['cycle'] != config['_member_cycle']
                or tag not in {row['tag'] for row in hosts['clans']}
                or tag in await store.own_reminders_enabled([tag])):
            eligible = False
            return False
        fresh = await store.get_settings()
        if not fresh or not fresh.get('enabled') or settings_identity(
                fresh.get('updated_at'), fresh.get('version')) != settings_identity(
                config.get('updated_at'), config.get('version')):
            eligible = False
            return False
        if for_send and coc_maintenance.in_maintenance():
            reason = 'Maintenance'
            return False
        return True

    try:
        if not await lazy_cwl_host_tag(db, tag):
            eligible = False
            detail = 'Awaiting in Family clans. No reminders are sent.'
            return
        if tag in await store.own_reminders_enabled([tag]):
            eligible = False
            detail = 'Uses its own war reminders.'
            return
        if snapshot_error:
            reason, detail = 'Dashboard data', 'The current Lazy CWL host list could not be verified.'
            return False
        if coc_maintenance.in_maintenance():
            reason, detail = 'Maintenance', MAINTENANCE_DETAIL
            return False
        current = await client.get_current_war(tag)
        coc_maintenance.note_success()
        if coc_maintenance.in_maintenance():
            reason, detail = 'Maintenance', MAINTENANCE_DETAIL
            return False
        observed_cycle = getattr(getattr(current, 'league_group', None), 'season', None)
        if (isinstance(observed_cycle, str) and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', observed_cycle)
                and observed_cycle != config['_member_cycle']):
            eligible = False
            reason, detail = 'Dashboard data', 'The CWL war month does not match the current host list.'
            return False
        is_cwl = (current is not None and getattr(current, 'is_cwl', False) is True
                  and bool(getattr(current, 'war_tag', None)))
        fresh_war = reminders.snapshot(current, tag) if is_cwl else None
        if fresh_war is not None:
            if war is not None and war['start'] != fresh_war['start']:
                # A restart can first see the next battle day. Reconcile the
                # saved day before its identity and pending proof are replaced.
                rollover_pending = True
                await _record_misses(
                    store, tag, clan['name'], config, prior, war,
                    _window_checks(prior, war, config, now, None, pending),
                    datetime.now(timezone.utc), host_eligible=eligible,
                    eligibility_check=lambda: still_current(for_send=False),
                )
                if proof_unavailable:
                    return False
                rollover_pending = False
            war = fresh_war
            pending = bool(reminders.pending(war, 'remaining'))
            detail = 'Tracking battle day'
        elif war is not None and now < war['end']:
            # The saved identity remains proof for ended-window receipts. It
            # cannot supply a message roster for a fresh send.
            reason = 'Clash'
        events = reminders.due(fresh_war, send_config, datetime.now(timezone.utc))
        events = [event for event in events if not await store.delivered_or_claimed(
            occurrence_key(tag, fresh_war['start'], event))]
        if not events:
            return
        stage = 'Account links'
        members = reminders.pending(fresh_war, 'remaining')
        owners = await links.linked_owners([member['tag'] for member in members]) if members else {}
        stage = 'Channel'
        channel = await bot.rest.fetch_channel(int(config['channel_id']))
        if (int(getattr(channel, 'guild_id', 0)) != reminders.GUILD_ID
                or channel.type not in (hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS)):
            raise ValueError('Reminder channel is not a text channel in this server.')
        for event in events:
            scheduled_at = dict(reminders.scheduled_events(fresh_war, send_config))[event]
            await send_occurrence(
                store, bot, send_config, fresh_war, event, owners,
                key_function=occurrence_key, settings_check=still_current, clan_name=clan['name'],
                receipt_context={'scheduled_at': scheduled_at, 'war_start': fresh_war['start'],
                                 'war_end': fresh_war['end']},
            )
            if eligible and not await store.delivered_or_claimed(occurrence_key(tag, fresh_war['start'], event)):
                reason = reason or stage
    except asyncio.CancelledError:
        cancelled = True
        raise
    except coc.Maintenance:
        coc_maintenance.note_maintenance()
        reason, detail = 'Maintenance', MAINTENANCE_DETAIL
        return False
    except Exception as exc:
        if _validator_rejection(exc):
            rejected = True
            raise
        log_failure(_log, 'lazy-cwl-reminders.clan', exc)
        reason = stage
        detail = 'The bot could not check or send the reminders. Check the war log, account links and reminder channel.'
        return False
    finally:
        # Cancellation must not certify a completed check or start new writes.
        if not rollover_pending and not rejected and not cancelled and not asyncio.current_task().cancelling():
            finished = datetime.now(timezone.utc)
            checks = _window_checks(prior, war, config, now, reason, pending, finished=finished)
            await _record_misses(store, tag, clan['name'], config, prior, war, checks,
                                 finished, host_eligible=eligible and not snapshot_error,
                                 eligibility_check=lambda: still_current(for_send=False))
            await store.record_status(
                tag, settings_updated_at=config.get('updated_at'), settings_version=config.get('version'),
                checked_at=finished, error=reason, detail=detail,
                war_start=war['start'] if war else None, war_end=war['end'] if war else None,
                war_pending=pending, miss_checks=checks, host_eligible=eligible,
                host_active_since=active_since, member_season_id=current_identity[0],
                member_cycle=current_identity[1],
            )
            await store.initialize_miss_tracking(tag, finished)


async def loop(db, client, bot):
    store = LazyCwlReminderStore(db)
    indexes_ready = False
    semaphore = asyncio.Semaphore(FETCH_CONCURRENCY)
    snapshots = dashboard.LazyHostingSnapshotCache()
    last_hosts = None

    async def scan():
        nonlocal indexes_ready, last_hosts
        if not indexes_ready:
            await store.ensure_indexes()
            indexes_ready = True
        config = await store.get_settings()
        if not config or not config.get('enabled'):
            return True
        snapshot_error = False
        previous_hosts = last_hosts
        try:
            hosts = await snapshots.read(db)
            last_hosts = hosts
        except dashboard.DashboardDurabilityError:
            if last_hosts is None:
                raise
            hosts, snapshot_error = last_hosts, True
        config = {**config, '_member_season_id': hosts['season_id'], '_member_cycle': hosts['cycle']}
        if not snapshot_error and previous_hosts is not None:
            removed = {clan['tag'] for clan in previous_hosts['clans']} - {
                clan['tag'] for clan in hosts['clans']}
            for tag in removed:
                await store.record_status(
                    tag, settings_updated_at=config.get('updated_at'),
                    settings_version=config.get('version'), checked_at=datetime.now(timezone.utc),
                    error=None, detail='This clan is not in the current Lazy CWL host list.',
                    host_eligible=False, host_active_since=None,
                )

        async def run(clan):
            async with semaphore:
                try:
                    return await scan_clan(
                        db, client, bot, account_links, config, clan,
                        host_reader=snapshots.read, snapshot_error=snapshot_error,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if _validator_rejection(exc):
                        raise
                    log_failure(_log, 'lazy-cwl-reminders.state-update', exc)
                    return False
        tasks = []
        try:
            tasks = [asyncio.create_task(run(clan)) for clan in hosts['clans']]
            return all(result is not False for result in await asyncio.gather(*tasks))
        finally:
            await cancel_and_wait(tasks)

    await run_periodic('lazy-cwl-reminders', scan, SCAN_INTERVAL_SECONDS, logger=_log,
                       stop_on_error=_validator_rejection)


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
