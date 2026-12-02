"""Publication intents and receipt transfers use synthetic SQLite only."""
import json
import sqlite3

import pytest

from cwl_web.store import Store
from utils.cwl_roster_image_store import (
    ImageConflict, RosterImageStore, announced_image_pools, enqueue_image_updates,
)

CHANNEL = '123456789012345678'
ANNOUNCEMENT = '987654321098765432'
CLOSING = '987654321098765433'
SEQUENCE = 'a' * 24
REQUEST = 'b' * 24


@pytest.fixture
def fixture(tmp_path):
    store = Store(str(tmp_path / 'fixture.sqlite'))
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'December 2026')")
        db.execute("INSERT INTO seasons(id,label) VALUES(2,'Other month')")
        db.execute("INSERT INTO manage_campaign_bindings VALUES(1,'2026-12')")
        publication(db, 1)
    yield store, RosterImageStore(store)
    store._writer.shutdown(wait=True)


def publication(db, version):
    db.execute("INSERT INTO roster_publications(season_id,version,revision,published_by,published_at,joining_instructions,assigned_count,unassigned_count,clans_json) VALUES(1,?,?, 'publisher','2026-12-01T00:00:00Z','',0,0,'[]')", (version, version))


def native(pool='main', **changes):
    receipt = dict(status='sent', occurrence_id=f'2026-12|roster|{pool}',
                   channel_id=CHANNEL, message_id=ANNOUNCEMENT)
    receipt.update(changes)
    return {pool: dict(status='sent', cycle='2026-12', pool=pool, channel_id=CHANNEL, receipt=receipt)}


def sequence(db):
    db.execute("INSERT INTO roster_image_sequences(sequence_id,season_id,pool,cycle,target_version,generation,channel_id,actor_id,plan_json,status,announcement_message_id) VALUES(?,1,'main','2026-12',1,'generation',?,'sender','{}','complete',?)", (SEQUENCE, CHANNEL, ANNOUNCEMENT))
    db.execute("INSERT INTO roster_image_sequence_closing(sequence_id,request_id,channel_id,payload_json,message_id,status) VALUES(?,?,?,?,?,'posted')", (SEQUENCE, 'c' * 24, CHANNEL, json.dumps({'allowed_mentions': {'parse': []}}), CLOSING))


def queued(store, images, *, with_sequence=False, pending=False):
    with store.tx() as db:
        if with_sequence:
            sequence(db)
        enqueue_image_updates(db, 1, 1, 'publisher', {} if pending else native(), confirmation_pending=pending)
    job = images.claim_image_update(1, 'main', 1)
    assert job is not None
    return job


def planned(images, job, kind='post'):
    job = images.plan_image_update(job, [dict(kind=kind, clan_tag='#P0Y', name='New clan', request_id=REQUEST)])
    assert images.begin_image_update_step(job, REQUEST, 'New clan')
    return job


def test_only_confirmed_bound_modern_announcements_are_eligible(fixture):
    store, _ = fixture
    with store.tx() as db:
        assert announced_image_pools(db, 1, native())['main']['channel_id'] == CHANNEL
        assert not announced_image_pools(db, 2, native())
        for bad in ({'message_id': ''}, {'status': 'uncertain'}, {'occurrence_id': '2026-11|roster|main'}, {'channel_id': 'foreign'}):
            assert not announced_image_pools(db, 1, native(**bad))
        db.execute("UPDATE manage_campaign_bindings SET cycle='2026-11' WHERE season_id=1")
        assert not announced_image_pools(db, 1, native())
        db.execute("UPDATE manage_campaign_bindings SET cycle='2026-12' WHERE season_id=1")
        db.execute("UPDATE seasons SET status='archived' WHERE id=1")
        assert not announced_image_pools(db, 1, native())
        db.execute("UPDATE seasons SET status='draft' WHERE id=1")
        db.execute("UPDATE roster_publications SET withdrawn_at='now' WHERE season_id=1")
        assert not announced_image_pools(db, 1, native())


