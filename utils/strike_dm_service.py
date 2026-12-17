"""Post-commit durable DM outbox, independent of clan notices and imports."""
import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone

from utils import recruit_links
from utils.strike_store import IMPORT_CAPTURE_SOURCES, STRIKE_LIMIT, StrikeService, utc, war_key
from utils.strike_warning import warning_context
from utils.strike_dms import render_dm, sample_dm


class StrikeDMService:
    def __init__(self, store, rest, *, link_resolver=None):
        self.store, self.rest = store, rest
        self.link_resolver = link_resolver or recruit_links.resolve_players

    @staticmethod
    def eligible(row):
        return (row.get('kind') == 'strike' and row.get('source') in ('war', 'manual') and
                row.get('capture_source') not in IMPORT_CAPTURE_SOURCES and 'import_id' not in row and
                row.get('link_status') not in ('disputed', 'unknown', 'pending') and
                not row.get('notice_owner_suppressed'))

    async def _warnings(self, guild_id):
        try:
            return await warning_context(self.store.db, guild_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Help-desk metadata is optional. Preserve the authoritative saved
            # strike limit even when the ticket panel cannot be read.
            config = (await StrikeService(self.store.db).settings(guild_id)
                      if getattr(self.store.db, 'strike_settings', None) is not None else {})
            return {'strike_limit': config.get('strike_limit', STRIKE_LIMIT), 'help_desk_channel_id': None}

    async def _context(self, guild_id, clan_tag):
        clan = None
        if clan_tag:
            try:
                clan = await self.store.db.clans.find_one({'tag': clan_tag})
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
        return {**await self._warnings(guild_id), 'clan_tag': clan_tag,
                'clan_name': (clan or {}).get('name')}

    @staticmethod
    def member(row):
        value = row.get('member_id')
        if isinstance(value, bool) or not str(value or '').isascii() or not str(value or '').isdigit() or int(value) <= 0:
            return None
        return int(value)

    async def _enqueue(self, guild_id, event_key, event, rows, config):
        current = await self.store.get_settings(guild_id)
        if not current['enabled'] or current['revision'] != config['revision']:
            return None
        member = self.member(rows[0])
        identity = member or 'unlinked:' + rows[0]['player_tag']
        envelope = {'event': event, 'settings_revision': config['revision'],
                    'member_id': member}
        return await self.store.enqueue(guild_id, identity, event_key, rows, envelope)

    async def _attempt(self, receipt):
        key, guild_id = receipt['_id'], receipt['guild_id']
        if receipt['state'] != 'queued':
            return await self.store.existing(key)
        envelope = receipt['envelope']
        config = await self.store.get_settings(guild_id)
        if not config['enabled'] or config['revision'] != envelope['settings_revision']:
            return await self.store.discard_queued(key)
        member_id = envelope['member_id']
        rows, omitted = [], []
        now = datetime.now(timezone.utc)
        current_rows = await self.store.db.strike_records.find({'guild_id': guild_id,
            '_id': {'$in': receipt['strike_ids']}}).to_list(length=None)
        current_by_id = {str(row['_id']): row for row in current_rows}
        for saved in receipt['rows']:
            current = current_by_id.get(str(saved['_id']))
            active = (current and self.eligible(current) and not current.get('revoked_at') and
                      isinstance(current.get('expires_at'), datetime) and utc(current['expires_at']) > now and
                      current.get('player_tag') == saved['player_tag'] and
                      current.get('source') == saved.get('source') and self.member(current) == member_id)
            if active:
                rows.append(saved)
            else:
                omitted.append(str(saved['_id']))
        if rows and member_id:
            # Resolve the committed account cohort in one public provider call.
            # A transfer can suppress a delivery, never redirect it to a new user.
            try:
                links = await self.link_resolver([row['player_tag'] for row in rows])
            except asyncio.CancelledError:
                raise
            except Exception:
                return receipt
            if (getattr(links, 'unavailable', True) or not isinstance(getattr(links, 'owners', None), dict) or
                    any(row['player_tag'] in getattr(links, 'conflicts', ()) for row in rows)):
                return receipt
            confirmed = []
            for saved in rows:
                if self.member({'member_id': links.owners.get(saved['player_tag'])}) == member_id:
                    confirmed.append(saved)
                else:
                    omitted.append(str(saved['_id']))
            rows = confirmed
        if not rows:
            return await self.store.discard_queued(key, 'strike_no_longer_active', omitted_strike_ids=omitted)
        active_rows = await self.store.db.strike_records.find({'guild_id': guild_id,
            'player_tag': {'$in': [row['player_tag'] for row in rows]}, 'kind': 'strike',
            'revoked_at': {'$exists': False}, 'expires_at': {'$gt': now}}).to_list(length=None)
        counts = Counter(row['player_tag'] for row in active_rows)
        rows = [{**row, 'active_strikes': counts[row['player_tag']]} for row in rows]
        event = envelope['event']
        if member_id and rows[0]['source'] == 'manual':
            event = await self._context(guild_id, event.get('clan_tag'))
        content = render_dm(event, rows) if member_id else None
        claimed = await self.store.claim_queued(key,
            listed_strike_ids=[str(row['_id']) for row in rows], omitted_strike_ids=omitted)
        if claimed is None:
            return await self.store.existing(key)
        try:
            # A switch change during claiming cannot authorize a stale send.
            if await self.store.get_settings(guild_id) != config:
                return await self.store.finish(key, 'not_delivered', 'settings_changed')
            if not member_id:
                return await self.store.finish(key, 'skipped_unlinked')
            await self.rest.send(guild_id, member_id, content)
        except asyncio.CancelledError:
            await asyncio.shield(self.store.finish(key, 'uncertain'))
            raise
        except Exception as error:
            reason = getattr(error, 'reason', None)
            return await self.store.finish(key, 'not_delivered' if reason else 'uncertain', reason)
        return await self.store.finish(key, 'sent')

    async def enqueue_manual(self, strike_row):
        """Public post-commit hook; persists intent without attempting Discord."""
        if strike_row.get('existing') or not self.eligible(strike_row) or strike_row.get('source') != 'manual':
            return None
        guild_id = strike_row['guild_id']
        config = await self.store.get_settings(guild_id)
        if not config['enabled']:
            return None
        row = await self.store.db.strike_records.find_one({'_id': strike_row['_id'], 'guild_id': guild_id})
        if not row or not self.eligible(row) or row.get('source') != 'manual':
            return None
        return await self._enqueue(guild_id, row['_id'], {'clan_tag': row.get('clan_tag')}, [row], config)

    async def prepare_official(self, tracking, strikes, guild_id, war):
        """Enroll only this live finalization, before its durable finalized mark."""
        config = await self.store.get_settings(guild_id)
        if not config['enabled']:
            return []
        identity = {key: war.get(key) for key in (
            'clan_tag', 'opponent_tag', 'end_time', 'clan_name', 'opponent_name')}
        enrollment = {'guild_id': int(guild_id), 'config': config, 'war': identity}
        # Enrollment stays constant-cost even for large wars. The finalized
        # recovery pass reads the exact official cohort and current counts later.
        await tracking.prepare_dm(guild_id, war, enrollment)
        return enrollment

    async def _expand(self, tracking, snapshot):
        enrollment = snapshot['strike_dm']
        config, war = enrollment['config'], enrollment['war']
        current = await self.store.get_settings(enrollment['guild_id'])
        if not current['enabled'] or current['revision'] != config['revision']:
            await tracking.dm_done(snapshot['_id'])
            return
        rows = await StrikeService(self.store.db).official_strike_rows(enrollment['guild_id'], war)
        grouped = defaultdict(list)
        for row in rows:
            if self.eligible(row):
                grouped[self.member(row) or 'unlinked:' + row['player_tag']].append(row)
        event = {**await self._context(enrollment['guild_id'], war['clan_tag']),
                 'opponent_name': war.get('opponent_name'), 'war_end': war['end_time']}
        for group in grouped.values():
            await self._enqueue(enrollment['guild_id'], war_key(war), event, group, config)
        await tracking.dm_done(snapshot['_id'])

    async def recover(self, tracking, guild_id):
        """Expand enrolled finals, then resume queued intents with fair cursors."""
        cursor = await self.store.recovery_cursor(guild_id, 'enrollments')
        snapshots = await tracking.pending_dms(guild_id, after_key=cursor, limit=20)
        for snapshot in snapshots:
            try:
                await self._expand(tracking, snapshot)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await self.store.advance_recovery(guild_id, 'enrollments', snapshot['_id'])
        if len(snapshots) < 20:
            await self.store.advance_recovery(guild_id, 'enrollments', None)
        cursor = await self.store.recovery_cursor(guild_id, 'receipts')
        receipts = await self.store.pending(guild_id, after_key=cursor)
        for receipt in receipts:
            try:
                # War receipts are created only by expansion of a finalized
                # enrollment. Their durable intent outlives snapshot retention.
                # _attempt rechecks the exact committed rows and live ownership,
                # including disappeared/obsolete manual rows, before any claim.
                await self._attempt(receipt)
            except asyncio.CancelledError:
                raise
            except Exception:
                continue
            finally:
                await self.store.advance_recovery(guild_id, 'receipts', receipt['_id'])
        if len(receipts) < 100:
            await self.store.advance_recovery(guild_id, 'receipts', None)

    async def test(self, guild_id, actor_id):
        content = sample_dm(await self._warnings(guild_id))
        try:
            await self.rest.send(int(guild_id), int(actor_id), content)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = getattr(error, 'reason', None)
            return {'state': 'not_delivered' if reason else 'uncertain', 'reason': reason}
        return {'state': 'sent', 'reason': None}
