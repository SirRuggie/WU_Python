"""Durable delivery claims and revisioned FWA rep-alert cycles.

No claim expires: a process can die after Discord accepts a message. Only a
confirmed receipt can authorize an explicit correction, never an automatic retry.
"""
from utils.clan_directory import clan_rows, active_clan_query, is_active_clan
from datetime import datetime, timedelta, timezone
import hashlib
import re
import uuid

from pymongo.errors import DuplicateKeyError

from utils.fwa_war_plan_store import OUTCOMES, clan_tag, instant


RECENT_SYNC_CYCLES = 8


def now():
    return datetime.now(timezone.utc)


def binding_key(binding):
    if binding.get('delivery_key'):
        return binding['delivery_key']
    if not binding.get('preparation_start') or not binding.get('opponent_tag'):
        raise ValueError('Current war data not available.')
    return f"{clan_tag(binding['opponent_tag']).lstrip('#')}:{instant(binding['preparation_start']).strftime('%Y%m%dT%H%M%S.000Z')}"


def war_token(binding):
    return hashlib.sha256(binding_key(binding).encode()).hexdigest()[:16]


def cycle_key(record, binding):
    sync = record.get('sync_number')
    if (sync is not None and str(sync).isdigit()
            and record.get('coc_war_key') == binding_key(binding)):
        return str(sync)
    return instant(binding['preparation_start']).date().isoformat()