def test_confirmed_sequence_works_without_native_provider(fixture):
    store, _ = fixture
    with store.tx() as db:
        sequence(db)
        assert announced_image_pools(db, 1)['main']['sequence_id'] == SEQUENCE


def test_publish_transaction_intent_rolls_back_and_deduplicates(fixture):
    store, images = fixture
    with pytest.raises(RuntimeError):
        with store.tx() as db:
            publication(db, 2)
            assert enqueue_image_updates(db, 1, 2, 'publisher', native()) == ['main']
            raise RuntimeError('publication aborted')
    assert images.image_update(1, 'main') is None
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'publisher', native())
        enqueue_image_updates(db, 1, 2, 'publisher', native())
    assert store.one('SELECT COUNT(*) n FROM roster_image_update_intents')['n'] == 1
    assert store.one("SELECT COUNT(*) n FROM roster_audit WHERE action='roster_image_update_queued'")['n'] == 1
    assert images.image_update(1, 'main')['actor_id'] == 'publisher'


def test_reopen_schema_and_receipts_survive_idempotently(fixture):
    store, images = fixture
    queued(store, images)
    before = store.rows('SELECT * FROM roster_image_update_intents')
    reopened = Store(store.path)
    try:
        assert reopened.rows('SELECT * FROM roster_image_update_intents') == before
        with reopened.read() as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    finally:
        reopened._writer.shutdown(wait=True)


def test_latest_intent_waits_for_inflight_old_run_then_supersedes(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'next-publisher', native())
    assert not images.image_update_current(job)
    assert images.pending_image_updates() == []
    assert images.claim_image_update(1, 'main', 2) is None
    result = images.finish_image_update_step(job, 'posted')
    assert result['state'] == 'superseded'
    newest = images.claim_image_update(1, 'main', 2)
    assert newest['actor_id'] == 'next-publisher' and newest['target_version'] == 2
    assert images.claim_image_update(1, 'main', 2) is None


@pytest.mark.parametrize('change', ['hidden', 'archived', 'cycle'])
def test_pre_transport_guard_rejects_changed_publication_scope(fixture, change):
    store, images = fixture
    job = queued(store, images)
    with store.tx() as db:
        if change == 'hidden':
            db.execute("UPDATE roster_publications SET withdrawn_at='now'")
        elif change == 'archived':
            db.execute("UPDATE seasons SET status='archived' WHERE id=1")
        else:
            db.execute("UPDATE manage_campaign_bindings SET cycle='2027-01'")
    assert not images.image_update_current(job)
    with pytest.raises(ImageConflict):
        images.plan_image_update(job, [])


def test_pending_native_confirmation_never_admits_a_step(fixture):
    store, images = fixture
    job = queued(store, images, pending=True)
    assert job['confirmation_pending']
    with pytest.raises(ImageConflict):
        images.plan_image_update(job, [])
    assert not images.begin_image_update_step(job, REQUEST, 'New clan')
    resolved = images.confirm_image_update(job, native())
    assert resolved['owner_token'] == job['owner_token'] and not resolved['confirmation_pending']
    assert resolved['announcement_message_id'] == ANNOUNCEMENT


def test_pending_no_announcement_finishes_without_a_delivery(fixture):
    store, images = fixture
    job = queued(store, images, pending=True)
    resolved = images.confirm_image_update(job, {'main': {}})
    assert resolved['state'] == 'complete'
    assert images.image_update_status(1, 'main') is None
    assert store.one('SELECT COUNT(*) n FROM roster_image_requests')['n'] == 0


def test_confirmed_empty_plan_keeps_truthful_completion_status(fixture):
    store, images = fixture
    job = queued(store, images)
    job = images.plan_image_update(job, [])
    images.finish_image_update(job)
    status = images.image_update_status(1, 'main')
    assert status['state'] == 'complete' and status['target_version'] == 1
    assert status['step'] == status['total'] == 0


def test_restart_preserves_unknown_outcome_and_never_replays(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None,
                 {'payload': {'allowed_mentions': {'parse': []}}}, 'publisher', image_update_job=job, announcement_channel=CHANNEL)
    images.recover_image_updates()
    assert images.image_update(1, 'main')['state'] == 'uncertain'
    assert images.pending_image_updates() == []
    assert not images.image_update_current(job)
    with pytest.raises(ImageConflict):
        images.resume_image_update(1, 'main', 1, 'sender')


