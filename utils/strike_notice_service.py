"""Official-finalization handoff, independent of Discord transport and imports."""

from utils.clan_directory import is_active_clan
from datetime import datetime, timedelta, timezone
import asyncio
import logging

from utils.strike_store import utc, war_key, StrikeNoticeTotalsUnavailable, notice_instant


from utils.strike_retention_policy import RECORD_DAYS

NOTICE_RECOVERY_TIMEOUT = 10.0
NOTICE_RECOVERY_PASS_TIMEOUT = 5.0
NOTICE_RECOVERY_BATCH = 20
NOTICE_FINALIZATION_WINDOW = timedelta(hours=6)


class StrikeNoticeService:
    def __init__(self, store, send):
        self.store, self.send = store, send

    @staticmethod
    def _event(guild_id, war, config):
        return {'guild_id': int(guild_id), 'war_key': war_key(war),
                'clan_tag': war['clan_tag'], 'clan_name': war.get('clan_name'),
                'opponent_name': war.get('opponent_name'), 'war_end': war['end_time'],
                'channel_id': str(config.get('channel_id') or ''),
                'enabled_since': config.get('enabled_since'),
                'settings_version': config.get('version', 0),
                'prepared_at': datetime.now(timezone.utc)}

    @staticmethod
    def _finalized_late(war, finalized_at):
        ended = war.get('end_time')
        return (isinstance(ended, datetime) and isinstance(finalized_at, datetime) and
                utc(finalized_at) > utc(ended) + NOTICE_FINALIZATION_WINDOW)

    async def _skip_late(self, tracking, snapshot):
        notice = snapshot.get('strike_notice') or {}
        event = notice.get('event') or self._event(snapshot['guild_id'], snapshot['war'], {})
        receipt = await self.store.skip(event, detail='Finalized late')
        if receipt is None:
            return
        if receipt['state'] == 'skipped':
            await self.store.record_check(event['clan_tag'], detail='Finalized late')
            await self.store.clear_delivery_problem(event['clan_tag'],
                self.store.key(event['guild_id'], event['war_key']))
        # A permanent claim or an uncertain delivery wins the event identity.
        # Retain that receipt for review instead of reclassifying a possible POST.
        await tracking.notice_done(snapshot['_id'])

    async def prepare(self, tracking, strikes, guild_id, war):
        if not is_active_clan(await self.store.clan(war['clan_tag'])):
            return
        if self._finalized_late(war, datetime.now(timezone.utc)):
            return
        config = await self.store.get_settings(war['clan_tag']) or {}
        now = datetime.now(timezone.utc)
        epoch = config.get('enabled_since')
        if not config.get('enabled') or not config.get('channel_id') or not epoch or utc(epoch) > now:
            await self.store.record_check(war['clan_tag'], detail='Strike notices are off.')
            return
        rows = await strikes.official_strike_cohort(guild_id, war)
        if not rows:
            await self.store.record_check(war['clan_tag'], detail='No new strikes to post.')
            return
        await tracking.prepare_notice(guild_id, war, {'event': self._event(guild_id, war, config), 'rows': rows})

    async def _review(self, tracking, snapshot, config, rows, detail):
        event = self._event(snapshot['guild_id'], snapshot['war'], config)
        rows = [{key: value for key, value in row.items() if key != 'active_strikes'} for row in rows]
        await self.store.needs_review(event, rows, detail)
        await self.store.record_check(event['clan_tag'], error=detail, detail='Needs review')
        await tracking.notice_done(snapshot['_id'])
        await self.store.clear_delivery_problem(event['clan_tag'], self.store.key(event['guild_id'], event['war_key']))

    async def _recovery_settings(self, tracking, snapshot):
        """Skip ineligible clans before reconstructing a notice or its totals."""
        war, finalized = snapshot['war'], snapshot.get('finalized_at')
        config = await self.store.get_settings(war['clan_tag']) or {}
        epoch = config.get('enabled_since')
        if (not config.get('enabled') or not config.get('channel_id') or
                not isinstance(epoch, datetime) or
                (isinstance(finalized, datetime) and notice_instant(epoch) > notice_instant(finalized))):
            await self.store.record_check(war['clan_tag'], detail='Strike notices are off.')
            await tracking.notice_done(snapshot['_id'])
            await self.store.clear_delivery_problem(war['clan_tag'],
                self.store.key(snapshot['guild_id'], war_key(war)))
            return None
        return config

    async def _recover_prepare(self, tracking, strikes, snapshot, *, config=None):
        """Reconstruct only an enrolled event, with proven settings and honest totals."""
        if config is None:
            config = await self._recovery_settings(tracking, snapshot)
        if config is None or strikes is None:
            return
        war, finalized = snapshot['war'], snapshot.get('finalized_at')
        confirmed_final = snapshot.get('finalization_confirmed_at')
        if (not isinstance(finalized, datetime) or not isinstance(confirmed_final, datetime)
                or notice_instant(confirmed_final) <= notice_instant(finalized)):
            await self._review(tracking, snapshot, {}, [], 'Finalization time is unavailable; check the channel.')
            return
        try:
            rows = await strikes.official_strike_cohort(snapshot['guild_id'], war, as_of=finalized, through=confirmed_final)
        except StrikeNoticeTotalsUnavailable:
            rows = await strikes.official_strike_cohort(snapshot['guild_id'], war, include_totals=False)
            await self._review(tracking, snapshot, {}, rows,
                'Original active strike totals could not be established. Check before posting manually.')
            return
        if not rows:
            ended = war.get('end_time')
            if (not isinstance(ended, datetime) or
                    utc(ended) + timedelta(days=RECORD_DAYS) <= datetime.now(timezone.utc)):
                await self._review(tracking, snapshot, {}, [],
                    'The original strike cohort is outside retained history. Check before posting manually.')
                return
            await self.store.record_check(war['clan_tag'], detail='No new strikes to post.')
            await tracking.notice_done(snapshot['_id'])
            await self.store.clear_delivery_problem(war['clan_tag'], self.store.key(snapshot['guild_id'], war_key(war)))
            return
        epoch, confirmed = config.get('enabled_since'), config.get('confirmed_at')
        if (not isinstance(epoch, datetime) or not isinstance(confirmed, datetime) or
                notice_instant(confirmed) >= notice_instant(finalized)):
            await self._review(tracking, snapshot, config, rows,
                'Settings effective at finalization could not be established. Check before posting manually.')
            return
        await tracking.prepare_notice(snapshot['guild_id'], war,
            {'event': self._event(snapshot['guild_id'], war, config), 'rows': rows}, finalized=True, confirmed=True)

    async def deliver_snapshot(self, tracking, snapshot, *, strikes=None):
        if (snapshot.get('status') != 'finalized' or snapshot.get('strike_notice_done') or
                not snapshot.get('strike_notice_enrolled')):
            return
        if not is_active_clan(await self.store.clan(snapshot['war']['clan_tag'])):
            return
        if self._finalized_late(snapshot['war'], snapshot.get('finalized_at')):
            await self._skip_late(tracking, snapshot)
            return
        if not snapshot.get('strike_notice'):
            config = await self._recovery_settings(tracking, snapshot)
            if config is None:
                return
            await self._recover_prepare(tracking, strikes, snapshot, config=config)
            snapshot = await tracking.snapshot(snapshot['guild_id'], snapshot['war']) or {}
            if snapshot.get('strike_notice_done'):
                return
        notice = snapshot.get('strike_notice')
        if not notice:
            return
        event = notice['event']
        config = await self.store.get_settings(event['clan_tag']) or {}
        if (not isinstance(event.get('enabled_since'), datetime) or
                not isinstance(snapshot.get('finalized_at'), datetime) or
                (config.get('enabled') and not isinstance(config.get('enabled_since'), datetime))):
            await self._review(tracking, snapshot, config, notice['rows'],
                'Notice eligibility timestamps are unavailable. Check before posting manually.')
            return
        if notice_instant(event['enabled_since']) >= notice_instant(snapshot['finalized_at']):
            await self._review(tracking, snapshot, config, notice['rows'],
                'Enable timing overlaps finalization at database precision. Check before posting manually.')
            return
        changed = (config.get('version', 0) != event.get('settings_version') or
                   config.get('channel_id') != event['channel_id'] or not config.get('enabled') or
                   config.get('enabled_since') != event.get('enabled_since'))
        final_upper, config_confirmed = snapshot.get('finalization_confirmed_at'), config.get('confirmed_at')
        if changed and (not isinstance(final_upper, datetime) or not isinstance(config_confirmed, datetime) or
                notice_instant(snapshot['finalized_at']) <= notice_instant(config_confirmed) <= notice_instant(final_upper)):
            await self._review(tracking, snapshot, config, notice['rows'],
                'Settings changed during finalization. Check before posting manually.')
            return
        eligible = (config.get('enabled') and config.get('channel_id') == event['channel_id'] and
                    config.get('version', 0) == event.get('settings_version') and
                    config.get('enabled_since') and utc(config['enabled_since']) == utc(event['enabled_since']) and
                    snapshot.get('finalized_at') and notice_instant(snapshot['finalized_at']) > notice_instant(event['enabled_since']))
        if not eligible:
            await self.store.record_check(event['clan_tag'], detail='Settings changed; the notice was skipped.')
            await tracking.notice_done(snapshot['_id'])
            await self.store.clear_delivery_problem(event['clan_tag'], self.store.key(event['guild_id'], event['war_key']))
            return
        if not snapshot.get('strike_notice_confirmed'):
            if strikes is None:
                return
            if not isinstance(final_upper, datetime):
                await self._review(tracking, snapshot, config,
                    [{key: value for key, value in row.items() if key != 'active_strikes'} for row in notice['rows']],
                    'Finalization timing could not be established. Check before posting manually.')
                return
            try:
                rows = await strikes.official_strike_cohort(snapshot['guild_id'], snapshot['war'],
                    as_of=snapshot['finalized_at'], through=final_upper)
            except StrikeNoticeTotalsUnavailable:
                await self._review(tracking, snapshot, config,
                    [{key: value for key, value in row.items() if key != 'active_strikes'} for row in notice['rows']],
                    'Original active strike totals could not be established. Check before posting manually.')
                return
            if {row['player_tag'] for row in rows} != {row['player_tag'] for row in notice['rows']}:
                await self._review(tracking, snapshot, config, [],
                    'The original struck-account set could not be established. Check before posting manually.')
                return
            await tracking.confirm_notice(snapshot['guild_id'], snapshot['war'], {'event': event, 'rows': rows})
            snapshot = await tracking.snapshot(snapshot['guild_id'], snapshot['war']) or {}
            if snapshot.get('strike_notice_done') or not snapshot.get('strike_notice_confirmed'):
                return
            notice = snapshot['strike_notice']
        receipt = await self.send(self.store, event, notice['rows'])
        if receipt:
            await self.store.record_check(event['clan_tag'], detail=('Notice posted.' if receipt['state'] == 'sent'
                else 'Needs review'), error=None if receipt['state'] == 'sent' else 'Strike notice delivery needs review.')
            await tracking.notice_done(snapshot['_id'])

    async def after_finalized(self, tracking, guild_id, war, *, strikes=None):
        await self.deliver_snapshot(tracking, await tracking.snapshot(guild_id, war) or {}, strikes=strikes)

    async def recover(self, tracking, guild_id, clan_tag, *, strikes=None):
        if not is_active_clan(await self.store.clan(clan_tag)):
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + NOTICE_RECOVERY_PASS_TIMEOUT
        try:
            async with asyncio.timeout(NOTICE_RECOVERY_PASS_TIMEOUT):
                after_key = await self.store.get_recovery_cursor(clan_tag)
                page = await tracking.pending_notices(guild_id, clan_tag,
                    after_key=after_key, limit=NOTICE_RECOVERY_BATCH)
        except asyncio.CancelledError:
            raise
        except Exception:
            try:
                async with asyncio.timeout(1):
                    await self.store.record_delivery_problem(clan_tag, 'recovery', attempt_unknown=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice recovery status unavailable')
            return
        for snapshot in page:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            try:
                async with asyncio.timeout(min(NOTICE_RECOVERY_TIMEOUT, remaining)):
                    await self.deliver_snapshot(tracking, snapshot, strikes=strikes)
            except asyncio.CancelledError:
                raise
            except Exception:
                try:
                    async with asyncio.timeout(1):
                        await self.store.record_delivery_problem(clan_tag,
                            self.store.key(guild_id, snapshot.get('war_key') or str(snapshot['_id'])),
                            attempt_unknown=True)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logging.getLogger(__name__).warning('Strike notice problem status unavailable')
            # Advance even after a failure. A bounded later scan continues beyond
            # the poison entry; cancellation leaves its existing claim untouched.
            last = snapshot['_id']
            if not isinstance(last, str) or len(last) > 400:
                return
            try:
                async with asyncio.timeout(1):
                    await self.store.set_recovery_cursor(clan_tag, last)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice recovery cursor unavailable')
                return
        if len(page) < NOTICE_RECOVERY_BATCH:
            try:
                async with asyncio.timeout(1):
                    await self.store.set_recovery_cursor(clan_tag, None)
                    await self.store.clear_delivery_problem(clan_tag, 'recovery')
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).warning('Strike notice recovery cursor unavailable')