class WarPlanAutomationStore:
    def __init__(self, mongo):
        self.mongo = mongo

        self.auto = mongo.fwa_war_plan_auto
        self.alerts = mongo.fwa_war_plan_alerts

    @staticmethod
    def key(guild, binding):
        return f"{int(guild)}:{clan_tag(binding['clan_tag'])}:{binding_key(binding)}"


    @property
    def settings_collection(self):
        from utils.mongo_routes import collection_from
        from pymongo.write_concern import WriteConcern
        return collection_from(self.mongo.bot_config, 'fwa_war_plan_settings', write_concern=WriteConcern(w='majority'))

    async def get_settings(self, clan):
        return await self.settings_collection.find_one({'_id': clan_tag(clan)})

    async def enabled(self, clan):
        from utils.clan_log_settings import settings
        return settings(await self.get_settings(clan))['enabled']

    async def save_settings(self, clan, before, values, actor, *, history_context):
        from utils.clan_log_settings import save
        return await save(self.settings_collection, clan_tag(clan), before, values, actor,
                          db=self.mongo, history_context=history_context, action='fwa_war_plans')

    async def delivery(self, guild, binding):
        return await self.auto.find_one({'_id': self.key(guild, binding)})

    async def overview(self, guild, *, at=None, clan_tag=None):
        """Project recent automation state using the existing unique key prefix."""
        from utils.player_activity_polling import active_clan
        from utils.fwa_war_plan_store import clan_tag as normalize_clan_tag

        at = instant(at) if at is not None else now()
        since = at - timedelta(days=30)
        fields = {'tag': 1, 'name': 1, 'type': 1, 'guild_id': 1,
                  'announcement_id': 1, 'archived': 1, 'removed': 1, 'deleted': 1,
                  'removed_at': 1, 'deleted_at': 1, 'active': 1, 'status': 1}
        clans = await clan_rows(self.mongo.clans, exact_tag=clan_tag, extra={'type': 'FWA'})
        entries, unavailable = [], []
        for clan in clans:
            try:
                if clan_tag is None and not active_clan(clan):
                    continue
                if clan.get('guild_id') is not None and str(clan['guild_id']) != str(guild):
                    continue
                tag = normalize_clan_tag(clan['tag'])
            except (KeyError, TypeError, ValueError):
                unavailable.append('clan_identity')
                continue
            entry = {'tag': tag, 'name': str(clan.get('name') or tag), 'type': clan.get('type'),
                     'channel_id': clan.get('announcement_id'), 'state': 'idle',
                     'outcome': None, 'updated_at': None, 'sent_at': None}
            try:
                query = {'_id': {'$regex': '^' + re.escape(f'{int(guild)}:{tag}:')},
                         '$or': [{field: {'$gte': since, '$lte': at}}
                                 for field in ('updated_at', 'sent_at', 'claimed_at')]}
                rows = await self.auto.find(query, {
                    '_id': 1, 'state': 1, 'outcome': 1, 'updated_at': 1,
                    'sent_at': 1, 'claimed_at': 1}, max_time_ms=5000).to_list(length=None)
                valid = []
                for row in rows:
                    if row.get('state') == 'claimed':
                        timestamp_fields = ('claimed_at',) if row.get('claimed_at') is not None else ('updated_at',)
                    elif row.get('state') == 'sent':
                        timestamp_fields = ('updated_at', 'sent_at')
                    else:
                        timestamp_fields = ('updated_at', 'claimed_at')
                    timestamps = [instant(row[field]) for field in timestamp_fields if row.get(field) is not None]
                    if timestamps:
                        valid.append((max(timestamps), str(row['_id']), row))
                if valid:
                    changed_at, _, latest = max(valid, key=lambda item: item[:2])
                    if latest.get('state') not in ('claimed', 'sent', 'failed', 'idle'):
                        raise ValueError('Unknown automation state')
                    if latest.get('outcome') not in OUTCOMES and latest['state'] != 'idle':
                        raise ValueError('Unknown automation outcome')
                    entry.update(state=latest['state'], outcome=latest.get('outcome') if latest.get('outcome') in OUTCOMES else None,
                                 updated_at=changed_at,
                                 sent_at=changed_at if latest['state'] == 'sent' else None)
            except Exception:
                entry['state'] = None
                unavailable.append(tag)
            try:
                from utils.clan_log_settings import settings, revision
                config = await self.get_settings(tag)
                entry.update(settings=settings(config), revision=revision(config))
            except Exception:
                entry.update(settings=None, revision=None)
                unavailable.append(tag)
            entries.append(entry)
        return {'clans': sorted(entries, key=lambda entry: (entry['name'].casefold(), entry['tag'])),
                'unavailable': sorted(set(unavailable))}

    async def auto_post_enabled(self):
        config = await self.mongo.fwa_points.find_one({'_id': 'config'}) or {}
        return config.get('auto_post_enabled') is True

    async def claim(self, guild, binding, outcome, actor, *, correction=None, manual=False):
        key, token = self.key(guild, binding), uuid.uuid4().hex
        row = {'_id': key, 'state': 'claimed', 'token': token, 'outcome': outcome,
               'actor_id': int(actor), 'claimed_at': now(), 'binding': binding}
        try:
            await self.auto.insert_one(row)
            return token
        except DuplicateKeyError:
            pass
        idle = await self.auto.update_one({'_id': key, 'state': 'idle'},
            {'$set': {k: v for k, v in row.items() if k != '_id'}})
        if idle.matched_count == 1:
            return token
        if manual:
            safe_failure = await self.auto.update_one({'_id': key, 'state': 'failed', 'send_attempted': False},
                {'$set': {k: v for k, v in row.items() if k != '_id'}})
            if safe_failure.matched_count == 1:
                return token
        if correction is None:
            return None
        # A stale confirmation cannot replace a later correction or an unknown send.
        result = await self.auto.update_one(
            {'_id': key, 'state': 'sent', 'message_id': int(correction)},
            {'$set': {k: v for k, v in row.items() if k != '_id'}},
        )
        return token if result.matched_count == 1 else None

    async def seed_receipt(self, guild, binding, receipt):
        """Allow reviewed corrections to receipts posted before this guard existed."""
        try:
            await self.auto.insert_one({'_id': self.key(guild, binding), 'state': 'sent',
                'message_id': receipt['message_id'], 'binding': binding,
                'outcome': receipt['outcome'], 'sent_at': receipt['posted_at']})
        except DuplicateKeyError:
            pass

    async def finish(self, guild, binding, token, *, state, message_id=None, detail=None, attempted=True):
        fields = {'state': state, 'updated_at': now(), 'send_attempted': attempted}
        if message_id is not None:
            fields['message_id'] = int(message_id)
        if detail:
            fields['detail'] = detail
        await self.auto.update_one({'_id': self.key(guild, binding), 'token': token,
                                   'state': 'claimed'}, {'$set': fields})

    async def cycle(self, guild, cycle):
        return await self.alerts.find_one({'_id': f'{int(guild)}:{cycle}'})

    async def row(self, guild, cycle, clan):
        doc = await self.cycle(guild, cycle)
        return (doc or {}).get('rows', {}).get(clan_tag(clan).lstrip('#'))

    async def cycles_for_war(self, guild, binding):
        """Include a fallback-date alert after the points sync number arrives."""
        clan = clan_tag(binding['clan_tag']).lstrip('#')
        return await self.alerts.find({'guild_id': int(guild),
            f'rows.{clan}.war_key': binding_key(binding)}).to_list(length=None)

    async def newer_war_observed(self, guild, binding):
        clan = clan_tag(binding['clan_tag']).lstrip('#')
        docs = await self.alerts.find(
            {'guild_id': int(guild), f'rows.{clan}.binding.preparation_start': {'$exists': True}},
            {'_id': 0, f'rows.{clan}.war_key': 1,
             f'rows.{clan}.binding.preparation_start': 1},
        ).to_list(length=None)
        preparation = instant(binding['preparation_start'])
        return any(row.get('war_key') != binding_key(binding)
                   and row.get('binding', {}).get('preparation_start')
                   and instant(row['binding']['preparation_start']) >= preparation
                   for doc in docs for row in [doc.get('rows', {}).get(clan, {})])

    async def change(self, guild, cycle, transform):
        """CAS the entire small cycle document; transforms must be side-effect free."""
        key = f'{int(guild)}:{cycle}'
        for _ in range(20):
            old = await self.alerts.find_one({'_id': key})
            if old is None:
                try:
                    await self.alerts.insert_one({'_id': key, 'guild_id': int(guild),
                        'cycle': str(cycle), 'rows': {}, 'revision': 0,
                        'open_ping_claimed': False})
                except DuplicateKeyError:
                    pass
                continue
            import copy
            new = transform(copy.deepcopy(old))
            if new is None:
                return old, False
            new['revision'] = old['revision'] + 1
            result = await self.alerts.update_one({'_id': key, 'revision': old['revision']},
                {'$set': {k: v for k, v in new.items() if k != '_id'}})
            if result.matched_count == 1:
                return new, True
        raise ValueError('Rep alert changed. Try again.')

    async def add_row(self, guild, cycle, binding, *, name, opponent, reason, state='open',
                      receipt=None, review_note=None):
        clan = clan_tag(binding['clan_tag']).lstrip('#')
        def add(doc):
            existing = doc['rows'].get(clan)
            if existing and existing.get('war_key') != binding_key(binding):
                # Never let a late callback overwrite a newer clan war in this cycle.
                if instant(existing['binding']['preparation_start']) >= instant(binding['preparation_start']):
                    return None
                existing = None
            if existing:
                if receipt is not None:
                    if (existing.get('state') == 'handled'
                            and int(existing.get('receipt_id') or 0) >= int(receipt['message_id'])):
                        return None
                elif existing.get('state') == 'handled':
                    return None
                if receipt is None and all(existing.get(k) == v for k, v in
                       {'reason': reason, 'binding': binding, 'name': name, 'opponent': opponent,
                        'state': existing['state'] if existing['state'] == 'claimed' else state}.items()):
                    return None
                existing.update(reason=reason, binding=binding, name=name, opponent=opponent)
                if existing.get('state') != 'claimed':
                    existing['state'] = state
            else:
                doc['rows'][clan] = {'clan': clan, 'name': name, 'opponent': opponent,
                    'binding': binding, 'war_key': binding_key(binding), 'reason': reason,
                    'state': state, 'battle_day_pinged': False}
            doc['rows'][clan].pop('waiting_verified', None)
            doc['rows'][clan].pop('waiting_verification_token', None)
            if receipt is not None:
                row = doc['rows'][clan]
                row.update(state='handled', handled_by=int(receipt['actor_id']),
                    handled_name='Auto' if receipt.get('automatic') else receipt['actor_name'],
                    handled_at=instant(receipt['posted_at']), outcome=receipt['outcome'],
                    receipt_id=int(receipt['message_id']))
                if review_note:
                    row['review_note'] = review_note
                else:
                    row.pop('review_note', None)
            return doc
        return await self.change(guild, cycle, add)

    async def remove_waiting_other_cycles(self, guild, cycle, binding, *, older_only=False):
        """A real row owns this war; CAS-remove only its waiting placeholders."""
        changed = []
        clan, key = clan_tag(binding['clan_tag']).lstrip('#'), binding_key(binding)
        for old in await self.cycles_for_war(guild, binding):
            if str(old['cycle']) == str(cycle):
                continue
            if older_only and (not str(old['cycle']).isdigit() or int(old['cycle']) >= int(cycle)):
                continue
            def remove(doc):
                row = doc['rows'].get(clan, {})
                if row.get('state') != 'waiting' or row.get('war_key') != key:
                    return None
                del doc['rows'][clan]
                doc['waiting_publish_pending'] = True
                return doc
            doc, won = await self.change(guild, old['cycle'], remove)
            if won:
                changed.append(doc['cycle'])
        return changed

    async def recent_sync_cycles(self, guild):
        """Bound transferred history on Mongo, including the 999→1000 boundary.

        Newest numeric cycles retain freshly replaced rows regardless of the
        cycle document's age. No date-cycle placeholder or new index is needed.
        """
        return await self.alerts.find(
            {'guild_id': int(guild), 'cycle': {'$regex': '^[0-9]+$'}},
            {'_id': 1, 'guild_id': 1, 'cycle': 1, 'rows': 1, 'waiting_publish_pending': 1},
        ).collation({'locale': 'en', 'numericOrdering': True}).sort(
            'cycle', -1).limit(RECENT_SYNC_CYCLES).to_list(length=RECENT_SYNC_CYCLES)

    async def fill_waiting(self, guild):
        """Fill existing sync cycles only; never invent a date alert or delivery.

        Directory and points discovery each run once; new waiting insertions get a
        bounded post-CAS eligibility recheck. CAS transforms recheck real rows
        so a concurrent promotion in the target document always wins.
        """
        clans = await self.mongo.clans.find(active_clan_query({'type': 'FWA'})).to_list(length=None)
        records = await self.mongo.fwa_points.find({'_id': {'$ne': 'config'}}).to_list(length=None)
        records = {str(record['_id']).lstrip('#'): record for record in records}
        docs = await self.recent_sync_cycles(guild)
        syncs = sorted((doc for doc in docs if str(doc['cycle']).isdigit()),
                       key=lambda doc: int(doc['cycle']), reverse=True)
        eligible, placements, waiting_wars = set(), {}, {}
        for raw in clans:
            if (not is_active_clan(raw) or raw.get('type') != 'FWA'
                    or raw.get('guild_id') is not None and str(raw['guild_id']) != str(guild)):
                continue
            try:
                clan = clan_tag(raw['tag']).lstrip('#')
                eligible.add(clan)
                record = records.get(clan, {})
                key = record.get('current_war_key')
                # The detector persists active for preparation and inWar.
                if record.get('current_war_state') not in ('active', 'preparation', 'inWar'):
                    continue
                if record.get('coc_war_key') == key and record.get('status') == 'caught_up':
                    continue
                opponent, stamp = key.split(':', 1)
                preparation = datetime.strptime(stamp, '%Y%m%dT%H%M%S.000Z').replace(tzinfo=timezone.utc)
                binding = {'clan_tag': clan_tag(raw['tag']), 'opponent_tag': clan_tag(opponent),
                           'preparation_start': preparation.isoformat(), 'bound': False}
                matching = await self.cycles_for_war(guild, binding)
                if any(doc['rows'][clan].get('state') != 'waiting' for doc in matching):
                    continue
                from utils.fwa_war_plan_store import WarPlanStore
                if await WarPlanStore(self.mongo).latest(guild, {**binding, 'bound': True}):
                    continue
                waiting_wars[clan] = key
                target = next((doc for doc in syncs if any(
                    row.get('binding', {}).get('preparation_start') and
                    abs((instant(row['binding']['preparation_start']) - preparation).total_seconds()) <= 3600
                    for row in doc.get('rows', {}).values())), None)
                if target is None:
                    continue
                prior = target.get('rows', {}).get(clan, {})
                verified = (prior.get('state') == 'waiting' and prior.get('war_key') == key
                            and prior.get('waiting_verified') is not False)
                placements.setdefault(str(target['cycle']), {})[clan] = {
                    'clan': clan, 'name': raw.get('name') or 'Clan',
                    'opponent': record.get('current_opponent_name') or 'Unavailable',
                    'binding': binding, 'war_key': key, 'state': 'waiting', 'waiting_verified': verified,
                    'reason': 'Waiting for points', 'battle_day_pinged': False}
                if not verified:
                    placements[str(target['cycle'])][clan]['waiting_verification_token'] = (
                        prior.get('waiting_verification_token') or uuid.uuid4().hex)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue  # Partial upstream identity cannot become an actionable row.
        changed, revalidate = [], {}
        for snapshot in syncs:
            cycle = str(snapshot['cycle'])
            additions = placements.get(cycle, {})
            def fill(doc):
                dirty = False
                removed_since_snapshot = {
                    clan for clan, row in snapshot.get('rows', {}).items()
                    if row.get('state') == 'waiting' and clan not in doc['rows']}
                for clan, row in list(doc['rows'].items()):
                    if (row.get('state') == 'waiting'
                            and row == snapshot.get('rows', {}).get(clan)):
                        # Cleanup belongs to the snapshot we observed. A CAS
                        # retry must not erase a newer waiting war or edit that
                        # another detector filled after the initial read.
                        target = next((key for key, rows in placements.items() if clan in rows), None)
                        if (clan not in eligible or waiting_wars.get(clan) != row.get('war_key')
                                or target is not None and target != cycle):
                            del doc['rows'][clan]
                            dirty = True
                for clan, row in additions.items():
                    existing = doc['rows'].get(clan)
                    if clan in removed_since_snapshot:
                        # A newer fill removed this placeholder after our read
                        # (departure, ended war, receipt or another cycle).
                        # Its absence is a newer decision, not permission to
                        # recreate a row from this stale snapshot.
                        continue
                    if (existing and existing.get('state') == 'waiting'
                            and existing.get('waiting_verified') is False
                            and existing != snapshot.get('rows', {}).get(clan)):
                        continue  # Another observer owns this unfinished insertion.
                    if (existing and existing.get('state') == 'waiting'
                            and existing.get('war_key') == row['war_key']
                            and existing.get('waiting_verified') is not False
                            and row.get('waiting_verified') is False):
                        continue  # A stale fill must not downgrade verified eligibility.
                    if existing and (existing.get('state') != 'waiting' or
                            instant(existing['binding']['preparation_start']) > instant(row['binding']['preparation_start'])):
                        continue
                    if existing != row:
                        doc['rows'][clan] = row
                        dirty = True
                if dirty:
                    doc['waiting_publish_pending'] = True
                    return doc
                return None
            filled, won = await self.change(guild, cycle, fill)
            if won:
                changed.append(cycle)
            for clan, row in additions.items():
                if filled['rows'].get(clan) == row and row.get('waiting_verified') is False:
                    revalidate[(cycle, clan, row['war_key'])] = (row['binding'], row.get('waiting_verification_token'))
        if revalidate:
            # A first insert has no prior row to CAS-compare. A concurrent
            # departure/war-end observer can therefore be a no-op. Revalidate
            # only unfinished insertions after CAS, not the whole family again.
            tags = {clan for _, clan, _ in revalidate}
            raw_tags = [value for tag in tags for value in (tag, '#' + tag)]
            try:
                fresh_clans = await self.mongo.clans.find(active_clan_query(
                    {'type': 'FWA', 'tag': {'$in': raw_tags}})).to_list(length=None)
                fresh_tags = {clan_tag(raw['tag']).lstrip('#') for raw in fresh_clans
                              if is_active_clan(raw) and raw.get('type') == 'FWA'
                              and (raw.get('guild_id') is None or str(raw['guild_id']) == str(guild))}
                fresh_records = await self.mongo.fwa_points.find({'_id': {'$in': list(tags)}}).to_list(length=None)
                fresh_records = {str(record['_id']).lstrip('#'): record for record in fresh_records}
            except Exception:
                # Unknown eligibility must never become visible. Only this
                # exact still-unverified insertion can be removed below.
                fresh_tags, fresh_records = set(), {}
            for (cycle, clan, key), (binding, verification_token) in revalidate.items():
                record = fresh_records.get(clan, {})
                valid = (clan in fresh_tags and record.get('current_war_key') == key
                         and record.get('current_war_state') in ('active', 'preparation', 'inWar')
                         and not (record.get('coc_war_key') == key and record.get('status') == 'caught_up'))
                def verify(doc):
                    row = doc['rows'].get(clan, {})
                    if (row.get('state') != 'waiting' or row.get('war_key') != key
                            or row.get('waiting_verified') is not False
                            or row.get('waiting_verification_token') != verification_token):
                        return None
                    if valid:
                        row['waiting_verified'] = True
                        row.pop('waiting_verification_token', None)
                    else:
                        del doc['rows'][clan]
                    doc['waiting_publish_pending'] = True
                    return doc
                _, won = await self.change(guild, cycle, verify)
                if won:
                    changed.append(cycle)
        # Reconcile again after the writes: another process may have promoted a
        # row after our initial snapshot. Whichever operation finishes last
        # removes placeholders, while every removal still CAS-checks state/war.
        latest = await self.recent_sync_cycles(guild)
        waiting = {}
        for doc in latest:
            if doc.get('waiting_publish_pending'):
                changed.append(doc['cycle'])
            for row in doc.get('rows', {}).values():
                if row.get('state') != 'waiting':
                    changed.extend(await self.remove_waiting_other_cycles(guild, doc['cycle'], row['binding']))
                elif str(doc['cycle']).isdigit():
                    key = (row['clan'], row['war_key'])
                    prior = waiting.get(key)
                    if prior is None or int(doc['cycle']) > int(prior[0]):
                        waiting[key] = (doc['cycle'], row['binding'])
        for cycle, binding in waiting.values():
            # A receipt or a newer numeric placement may arrive after the
            # initial read. Recheck exact war receipts and reconcile placements
            # before any transport, without rereading directory/points data.
            from utils.fwa_war_plan_store import WarPlanStore
            receipt = await WarPlanStore(self.mongo).latest(guild, {**binding, 'bound': True})
            matching = await self.cycles_for_war(guild, binding)
            clan = clan_tag(binding['clan_tag']).lstrip('#')
            real = next((doc for doc in matching if doc['rows'][clan].get('state') != 'waiting'), None)
            if real is not None:
                changed.extend(await self.remove_waiting_other_cycles(guild, real['cycle'], binding))
            else:
                changed.extend(await self.remove_waiting_other_cycles(
                    guild, None if receipt else cycle, binding, older_only=receipt is None))
        return list(dict.fromkeys(changed))

    async def claim_open_ping(self, guild, cycle):
        """Reserve one notification before transport, including uncertain sends."""
        def claim(doc):
            if (doc.get('open_ping_claimed') is not False or doc.get('recreated')
                    or not any(row.get('state') == 'open' for row in doc['rows'].values())):
                return None
            doc.update(open_ping_claimed=True, open_ping_claimed_at=now())
            return doc
        return await self.change(guild, cycle, claim)

    async def claim_row(self, guild, cycle, clan, expected_war, actor, actor_name=None):
        clan = clan_tag(clan).lstrip('#')
        claim_token = uuid.uuid4().hex
        def claim(doc):
            row = doc['rows'].get(clan)
            if not row or not row['binding'].get('bound') or row['state'] != 'open' or war_token(row['binding']) != expected_war:
                return None
            row.update(state='claimed', handled_by=int(actor), claimed_at=now(), claim_token=claim_token)
            if actor_name is not None:
                row['handled_name'] = actor_name
            return doc
        return await self.change(guild, cycle, claim)

    async def release_unsent_row(self, guild, cycle, clan, expected_war, claim_token):
        clan = clan_tag(clan).lstrip('#')
        def release(doc):
            row = doc['rows'].get(clan)
            if (not row or row.get('state') != 'claimed'
                    or row.get('claim_token') != claim_token
                    or war_token(row['binding']) != expected_war):
                return None
            row.update(state='open', reason='Plan not posted. Check the current war, template and clan channel.')
            row.pop('claim_token', None)
            return doc
        return await self.change(guild, cycle, release)

    async def handled(self, guild, cycle, clan, actor, name, outcome, *, confirmed,
                      expected_war, claim_token=None, receipt_id=None, review_note=None, receipt_at=None):
        clan = clan_tag(clan).lstrip('#')
        def finish(doc):
            row = doc['rows'].get(clan)
            if (not row
                    or war_token(row['binding']) != expected_war
                    or (claim_token is not None and (row.get('state') != 'claimed'
                        or row.get('claim_token') != claim_token))):
                return None
            if row.get('state') == 'handled' and (receipt_id is None or
                    int(row.get('receipt_id') or 0) >= int(receipt_id)):
                return None
            row.update(state='handled' if confirmed else 'unknown', handled_by=int(actor),
                       handled_name=name, handled_at=instant(receipt_at) if receipt_at else now(), outcome=outcome)
            if receipt_id is not None:
                row['receipt_id'] = int(receipt_id)
            if review_note:
                row['review_note'] = review_note
            elif receipt_id is not None:
                row.pop('review_note', None)
            return doc
        return await self.change(guild, cycle, finish)

    async def claim_battle_ping(self, guild, binding):
        # War identity, not cycle: a later sync number must not ping again.
        key = self.key(guild, binding)
        try:
            await self.auto.insert_one({'_id': key, 'binding': binding, 'state': 'idle'})
        except DuplicateKeyError:
            pass
        result = await self.auto.update_one({'_id': key, 'battle_day_pinged': {'$ne': True}},
            {'$set': {'battle_day_pinged': True, 'battle_day_claimed_at': now()}})
        return result.matched_count == 1

    async def claim_observation_log(self, guild, binding, reason):
        """One bounded diagnostic per exact war/reason, surviving restarts."""
        key = self.key(guild, binding)
        try:
            await self.auto.insert_one({'_id': key, 'binding': binding, 'state': 'idle'})
        except DuplicateKeyError:
            pass
        field = 'check_failed_' + hashlib.sha256(reason.encode()).hexdigest()
        result = await self.auto.update_one({'_id': key, field: {'$ne': True}},
                                           {'$set': {field: True}})
        return result.matched_count == 1

    async def claim_publication(self, guild, cycle):
        token = uuid.uuid4().hex
        def claim(doc):
            if (doc.get('publication_owner') or any(
                    row.get('waiting_verified') is False for row in doc.get('rows', {}).values())):
                return None
            doc['publication_owner'] = token
            return doc
        _, won = await self.change(guild, cycle, claim)
        return token if won else None

    async def release_publication(self, guild, cycle, token, revision, *, pending=False):
        """Release only if no row changed while its Discord edit was in flight."""
        fields = {'publication_owner': ''}
        if not pending:
            fields['waiting_publish_pending'] = ''
        result = await self.alerts.update_one({'_id': f'{int(guild)}:{cycle}',
            'revision': revision, 'publication_owner': token},
            {'$unset': fields, '$inc': {'revision': 1}})
        return result.matched_count == 1