def test_restart_before_any_step_can_reclaim_plan(fixture):
    store, images = fixture
    job = queued(store, images)
    images.recover_image_updates()
    replacement = images.claim_image_update(1, 'main', 1)
    assert replacement and replacement['owner_token'] != job['owner_token']
    assert not images.image_update_current(job)


def test_manual_failed_retry_rotates_only_failed_step(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    assert images.finish_image_update_step(job, 'failed', 'forbidden')['state'] == 'stopped'
    resumed = images.resume_image_update(1, 'main', 1, 'sender')
    assert resumed['actor_id'] == 'publisher'
    assert store.one("SELECT actor_id FROM roster_audit WHERE action='roster_image_update_retry'")['actor_id'] == 'sender'
    assert json.loads(resumed['plan_json'])[0]['request_id'] != REQUEST
    assert resumed['step'] == 0


def test_closing_transfer_is_atomic_and_keeps_the_message(fixture):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    frozen = {'name': 'New clan', 'payload': {'allowed_mentions': {'parse': []}}}
    receipt, acquired = images.claim_closing_conversion(job, '#P0Y', REQUEST, frozen)
    assert acquired and receipt['message_id'] == CLOSING
    assert images.closing_receipt(SEQUENCE)['status'] == 'posted'
    duplicate, acquired = images.claim_closing_conversion(job, '#P0Y', REQUEST, frozen)
    assert not acquired and duplicate['request_id'] == REQUEST
    images.finish_closing_conversion(job, receipt, 'posted', message_id=CLOSING)
    assert images.closing_receipt(SEQUENCE) is None
    assert images.current(1, 'main', '#P0Y')['message_id'] == CLOSING
    history = json.loads(store.one('SELECT receipt_json FROM roster_image_sequence_closing_history')['receipt_json'])
    assert history['status'] == 'converted_to_clan'
    assert history['message_id'] == CLOSING
    assert images.current(1, 'main', '#P0Y')['posted_version'] == 1


@pytest.mark.parametrize('status', ['failed', 'uncertain'])
def test_unconfirmed_conversion_preserves_closing_receipt(fixture, status):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    before = images.closing_receipt(SEQUENCE)
    receipt, _ = images.claim_closing_conversion(job, '#P0Y', REQUEST, {'payload': {'allowed_mentions': {'parse': []}}})
    images.finish_closing_conversion(job, receipt, status, error='offline')
    assert images.closing_receipt(SEQUENCE) == before
    assert store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'] == 0


def test_deleted_closing_allocates_one_replacement_and_archives(fixture):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    receipt, _ = images.claim_closing_conversion(job, '#P0Y', REQUEST, {'payload': {'allowed_mentions': {'parse': []}}})
    replacement = images.finish_closing_conversion(job, receipt, 'failed', deleted=True)
    assert replacement['message_id'] is None and replacement['request_id'] != REQUEST
    assert images.receipt(REQUEST)['replacement_request_id'] == replacement['request_id']
    assert images.closing_receipt(SEQUENCE) is None
    assert json.loads(store.one('SELECT receipt_json FROM roster_image_sequence_closing_history')['receipt_json'])['status'] == 'deleted_confirmed'
    with pytest.raises(ImageConflict):
        images.finish_closing_conversion(job, receipt, 'failed', deleted=True)


def test_closing_and_conversion_refuse_mentions(fixture):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    with pytest.raises(ImageConflict):
        images.claim_closing_conversion(job, '#P0Y', REQUEST, {'payload': {'allowed_mentions': {'parse': ['everyone']}}})
    with pytest.raises(ImageConflict):
        images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': ['roles']}})


def test_explicit_closing_retry_archives_failed_attempt(fixture):
    store, images = fixture
    job = queued(store, images, with_sequence=True)
    # Conversion consumes the old note before the final closing step is queued.
    job = images.plan_image_update(job, [dict(kind='closing', request_id=REQUEST, name='Closing')])
    with store.tx() as db:
        db.execute('DELETE FROM roster_image_sequence_closing')
    assert images.begin_image_update_step(job, REQUEST, 'Closing')
    receipt, acquired = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    assert acquired
    images.finish_image_update_closing(job, receipt, 'failed', error='rate limited', retry_after=1)
    images.finish_image_update_step(job, 'failed', 'rate limited')
    resumed = images.resume_image_update(1, 'main', 1, 'sender')
    replacement = images.claim_image_update(1, 'main', 1)
    nonce = json.loads(resumed['plan_json'])[0]['request_id']
    assert nonce != REQUEST
    assert images.begin_image_update_step(replacement, nonce, 'Closing')
    _, acquired = images.claim_image_update_closing(replacement, nonce, {'allowed_mentions': {'parse': []}})
    assert acquired
    assert store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'] == 1


def test_explicit_failed_conversion_retry_preserves_frozen_review(fixture):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    frozen = {'payload': {'allowed_mentions': {'parse': []}}}
    receipt, _ = images.claim_closing_conversion(job, '#P0Y', REQUEST, frozen)
    images.finish_closing_conversion(job, receipt, 'failed', error='rate limited')
    images.finish_image_update_step(job, 'failed', 'rate limited')
    images.resume_image_update(1, 'main', 1, 'sender')
    replacement = images.claim_image_update(1, 'main', 1)
    nonce = json.loads(replacement['plan_json'])[0]['request_id']
    assert images.begin_image_update_step(replacement, nonce, 'New clan')
    receipt, acquired = images.claim_closing_conversion(replacement, '#P0Y', nonce, frozen)
    assert acquired and receipt['message_id'] == CLOSING


def test_original_sequence_finishes_before_automatic_run(fixture):
    store, images = fixture
    with store.tx() as db:
        sequence(db)
        db.execute("UPDATE roster_image_sequences SET status='ready'")
        enqueue_image_updates(db, 1, 1, 'publisher')
    assert images.pending_image_updates() == []
    assert images.claim_image_update(1, 'main', 1) is None
    with store.tx() as db:
        db.execute("UPDATE roster_image_sequences SET status='complete'")
    assert len(images.pending_image_updates()) == 1
    assert images.claim_image_update(1, 'main', 1)


def test_auto_claim_requires_owner_step_mentions_and_saved_destination(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    frozen = {'payload': {'allowed_mentions': {'parse': []}}, 'name': 'New clan'}
    with pytest.raises(ImageConflict):
        images.claim(1, 'main', '#P0Y', 1, 'c' * 24, 'post', CHANNEL, None, frozen, 'publisher', image_update_job=job)
    with pytest.raises(ImageConflict):
        images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', '222222222222222222', None, frozen, 'publisher', image_update_job=job)
    with pytest.raises(ImageConflict):
        images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None, {'payload': {'allowed_mentions': {'parse': ['everyone']}}}, 'publisher', image_update_job=job)
    receipt, acquired = images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None, frozen, 'publisher', image_update_job=job, announcement_channel=CHANNEL)
    assert acquired and receipt['actor_id'] == 'publisher'


