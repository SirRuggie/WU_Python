"""Resumable, paced link copying with one permanent receipt before each write."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import logging
import math
import time
import uuid

from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from utils import clash_links, clashperk_links, clashperk_link_writes
from utils.mongo_routes import collection_for

GUILD_ID = 644963518025826315
ROUTE = 'clashperk_link_sync'
LEASE = timedelta(minutes=3)
COUNTERS = ('members_scanned', 'members_skipped', 'tags_seen', 'no_ck_links',
            'cp_already_linked', 'cp_other_owner', 'would_link', 'linked',
            'rejected', 'invalid', 'unavailable', 'unknown', 'retry_later',
            'write_calls', 'post_slots', 'previously_linked')
RESULT_STATUSES = frozenset({'linked', 'already_linked', 'other_owner', 'invalid',
                             'rejected', 'unavailable', 'unknown'})


def utcnow():
    return datetime.now(timezone.utc)


class SyncBusy(RuntimeError):
    pass


class ReadUnavailable(RuntimeError):
    pass


class ProgressStore:
    """Own every progress document and its durable write fencing in one route."""
    def __init__(self, collection):
        self.collection = collection

    @classmethod
    def from_client(cls, client, *, routes):
        return cls(collection_for(client, ROUTE, routes=routes,
                                  write_concern=WriteConcern(w='majority')))

    async def start(self, run_id, *, apply, metadata):
        if apply:
            now = utcnow()
            row = {'_id': 'apply-lock', 'token': run_id, 'lease_until': now + LEASE}
            try:
                await self.collection.insert_one(row)
            except DuplicateKeyError:
                result = await self.collection.update_one(
                    {'_id': 'apply-lock', 'lease_until': {'$lte': now}},
                    {'$set': {'token': run_id, 'lease_until': now + LEASE}})
                if not result.matched_count:
                    raise SyncBusy('An apply run is active. Wait for its lease to expire.') from None
        await self.collection.insert_one({'_id': 'run:' + run_id, 'kind': 'run',
            'mode': 'apply' if apply else 'dry_run', 'started_at': utcnow(),
            'state': 'running', **metadata})

    async def renew(self, run_id):
        now = utcnow()
        result = await self.collection.update_one(
            {'_id': 'apply-lock', 'token': run_id, 'lease_until': {'$gt': now}},
            {'$set': {'lease_until': now + LEASE}})
        if not result.matched_count:
            raise SyncBusy('Apply lease was lost. Progress remains available for resume.')

    async def finish(self, run_id, report, detail=None):
        # The private file owns full details. A run document remains bounded even
        # when the supplied whole-server roster contains many thousands of tags.
        summary = {key: report[key] for key in (
            'run_id', 'mode', 'state', 'target', 'counts', 'elapsed_seconds')}
        if detail is not None:
            summary['detail'] = detail
        await self.collection.update_one({'_id': 'run:' + run_id},
            {'$set': {'state': report['state'], 'report': summary, 'finished_at': utcnow()}})

    async def release(self, run_id):
        await self.collection.delete_one({'_id': 'apply-lock', 'token': run_id})

    async def member(self, member_id):
        return await self.collection.find_one({'_id': 'member:' + member_id})

    async def save_member(self, run_id, member_id, tags, results, *, status):
        await self.renew(run_id)
        await self.collection.replace_one({'_id': 'member:' + member_id},
            {'_id': 'member:' + member_id, 'kind': 'member', 'status': status,
             'tags': tags, 'results': results, 'attempted_at': utcnow(), 'run_id': run_id},
            upsert=True)

    async def tag_receipt(self, tag):
        return await self.collection.find_one({'_id': 'tag:' + tag})

    async def reserve_tag(self, run_id, member_id, tag):
        await self.renew(run_id)
        key = 'tag:' + tag
        receipt = {'_id': key, 'kind': 'tag', 'member_id': member_id,
                   'tag': tag, 'run_id': run_id, 'status': 'unknown', 'wrote': True,
                   'reserved_at': utcnow()}
        try:
            await self.collection.insert_one(receipt)
            return True, receipt
        except DuplicateKeyError:
            old = await self.collection.find_one({'_id': key})
            if old and old.get('status') == 'unavailable':
                result = await self.collection.replace_one(
                    {'_id': key, 'status': 'unavailable', 'run_id': old['run_id']}, receipt)
                if result.matched_count:
                    return True, receipt
                old = await self.collection.find_one({'_id': key})
            return False, old or receipt

    async def finish_tag(self, run_id, tag, status, wrote):
        result = await self.collection.update_one(
            {'_id': 'tag:' + tag, 'run_id': run_id, 'status': 'unknown'},
            {'$set': {'status': status, 'wrote': wrote, 'finished_at': utcnow()}})
        if not result.matched_count:
            raise RuntimeError('Link receipt changed. Check progress before resuming.')


class _Discard:
    def write(self, value):
        return len(value)

    def flush(self):
        pass


async def provider_call(callback, *args, **kwargs):
    """Shared helpers log diagnostics; this serial CLI exposes only statuses."""
    logger = logging.getLogger('utils.clashperk_link_writes')
    previous = logger.disabled
    logger.disabled = True
    try:
        with redirect_stdout(_Discard()), redirect_stderr(_Discard()):
            return await callback(*args, **kwargs)
    finally:
        logger.disabled = previous


def valid_id(value):
    return (isinstance(value, str) and 1 <= len(value) <= 20 and value.isascii() and value.isdigit()
            and value == str(int(value)) and 0 < int(value) < 2 ** 64)


def member_tags(raw):
    if not isinstance(raw, list):
        raise ReadUnavailable('ClashKing links unavailable')
    tags = []
    for value in raw:
        tag = clashperk_link_writes.normalize_player_tag(value)
        if tag is None:
            raise ReadUnavailable('ClashKing returned invalid link data')
        if tag not in tags:
            tags.append(tag)
    return tags


async def current_owners(tags, lookup):
    owners = {}
    for start in range(0, len(tags), 100):
        batch = tags[start:start + 100]
        rows = await provider_call(lookup, player_tags=batch)
        if not isinstance(rows, list):
            raise ReadUnavailable('ClashPerk links unavailable')
        for row in rows:
            if not isinstance(row, dict):
                raise ReadUnavailable('ClashPerk returned invalid link data')
            tag = clashperk_link_writes.normalize_player_tag(row.get('tag'))
            owner = row.get('userId')
            if isinstance(owner, int) and not isinstance(owner, bool):
                owner = str(owner)
            if tag not in batch or not valid_id(owner):
                raise ReadUnavailable('ClashPerk returned invalid link data')
            owners.setdefault(tag, set()).add(owner)
    return owners


def count_result(report, member_id, tag, status, wrote=False):
    report['counts'][status] += 1
    row = {'tag': tag, 'status': status, 'wrote': wrote}
    if status in report['lists']:
        entry = {'tag': tag, 'member': '<@' + member_id + '>', 'status': status}
        report['lists'][status].append(entry)
        if status != 'would_link':
            report['review'].append(entry)
    return row


async def sync_members(members, store, *, publish_report, apply=False, recheck=False, delay=2,
                       max_failures=10, max_writes=None, account_label='',
                       resolve=clash_links.resolve_tags, lookup=clashperk_links.lookup,
                       create=clashperk_link_writes.create_link, sleep=asyncio.sleep):
    """Process prevalidated member IDs; callers own file validation and consent."""
    if not math.isfinite(delay) or delay < 0 or max_failures < 1 or max_writes is not None and max_writes < 1:
        raise ValueError('Invalid sync limits')
    run_id = uuid.uuid4().hex
    report = {'run_id': run_id, 'mode': 'apply' if apply else 'dry_run', 'state': 'running',
              'counts': dict.fromkeys(COUNTERS, 0), 'review': [], 'members': [],
              'lists': {status: [] for status in ('would_link', 'cp_other_owner', 'rejected', 'unknown')},
              'target': {'route': ROUTE, 'guild': str(GUILD_ID), 'account_label': account_label}}
    started = time.monotonic()
    await store.start(run_id, apply=apply, metadata={'target': report['target']})
    failures = 0
    try:
        for index, member_id in enumerate(members):
            if index:
                remaining_delay = delay
                while apply and remaining_delay > 60:
                    await sleep(60)
                    await store.renew(run_id)
                    remaining_delay -= 60
                await sleep(remaining_delay)
            if apply:
                await store.renew(run_id)
            previous = await store.member(member_id)
            if previous and previous.get('status') == 'done' and not recheck:
                report['counts']['members_skipped'] += 1
                continue
            report['counts']['members_scanned'] += 1
            tags, results = [], []
            try:
                tags = member_tags(await provider_call(resolve, int(member_id)))
                report['counts']['tags_seen'] += len(tags)
                owners = await current_owners(tags, lookup)
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
                report['counts']['retry_later'] += 1
                report['members'].append({'member': '<@' + member_id + '>', 'status': 'retry_later'})
                if apply:
                    await store.save_member(run_id, member_id, tags, results, status='retry_later')
                if failures >= max_failures:
                    report['state'] = 'failure_limit'
                    break
                continue
            if not tags:
                report['counts']['no_ck_links'] += 1
            status = 'done'
            for tag_index, tag in enumerate(tags):
                linked = owners.get(tag, set())
                if linked:
                    outcome = 'cp_already_linked' if linked == {member_id} else 'cp_other_owner'
                    results.append(count_result(report, member_id, tag, outcome))
                    continue
                prior_tag = await store.tag_receipt(tag)
                if prior_tag and prior_tag.get('status') != 'unavailable':
                    outcome = prior_tag.get('status')
                    if outcome not in RESULT_STATUSES or prior_tag.get('member_id') != member_id:
                        outcome = 'unknown'
                    mapped = {'already_linked': 'cp_already_linked', 'other_owner': 'cp_other_owner'}
                    outcome = 'previously_linked' if outcome == 'linked' else mapped.get(outcome, outcome)
                    result = count_result(report, member_id, tag, outcome)
                    result['prior_receipt'] = True
                    results.append(result)
                    continue
                if not apply:
                    results.append(count_result(report, member_id, tag, 'would_link'))
                    continue
                if max_writes is not None and report['counts']['post_slots'] >= max_writes:
                    status, report['state'] = 'pending', 'write_limit'
                    break
                reserved, old = await store.reserve_tag(run_id, member_id, tag)
                if not reserved:
                    outcome = old.get('status') if old.get('status') in RESULT_STATUSES else 'unknown'
                    if old.get('member_id') != member_id:
                        outcome = 'unknown'
                    mapped = {'already_linked': 'cp_already_linked', 'other_owner': 'cp_other_owner'}
                    outcome = 'previously_linked' if outcome == 'linked' else mapped.get(outcome, outcome)
                    result = count_result(report, member_id, tag, outcome)
                    result['prior_receipt'] = True
                    results.append(result)
                    continue
                report['counts']['write_calls'] += 1
                try:
                    value = await provider_call(create, int(member_id), tag)
                    outcome, wrote = value.status, value.wrote
                    if outcome not in RESULT_STATUSES or not isinstance(wrote, bool):
                        outcome, wrote = 'unknown', False
                except asyncio.CancelledError:
                    count_result(report, member_id, tag, 'unknown', True)
                    report['counts']['post_slots'] += 1
                    raise
                except Exception:
                    outcome, wrote = 'unknown', True
                wrote = wrote or outcome == 'unknown'
                await store.finish_tag(run_id, tag, outcome, wrote)
                if wrote or outcome == 'unknown':
                    report['counts']['post_slots'] += 1
                mapped = {'already_linked': 'cp_already_linked', 'other_owner': 'cp_other_owner'}
                results.append(count_result(report, member_id, tag, mapped.get(outcome, outcome), wrote))
                if outcome == 'unavailable':
                    status = 'retry_later'
                if max_writes is not None and report['counts']['post_slots'] >= max_writes:
                    if tag_index + 1 < len(tags) or outcome == 'unknown':
                        status = 'pending'
                    report['state'] = 'write_limit'
                    break
            if status == 'retry_later':
                failures += 1
                report['counts']['retry_later'] += 1
                if failures >= max_failures:
                    report['state'] = 'failure_limit'
            else:
                failures = 0
            if apply:
                await store.save_member(run_id, member_id, tags, results, status=status)
            report['members'].append({'member': '<@' + member_id + '>', 'status': status, 'results': results})
            if report['state'] in ('write_limit', 'failure_limit'):
                break
        if report['state'] == 'running':
            report['state'] = 'complete'
    except BaseException:
        report['state'] = 'interrupted'
        raise
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        try:
            try:
                detail = publish_report(report)
            except BaseException:
                report['state'] = 'report_failed'
                await store.finish(run_id, report)
                raise
            await store.finish(run_id, report, detail)
        finally:
            if apply:
                await store.release(run_id)
    return report
