"""Official-finalization handoff, independent of Discord transport and imports."""
from datetime import datetime, timezone

from utils.strike_store import utc, war_key, StrikeNoticeTotalsUnavailable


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

    async def prepare(self, tracking, strikes, guild_id, war):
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

    async def _recover_prepare(self, tracking, strikes, snapshot):
        """Reconstruct only an enrolled event, with proven settings and honest totals."""
        war, finalized = snapshot['war'], snapshot.get('finalized_at')
        confirmed_final = snapshot.get('finalization_confirmed_at')
        if (not isinstance(finalized, datetime) or not isinstance(confirmed_final, datetime)
                or utc(confirmed_final) < utc(finalized)):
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
            await self.store.record_check(war['clan_tag'], detail='No new strikes to post.')
            await tracking.notice_done(snapshot['_id'])
            return
        config = await self.store.get_settings(war['clan_tag']) or {}
        epoch = config.get('enabled_since')
        if (not config.get('enabled') or not config.get('channel_id') or
                (isinstance(epoch, datetime) and utc(epoch) > utc(confirmed_final))):
            await self.store.record_check(war['clan_tag'], detail='Not enabled for this finalization; notice skipped.')
            await tracking.notice_done(snapshot['_id'])
            return
        confirmed = config.get('confirmed_at')
        if (not isinstance(epoch, datetime) or not isinstance(confirmed, datetime) or
                utc(confirmed) > utc(finalized)):
            await self._review(tracking, snapshot, config, rows,
                'Settings effective at finalization could not be established. Check before posting manually.')
            return
        await tracking.prepare_notice(snapshot['guild_id'], war,
            {'event': self._event(snapshot['guild_id'], war, config), 'rows': rows}, finalized=True, confirmed=True)

    async def deliver_snapshot(self, tracking, snapshot, *, strikes=None):
        if (snapshot.get('status') != 'finalized' or snapshot.get('strike_notice_done') or
                not snapshot.get('strike_notice_enrolled')):
            return
        if not snapshot.get('strike_notice'):
            if strikes is None:
                return
            await self._recover_prepare(tracking, strikes, snapshot)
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
        changed = (config.get('version', 0) != event.get('settings_version') or
                   config.get('channel_id') != event['channel_id'] or not config.get('enabled') or
                   config.get('enabled_since') != event.get('enabled_since'))
        final_upper, config_confirmed = snapshot.get('finalization_confirmed_at'), config.get('confirmed_at')
        if changed and (not isinstance(final_upper, datetime) or not isinstance(config_confirmed, datetime) or
                utc(snapshot['finalized_at']) < utc(config_confirmed) <= utc(final_upper)):
            await self._review(tracking, snapshot, config, notice['rows'],
                'Settings changed during finalization. Check before posting manually.')
            return
        eligible = (config.get('enabled') and config.get('channel_id') == event['channel_id'] and
                    config.get('version', 0) == event.get('settings_version') and
                    config.get('enabled_since') and utc(config['enabled_since']) == utc(event['enabled_since']) and
                    snapshot.get('finalized_at') and utc(snapshot['finalized_at']) >= utc(event['enabled_since']))
        if not eligible:
            await self.store.record_check(event['clan_tag'], detail='Settings changed; the notice was skipped.')
            await tracking.notice_done(snapshot['_id'])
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
        for snapshot in await tracking.pending_notices(guild_id, clan_tag):
            await self.deliver_snapshot(tracking, snapshot, strikes=strikes)