def test_owned_superseded_plan_cleanup_targets_exact_version(fixture):
    store, images = fixture
    old = queued(store, images)
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'new-publisher', native())
    assert images.image_update(1, 'main')['target_version'] == 2
    assert images.image_update(1, 'main', 1)['owner_token'] == old['owner_token']
    result = images.finish_image_update(old, 'superseded')
    assert result['state'] == 'superseded'
    assert images.image_update(1, 'main', 2)['state'] == 'queued'
    assert images.claim_image_update(1, 'main', 2)


def test_new_publish_does_not_hide_or_replay_ambiguous_closing(fixture):
    store, images = fixture
    job = queued(store, images, with_sequence=True)
    with store.tx() as db:
        db.execute('DELETE FROM roster_image_sequence_closing')
    job = images.plan_image_update(job, [dict(kind='closing', request_id=REQUEST, name='Closing')])
    assert images.begin_image_update_step(job, REQUEST, 'Closing')
    receipt, _ = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    images.finish_image_update_closing(job, receipt, 'uncertain', error='may have posted')
    images.finish_image_update_step(job, 'uncertain', 'may have posted')
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'new-publisher')
    assert images.image_update_status(1, 'main')['state'] == 'uncertain'
    assert images.image_update_status(1, 'main')['target_version'] == 1
    assert images.pending_image_updates() == []
    assert images.claim_image_update(1, 'main', 2) is None


