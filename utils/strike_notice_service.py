"""Official-finalization handoff, independent of Discord transport and imports."""
from datetime import datetime, timezone

from utils.strike_store import utc, war_key


class StrikeNoticeService:
    def __init__(self, store, send):
        self.store, self.send = store, send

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
        event = {'guild_id': int(guild_id), 'war_key': war_key(war),
                 'clan_tag': war['clan_tag'], 'clan_name': war.get('clan_name'),
                 'opponent_name': war.get('opponent_name'), 'war_end': war['end_time'],
                 'channel_id': str(config['channel_id']), 'enabled_since': epoch,
                 'settings_version': config.get('version', 0), 'prepared_at': now}
        await tracking.prepare_notice(guild_id, war, {'event': event, 'rows': rows})

    async def deliver_snapshot(self, tracking, snapshot):
        if snapshot.get('status') != 'finalized' or snapshot.get('strike_notice_done'):
            return
        notice = snapshot.get('strike_notice')
        if not notice:
            return
        event = notice['event']
        config = await self.store.get_settings(event['clan_tag']) or {}
        eligible = (config.get('enabled') and config.get('channel_id') == event['channel_id'] and
                    config.get('enabled_since') and utc(config['enabled_since']) == utc(event['enabled_since']) and
                    snapshot.get('finalized_at') and utc(snapshot['finalized_at']) >= utc(event['enabled_since']))
        if not eligible:
            await self.store.record_check(event['clan_tag'], detail='Settings changed; the notice was skipped.')
            await tracking.notice_done(snapshot['_id'])
            return
        receipt = await self.send(self.store, event, notice['rows'])
        if receipt:
            await self.store.record_check(event['clan_tag'], detail=('Notice posted.' if receipt['state'] == 'sent'
                else 'Needs review'), error=None if receipt['state'] == 'sent' else 'Strike notice delivery needs review.')
            await tracking.notice_done(snapshot['_id'])

    async def after_finalized(self, tracking, guild_id, war):
        await self.deliver_snapshot(tracking, await tracking.snapshot(guild_id, war) or {})

    async def recover(self, tracking, guild_id, clan_tag):
        for snapshot in await tracking.pending_notices(guild_id, clan_tag):
            await self.deliver_snapshot(tracking, snapshot)