def test_new_publication_before_claim_releases_only_owned_known_unsent_step(fixture):
    store, images = fixture
    old = planned(images, queued(store, images))
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'next', native())
    assert images.abandon_image_update_step(old, REQUEST)
    assert images.image_update(1, 'main', 1)['state'] == 'superseded'
    assert images.claim_image_update(1, 'main', 2)


def test_durable_receipt_cannot_be_abandoned_as_unsent(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None,
                 {'payload': {'allowed_mentions': {'parse': []}}}, 'publisher', image_update_job=job, announcement_channel=CHANNEL)
    assert not images.abandon_image_update_step(job, REQUEST)
    assert images.image_update(1, 'main', 1)['state'] == 'running'


def test_restart_after_confirmed_receipt_advances_without_resend(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    receipt, _ = images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None,
                 {'payload': {'allowed_mentions': {'parse': []}}}, 'publisher', image_update_job=job, announcement_channel=CHANNEL)
    images.finish(receipt, 'posted', ANNOUNCEMENT)
    images.recover_image_updates()
    recovered = images.image_update(1, 'main', 1)
    assert recovered['state'] == 'complete' and recovered['step'] == 1
    assert images.pending_image_updates() == []


def test_automatic_closing_reclaims_only_failed_known_unsent_receipt(fixture):
    store, images = fixture
    job = queued(store, images, with_sequence=True)
    with store.tx() as db:
        db.execute("UPDATE roster_image_sequence_closing SET status='failed',message_id=NULL,error='Publish superseded initial send'")
    original = images.closing_receipt(SEQUENCE)
    job = images.plan_image_update(job, [dict(kind='closing', request_id=REQUEST, name='Closing')])
    assert images.begin_image_update_step(job, REQUEST, 'Closing')
    replacement, acquired = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    assert acquired and replacement['request_id'] == REQUEST and replacement['message_id'] is None
    history = json.loads(store.one('SELECT receipt_json FROM roster_image_sequence_closing_history')['receipt_json'])
    assert history == original
    _, acquired = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    assert not acquired


@pytest.mark.parametrize(('status', 'message'), [('sending', None), ('uncertain', None), ('posted', CLOSING), ('failed', CLOSING)])
def test_closing_reclaim_preserves_unknown_or_known_message_receipt(fixture, status, message):
    store, images = fixture
    job = queued(store, images, with_sequence=True)
    job = images.plan_image_update(job, [dict(kind='closing', request_id=REQUEST, name='Closing')])
    assert images.begin_image_update_step(job, REQUEST, 'Closing')
    with store.tx() as db:
        db.execute('UPDATE roster_image_sequence_closing SET status=?,message_id=?', (status, message))
    original = images.closing_receipt(SEQUENCE)
    result, acquired = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    assert not acquired and result == original
    assert store.one('SELECT COUNT(*) n FROM roster_image_sequence_closing_history')['n'] == 0


def test_later_publish_can_retry_known_failed_closing_conversion(fixture):
    store, images = fixture
    old = planned(images, queued(store, images, with_sequence=True))
    frozen = {'name': 'Old revision', 'payload': {'allowed_mentions': {'parse': []}}}
    receipt, _ = images.claim_closing_conversion(old, '#P0Y', REQUEST, frozen)
    images.finish_closing_conversion(old, receipt, 'failed', error='Forbidden before write')
    images.finish_image_update_step(old, 'failed', 'Forbidden before write')
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'next-publisher')
    newest = images.claim_image_update(1, 'main', 2)
    nonce = 'd' * 24
    newest = images.plan_image_update(newest, [dict(kind='post', clan_tag='#P0Y', request_id=nonce, name='Current clan')])
    assert images.begin_image_update_step(newest, nonce, 'Current clan')
    receipt, acquired = images.claim_closing_conversion(newest, '#P0Y', nonce,
        {'name': 'Current revision', 'payload': {'allowed_mentions': {'parse': []}}})
    assert acquired and receipt['message_id'] == CLOSING and receipt['target_version'] == 2


def test_conversion_clears_only_proven_failed_prior_clan_mapping(fixture):
    store, images = fixture
    old = planned(images, queued(store, images, with_sequence=True))
    receipt, _ = images.claim_closing_conversion(old, '#P0Y', REQUEST, {'payload': {'allowed_mentions': {'parse': []}}})
    images.finish_closing_conversion(old, receipt, 'failed', error='Known rejection')
    images.finish_image_update_step(old, 'failed', 'Known rejection')
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'next-publisher')
    new = images.claim_image_update(1, 'main', 2)
    nonce = 'd' * 24
    new = images.plan_image_update(new, [dict(kind='post', clan_tag='#Q0Y', request_id=nonce, name='Replacement clan')])
    assert images.begin_image_update_step(new, nonce, 'Replacement clan')
    receipt, _ = images.claim_closing_conversion(new, '#Q0Y', nonce, {'payload': {'allowed_mentions': {'parse': []}}})
    images.finish_closing_conversion(new, receipt, 'posted', message_id=CLOSING)
    prior = images.current(1, 'main', '#P0Y')
    assert prior['status'] == 'dismissed' and prior['message_id'] is None
    assert images.receipt(REQUEST)['status'] == 'failed' and images.receipt(REQUEST)['message_id'] == CLOSING
    assert images.current(1, 'main', '#Q0Y')['message_id'] == CLOSING
    assert store.one("SELECT COUNT(*) n FROM roster_audit WHERE action='roster_image_failed_conversion_released'")['n'] == 1


def uncertain_image(store, images, *, conversion=False, extra_closing=False):
    job = queued(store, images, with_sequence=conversion)
    plan = [dict(kind='post', clan_tag='#P0Y', name='New clan', request_id=REQUEST)]
    if conversion:
        plan[0]['convert_closing'] = True
    if extra_closing:
        plan.append(dict(kind='closing', request_id='e' * 24, name='Closing'))
    job = images.plan_image_update(job, plan)
    assert images.begin_image_update_step(job, REQUEST, 'New clan')
    frozen = {'payload': {'allowed_mentions': {'parse': []}}, 'name': 'New clan'}
    if conversion:
        receipt, _ = images.claim_closing_conversion(job, '#P0Y', REQUEST, frozen)
        images.finish_closing_conversion(job, receipt, 'uncertain', error='Check Discord')
    else:
        receipt, _ = images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', CHANNEL, None, frozen, 'publisher', image_update_job=job, announcement_channel=CHANNEL)
        images.finish(receipt, 'uncertain', error='Check Discord')
    images.finish_image_update_step(job, 'uncertain', 'Check Discord')
    return job, receipt


def uncertain_closing(store, images):
    job = queued(store, images, with_sequence=True)
    with store.tx() as db:
        db.execute('DELETE FROM roster_image_sequence_closing')
    job = images.plan_image_update(job, [dict(kind='closing', request_id=REQUEST, name='Closing')])
    assert images.begin_image_update_step(job, REQUEST, 'Closing')
    receipt, _ = images.claim_image_update_closing(job, REQUEST, {'allowed_mentions': {'parse': []}})
    images.finish_image_update_closing(job, receipt, 'uncertain', error='Check Discord')
    images.finish_image_update_step(job, 'uncertain', 'Check Discord')
    return job


def test_manual_confirmed_replacement_advances_exact_unknown_step_without_replay(fixture):
    store, images = fixture
    uncertain_image(store, images)
    frozen = {'payload': {'allowed_mentions': {'parse': []}}, 'name': 'New clan'}
    receipt, acquired = images.claim(1, 'main', '#P0Y', 1, 'd' * 24, 'post', CHANNEL, None, frozen, 'manual-sender', confirm_duplicate=True, announcement_channel=CHANNEL)
    assert acquired
    images.finish(receipt, 'posted', ANNOUNCEMENT)
    assert images.reconcile_image_updates(1, 'main') == 1
    assert images.image_update(1, 'main', 1)['state'] == 'complete'
    assert images.image_update(1, 'main', 1)['step'] == 1
    assert images.image_update(1, 'main', 1)['actor_id'] == 'publisher'
    assert images.reconcile_image_updates() == 0
    assert images.pending_image_updates() == []


def test_manual_failed_replacement_stops_and_requires_explicit_retry(fixture):
    store, images = fixture
    uncertain_image(store, images)
    frozen = {'payload': {'allowed_mentions': {'parse': []}}, 'name': 'New clan'}
    receipt, _ = images.claim(1, 'main', '#P0Y', 1, 'd' * 24, 'post', CHANNEL, None, frozen, 'manual-sender', confirm_duplicate=True, announcement_channel=CHANNEL)
    images.finish(receipt, 'failed', error='Known rejected send')
    assert images.reconcile_image_updates() == 1
    assert images.image_update(1, 'main')['state'] == 'stopped'
    assert images.pending_image_updates() == []


def test_reconciliation_keeps_genuine_unknown_blocked(fixture):
    store, images = fixture
    uncertain_image(store, images)
    assert images.reconcile_image_updates() == 0
    assert images.image_update_status(1, 'main')['state'] == 'uncertain'
    assert images.pending_image_updates() == []


def test_manual_same_message_conversion_archives_closing_and_continues(fixture):
    store, images = fixture
    uncertain_image(store, images, conversion=True, extra_closing=True)
    frozen = {'payload': {'allowed_mentions': {'parse': []}}, 'name': 'New clan'}
    receipt, _ = images.claim(1, 'main', '#P0Y', 1, 'd' * 24, 'update', CHANNEL, CLOSING, frozen, 'manual-sender')
    images.finish(receipt, 'posted', CLOSING)
    assert images.reconcile_image_updates() == 1
    assert images.closing_receipt(SEQUENCE) is None
    job = images.image_update(1, 'main', 1)
    assert job['state'] == 'queued' and job['step'] == 1
    archived = json.loads(store.one('SELECT receipt_json FROM roster_image_sequence_closing_history')['receipt_json'])
    assert archived['status'] == 'converted_to_clan' and archived['message_id'] == CLOSING


def test_newer_manual_conversion_confirmation_never_replays_old_version(fixture):
    store, images = fixture
    uncertain_image(store, images, conversion=True, extra_closing=True)
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'new-publisher')
    receipt, _ = images.claim(1, 'main', '#P0Y', 2, 'd' * 24, 'update', CHANNEL, CLOSING,
        {'payload': {'allowed_mentions': {'parse': []}}}, 'manual-sender')
    images.finish(receipt, 'posted', CLOSING)
    assert images.reconcile_image_updates() == 1
    assert images.image_update(1, 'main', 1)['state'] == 'superseded'
    assert images.closing_receipt(SEQUENCE) is None
    assert images.claim_image_update(1, 'main', 2)


def test_manual_dismissal_of_removed_unknown_post_releases_old_intent(fixture):
    store, images = fixture
    uncertain_image(store, images)
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'new-publisher', native())
    images.dismiss(1, 'main', '#P0Y', 2, 'manual-sender')
    assert images.reconcile_image_updates() == 1
    assert images.image_update(1, 'main', 1)['state'] == 'superseded'
    assert images.claim_image_update(1, 'main', 2)


def test_unknown_closing_requires_exact_opaque_explicit_recovery(fixture):
    store, images = fixture
    uncertain_closing(store, images)
    status = images.image_update_status(1, 'main')
    assert status['closing_recovery_required'] and len(status['recovery_revision']) == 64
    assert REQUEST not in json.dumps(status) and CHANNEL not in json.dumps(status)
    with pytest.raises(ImageConflict):
        images.recover_image_update_closing(1, 'main', 1, 'manual-sender', status['recovery_revision'], False)
    with pytest.raises(ImageConflict):
        images.recover_image_update_closing(1, 'main', 1, 'manual-sender', '0' * 64)
    recovered = images.recover_image_update_closing(1, 'main', 1, 'manual-sender', status['recovery_revision'])
    assert recovered['state'] == 'queued' and recovered['actor_id'] == 'publisher'
    assert json.loads(recovered['plan_json'])[0]['request_id'] != REQUEST
    assert images.closing_receipt(SEQUENCE) is None
    archive = json.loads(store.one('SELECT receipt_json FROM roster_image_sequence_closing_history')['receipt_json'])
    assert archive['status'] == 'uncertain_checked_for_replacement'
    assert archive['checked_by'] == 'manual-sender'
    with pytest.raises(ImageConflict):
        images.recover_image_update_closing(1, 'main', 1, 'manual-sender', status['recovery_revision'])


def test_unknown_old_closing_recovery_unblocks_only_newest_intent(fixture):
    store, images = fixture
    uncertain_closing(store, images)
    old_revision = images.image_update_status(1, 'main')['recovery_revision']
    with store.tx() as db:
        publication(db, 2)
        enqueue_image_updates(db, 1, 2, 'new-publisher')
    with pytest.raises(ImageConflict):
        images.recover_image_update_closing(1, 'main', 1, 'manual-sender', old_revision)
    latest_review = images.image_update_status(1, 'main')['recovery_revision']
    recovered = images.recover_image_update_closing(1, 'main', 1, 'manual-sender', latest_review)
    assert recovered['state'] == 'superseded'
    assert images.claim_image_update(1, 'main', 2)


@pytest.mark.parametrize('change', ['hidden', 'archived'])
def test_closing_recovery_rejects_hidden_or_archived_publication(fixture, change):
    store, images = fixture
    uncertain_closing(store, images)
    revision = images.image_update_status(1, 'main')['recovery_revision']
    with store.tx() as db:
        if change == 'hidden':
            db.execute("UPDATE roster_publications SET withdrawn_at='now'")
        else:
            db.execute("UPDATE seasons SET status='archived' WHERE id=1")
    assert not images.image_update_status(1, 'main')['closing_recovery_required']
    with pytest.raises(ImageConflict):
        images.recover_image_update_closing(1, 'main', 1, 'manual-sender', revision)


def test_deleted_conversion_persists_plain_replacement_for_failed_retry(fixture):
    store, images = fixture
    job = planned(images, queued(store, images, with_sequence=True))
    frozen = {'payload': {'allowed_mentions': {'parse': []}}}
    receipt, _ = images.claim_closing_conversion(job, '#P0Y', REQUEST, frozen)
    replacement = images.finish_closing_conversion(job, receipt, 'failed', deleted=True)
    step = json.loads(images.image_update(1, 'main')['plan_json'])[0]
    assert step['convert_closing'] is False and step['request_id'] == replacement['request_id']
    images.finish(replacement, 'failed', error='Discord rate limit', retry_after=1)
    images.finish_image_update_step(job, 'failed', 'Discord rate limit')
    resumed = images.resume_image_update(1, 'main', 1, 'manual-sender')
    step = json.loads(resumed['plan_json'])[0]
    assert step['convert_closing'] is False and step['previous_request_id'] == replacement['request_id']
    assert images.closing_receipt(SEQUENCE) is None


def test_legacy_auto_post_uses_shared_resolved_destination(fixture):
    store, images = fixture
    job = planned(images, queued(store, images))
    alternate = '222222222222222222'
    frozen = {'payload': {'allowed_mentions': {'parse': []}}}
    with pytest.raises(ImageConflict):
        images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', alternate, None, frozen, 'publisher', image_update_job=job)
    _, acquired = images.claim(1, 'main', '#P0Y', 1, REQUEST, 'post', alternate, None, frozen, 'publisher', image_update_job=job, announcement_channel=alternate)
    assert acquired
