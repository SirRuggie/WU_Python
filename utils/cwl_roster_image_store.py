"""Storage owner for global image destinations and per-clan delivery receipts."""
import json
import re
import secrets
import hashlib

SCHEMA = """
CREATE TABLE IF NOT EXISTS announcement_test_settings (
 id INTEGER PRIMARY KEY CHECK(id=1),
 channel_id TEXT NOT NULL, channel_name TEXT NOT NULL,
 revision INTEGER NOT NULL, configured_by TEXT NOT NULL,
 configured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS roster_image_channels (
 pool TEXT PRIMARY KEY CHECK(pool IN ('main','lazy')),
 channel_id TEXT NOT NULL, channel_name TEXT NOT NULL,
 configured_by TEXT NOT NULL, configured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS roster_image_posts (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 pool TEXT NOT NULL CHECK(pool IN ('main','lazy')), clan_tag TEXT NOT NULL,
 channel_id TEXT NOT NULL, message_id TEXT, posted_version INTEGER,
 status TEXT NOT NULL CHECK(status IN ('sending','posted','failed','uncertain','dropped','dismissed')),
 request_id TEXT NOT NULL, error TEXT, posted_by TEXT NOT NULL,
 posted_at TEXT, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(season_id,pool,clan_tag)
);
CREATE TABLE IF NOT EXISTS roster_image_requests (
 request_id TEXT PRIMARY KEY, operation TEXT NOT NULL CHECK(operation IN ('post','update','drop')),
 season_id INTEGER NOT NULL REFERENCES seasons(id), pool TEXT NOT NULL CHECK(pool IN ('main','lazy')),
 clan_tag TEXT NOT NULL, target_version INTEGER NOT NULL, channel_id TEXT NOT NULL, message_id TEXT,
 payload_json TEXT NOT NULL, status TEXT NOT NULL, error TEXT, retry_after REAL, actor_id TEXT NOT NULL,
 replacement_request_id TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS roster_image_test_sequences (
 request_id TEXT PRIMARY KEY,
 season_id INTEGER NOT NULL REFERENCES seasons(id), pool TEXT NOT NULL,
 target_version INTEGER NOT NULL, channel_id TEXT NOT NULL, actor_id TEXT NOT NULL,
 plan_json TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('ready','sending','failed','uncertain','complete')),
 next_step INTEGER NOT NULL DEFAULT 0, error TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS roster_image_test_receipts (
 request_id TEXT NOT NULL REFERENCES roster_image_test_sequences(request_id),
 step INTEGER NOT NULL, nonce TEXT NOT NULL UNIQUE, message_id TEXT,
 status TEXT NOT NULL CHECK(status IN ('sending','posted','failed','uncertain')),
 error TEXT, PRIMARY KEY(request_id,step)
);

CREATE TABLE IF NOT EXISTS roster_image_sequences (
 sequence_id TEXT PRIMARY KEY,
 season_id INTEGER NOT NULL REFERENCES seasons(id),
 pool TEXT NOT NULL CHECK(pool IN ('main','lazy')),
 cycle TEXT NOT NULL, target_version INTEGER NOT NULL,
 generation TEXT NOT NULL, channel_id TEXT NOT NULL, actor_id TEXT NOT NULL,
 plan_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'awaiting_announcement'
   CHECK(status IN ('awaiting_announcement','ready','stopped','complete')),
 announcement_message_id TEXT, error TEXT, resume_requested INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(season_id,pool), UNIQUE(cycle,pool)
);

CREATE TABLE IF NOT EXISTS roster_image_sequence_assumptions (
 sequence_id TEXT PRIMARY KEY REFERENCES roster_image_sequences(sequence_id),
 actor_id TEXT NOT NULL, assumed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 native_receipt_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roster_image_sequence_closing (
 sequence_id TEXT PRIMARY KEY REFERENCES roster_image_sequences(sequence_id),
 request_id TEXT NOT NULL UNIQUE, channel_id TEXT NOT NULL,
 payload_json TEXT NOT NULL, message_id TEXT,
 status TEXT NOT NULL CHECK(status IN ('sending','posted','failed','uncertain')),
 error TEXT, retry_after REAL,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS roster_image_sequence_archives (
 season_id INTEGER NOT NULL, pool TEXT NOT NULL, deleted_message_id TEXT NOT NULL,
 sequence_json TEXT, closing_json TEXT, posts_json TEXT NOT NULL,
 actor_id TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(season_id,pool,deleted_message_id)
);

CREATE TABLE IF NOT EXISTS roster_image_sequence_closing_history (
 request_id TEXT PRIMARY KEY, sequence_id TEXT NOT NULL,
 receipt_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roster_image_update_intents (
 season_id INTEGER NOT NULL REFERENCES seasons(id),
 pool TEXT NOT NULL CHECK(pool IN ('main','lazy')),
 target_version INTEGER NOT NULL,
 cycle TEXT NOT NULL, sequence_id TEXT,
 announcement_message_id TEXT, channel_id TEXT, actor_id TEXT NOT NULL,
 confirmation_pending INTEGER NOT NULL DEFAULT 0 CHECK(confirmation_pending IN (0,1)),
 state TEXT NOT NULL DEFAULT 'queued'
  CHECK(state IN ('queued','running','stopped','uncertain','complete','superseded')),
 owner_token TEXT, plan_json TEXT, step INTEGER NOT NULL DEFAULT 0,
 total INTEGER NOT NULL DEFAULT 0, current_clan TEXT, current_request_id TEXT,
 error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(season_id,pool,target_version)
);
CREATE INDEX IF NOT EXISTS roster_image_updates_pending
 ON roster_image_update_intents(state,season_id,pool,target_version);

"""


def migrate(db):
    """Extend the existing CHECK constraint without changing saved delivery data."""
    if 'replacement_request_id' not in {row[1] for row in db.execute('PRAGMA table_info(roster_image_requests)')}:
        db.execute('ALTER TABLE roster_image_requests ADD COLUMN replacement_request_id TEXT')
    if 'resume_requested' not in {row[1] for row in db.execute('PRAGMA table_info(roster_image_sequences)')}:
        db.execute('ALTER TABLE roster_image_sequences ADD COLUMN resume_requested INTEGER NOT NULL DEFAULT 0')
    if 'error' not in {row[1] for row in db.execute('PRAGMA table_info(roster_image_sequences)')}:
        db.execute('ALTER TABLE roster_image_sequences ADD COLUMN error TEXT')
    sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='roster_image_posts'").fetchone()['sql']
    if "'dismissed'" in sql:
        return
    with db:
        db.execute('SAVEPOINT image_status_migration')
        try:
            db.execute(sql.replace('roster_image_posts', 'roster_image_posts_migrate', 1)
                       .replace("'dropped'", "'dropped','dismissed'"))
            db.execute('INSERT INTO roster_image_posts_migrate SELECT * FROM roster_image_posts')
            db.execute('DROP TABLE roster_image_posts')
            db.execute('ALTER TABLE roster_image_posts_migrate RENAME TO roster_image_posts')
            db.execute('RELEASE image_status_migration')
        except Exception:
            db.execute('ROLLBACK TO image_status_migration')
            db.execute('RELEASE image_status_migration')
            raise


def has_active_image_message(row):
    """A new post must never replace a known, non-dropped message."""
    return bool(row and row['message_id'] and row['status'] != 'dropped')


def announced_image_pools(db, sid, native_announcements=None, *, for_publish=False):
    """Return confirmed destinations for this season's bound modern CWL month."""
    season = db.execute('SELECT status FROM seasons WHERE id=?', (sid,)).fetchone()
    binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (sid,)).fetchone()
    if not season or season['status'] != 'draft' or not binding or binding['cycle'] < '2026-12':
        return {}
    latest = db.execute('SELECT withdrawn_at FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
    if latest and latest['withdrawn_at'] and not for_publish:
        return {}
    cycle = binding['cycle']
    confirmed = {}
    for pool in ('main', 'lazy'):
        sequence = db.execute('SELECT * FROM roster_image_sequences WHERE season_id=? AND pool=? AND cycle=?', (sid, pool, cycle)).fetchone()
        if (sequence and re.fullmatch(r'\d{15,22}', str(sequence['announcement_message_id'] or ''))
                and re.fullmatch(r'\d{15,22}', sequence['channel_id'])):
            confirmed[pool] = {'cycle': cycle, 'sequence_id': sequence['sequence_id'],
                               'announcement_message_id': sequence['announcement_message_id'],
                               'channel_id': sequence['channel_id']}
            continue
        native = (native_announcements or {}).get(pool) or {}
        receipt = native.get('receipt') or {}
        message = str(receipt.get('message_id') or '')
        channel = str(receipt.get('channel_id') or '')
        if (native.get('status') == 'sent' and receipt.get('status') == 'sent'
                and receipt.get('occurrence_id') == f'{cycle}|roster|{pool}'
                and re.fullmatch(r'\d{15,22}', message) and re.fullmatch(r'\d{15,22}', channel)
                and native.get('cycle', cycle) == cycle and native.get('pool', pool) == pool
                and str(native.get('channel_id') or channel) == channel):
            confirmed[pool] = {'cycle': cycle, 'sequence_id': None,
                               'announcement_message_id': message, 'channel_id': channel}
    return confirmed


def enqueue_image_updates(db, sid, version, actor, native_announcements=None, *, confirmation_pending=False):
    """Save publication effects in the publication transaction, before any worker."""
    destinations = announced_image_pools(db, sid, native_announcements)
    if confirmation_pending:
        binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (sid,)).fetchone()
        season = db.execute('SELECT status FROM seasons WHERE id=?', (sid,)).fetchone()
        if binding and binding['cycle'] >= '2026-12' and season and season['status'] == 'draft':
            pending_pools = ('main', 'lazy') if confirmation_pending is True else confirmation_pending
            for pool in pending_pools:
                if pool not in ('main', 'lazy'):
                    raise ImageConflict('Invalid announcement pool')
                destinations.setdefault(pool, {'cycle': binding['cycle'], 'sequence_id': None,
                                              'announcement_message_id': None, 'channel_id': None})
    queued = []
    for pool, destination in destinations.items():
        pending = destination['announcement_message_id'] is None
        db.execute("UPDATE roster_image_update_intents SET state='superseded',updated_at=CURRENT_TIMESTAMP "
                   "WHERE season_id=? AND pool=? AND target_version<? AND state='queued'",
                   (sid, pool, version))
        inserted = db.execute('INSERT OR IGNORE INTO roster_image_update_intents '
            '(season_id,pool,target_version,cycle,sequence_id,announcement_message_id,channel_id,actor_id,confirmation_pending) '
            'VALUES(?,?,?,?,?,?,?,?,?)',
            (sid, pool, version, destination['cycle'], destination['sequence_id'],
             destination['announcement_message_id'], destination['channel_id'], str(actor), int(pending)))
        if inserted.rowcount:
            db.execute('INSERT INTO roster_audit(season_id,actor_id,action,after_json) VALUES(?,?,?,?)',
                       (sid, str(actor), 'roster_image_update_queued', json.dumps({'pool': pool, 'version': version,
                                                                              'confirmation_pending': pending})))
        queued.append(pool)
    return sorted(queued)


class RosterImageStore:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _update_key(job):
        return (job['season_id'], job['pool'], job['target_version'])

    @staticmethod
    def _update_row(db, job):
        return db.execute('SELECT * FROM roster_image_update_intents WHERE season_id=? AND pool=? AND target_version=?',
                          RosterImageStore._update_key(job)).fetchone()

    @staticmethod
    def _update_current(db, job):
        row = RosterImageStore._update_row(db, job)
        season = db.execute('SELECT status FROM seasons WHERE id=?', (job['season_id'],)).fetchone()
        publication = db.execute('SELECT version,withdrawn_at FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1', (job['season_id'],)).fetchone()
        binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (job['season_id'],)).fetchone()
        newest = db.execute('SELECT MAX(target_version) FROM roster_image_update_intents WHERE season_id=? AND pool=?',
                            (job['season_id'], job['pool'])).fetchone()[0]
        return bool(row and row['state'] == 'running' and row['owner_token'] == job.get('owner_token')
                    and season and season['status'] == 'draft' and publication
                    and publication['withdrawn_at'] is None and publication['version'] == job['target_version']
                    and binding and binding['cycle'] == row['cycle'] and newest == job['target_version'])

    def image_update_current(self, job):
        with self.store.read() as db:
            return self._update_current(db, job)

    def image_update(self, sid, pool, version=None):
        with self.store.read() as db:
            if version is None:
                row = db.execute('SELECT * FROM roster_image_update_intents WHERE season_id=? AND pool=? ORDER BY target_version DESC LIMIT 1', (sid, pool)).fetchone()
            else:
                row = self._update_row(db, {'season_id': sid, 'pool': pool, 'target_version': version})
            return dict(row) if row else None

    def image_updates(self, sid):
        return {pool: job for pool in ('main', 'lazy') if (job := self.image_update(sid, pool)) is not None}

    def image_update_status(self, sid, pool):
        with self.store.read() as db:
            job = self._uncertain_update(db, sid, pool)
            if job is None:
                job = db.execute('SELECT * FROM roster_image_update_intents WHERE season_id=? AND pool=? ORDER BY target_version DESC LIMIT 1', (sid, pool)).fetchone()
            job = dict(job) if job else None
            recovery = self._closing_recovery(db, job) if job else None
        if not job or job['state'] == 'superseded':
            return None
        if job['state'] == 'complete' and not job['announcement_message_id']:
            return None
        return {key: job[key] for key in ('state', 'target_version', 'step', 'total', 'current_clan', 'error')} | {
            'confirmation_pending': bool(job['confirmation_pending']),
            'closing_recovery_required': recovery is not None,
            'recovery_revision': recovery['revision'] if recovery else None,
        }

    @staticmethod
    def _uncertain_update(db, sid, pool):
        return db.execute("SELECT j.* FROM roster_image_update_intents j WHERE j.season_id=? AND j.pool=? "
            "AND j.state='uncertain' AND (EXISTS(SELECT 1 FROM roster_image_posts r WHERE r.season_id=j.season_id AND r.pool=j.pool AND r.status IN ('sending','uncertain')) "
            "OR EXISTS(SELECT 1 FROM roster_image_sequence_closing c WHERE c.sequence_id=j.sequence_id AND c.status IN ('sending','uncertain'))) "
            'ORDER BY j.target_version DESC LIMIT 1', (sid, pool)).fetchone()

    @staticmethod
    def _unresolved_delivery(db, sid, pool):
        return bool(db.execute("SELECT 1 FROM roster_image_posts WHERE season_id=? AND pool=? AND status IN ('sending','uncertain')", (sid, pool)).fetchone()
            or db.execute("SELECT 1 FROM roster_image_sequence_closing c JOIN roster_image_sequences s USING(sequence_id) WHERE s.season_id=? AND s.pool=? AND c.status IN ('sending','uncertain')", (sid, pool)).fetchone())

    def pending_image_updates(self):
        with self.store.read() as db:
            return [dict(row) for row in db.execute("SELECT q.* FROM roster_image_update_intents q WHERE q.state='queued' "
                'AND q.target_version=(SELECT MAX(n.target_version) FROM roster_image_update_intents n WHERE n.season_id=q.season_id AND n.pool=q.pool) '
                "AND NOT EXISTS(SELECT 1 FROM roster_image_update_intents r WHERE r.season_id=q.season_id AND r.pool=q.pool AND r.state='running') "
                "AND NOT EXISTS(SELECT 1 FROM roster_image_sequences s WHERE s.season_id=q.season_id AND s.pool=q.pool AND s.status IN ('ready','awaiting_announcement')) "
                'ORDER BY q.created_at,q.season_id,q.pool') if not self._unresolved_delivery(db, row['season_id'], row['pool'])]

    def claim_image_update(self, sid, pool, version):
        job = {'season_id': sid, 'pool': pool, 'target_version': version}
        with self.store.tx() as db:
            row = self._update_row(db, job)
            if not row or row['state'] != 'queued':
                return None
            if db.execute("SELECT 1 FROM roster_image_update_intents WHERE season_id=? AND pool=? AND state='running'", (sid, pool)).fetchone():
                return None
            if db.execute("SELECT 1 FROM roster_image_sequences WHERE season_id=? AND pool=? AND status IN ('ready','awaiting_announcement')", (sid, pool)).fetchone():
                return None
            if self._unresolved_delivery(db, sid, pool):
                return None
            token = secrets.token_hex(12)
            db.execute("UPDATE roster_image_update_intents SET state='running',owner_token=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=? AND state='queued'", (token, sid, pool, version))
            job['owner_token'] = token
            if not self._update_current(db, job):
                db.execute("UPDATE roster_image_update_intents SET state='superseded',owner_token=NULL,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?", (sid, pool, version))
                return None
            return dict(self._update_row(db, job))

    @staticmethod
    def _closing_recovery(db, job):
        if not job or job['state'] != 'uncertain' or not job['sequence_id'] or not job['plan_json']:
            return None
        plan = json.loads(job['plan_json'])
        if job['step'] >= len(plan) or plan[job['step']]['kind'] != 'closing':
            return None
        receipt = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (job['sequence_id'],)).fetchone()
        if (not receipt or receipt['status'] != 'uncertain' or receipt['message_id']
                or receipt['request_id'] != plan[job['step']]['request_id']
                or receipt['channel_id'] != job['channel_id']):
            return None
        season = db.execute('SELECT status FROM seasons WHERE id=?', (job['season_id'],)).fetchone()
        publication = db.execute('SELECT version,withdrawn_at FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1', (job['season_id'],)).fetchone()
        binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (job['season_id'],)).fetchone()
        if (not season or season['status'] != 'draft' or not publication or publication['withdrawn_at']
                or not binding or binding['cycle'] != job['cycle']):
            return None
        revision = hashlib.sha256(json.dumps({'job': dict(job), 'receipt': dict(receipt),
            'publication': dict(publication), 'cycle': binding['cycle']}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return {'revision': revision, 'receipt': dict(receipt), 'publication_version': publication['version']}

    def recover_image_update_closing(self, sid, pool, version, actor, revision, confirm_duplicate=True):
        """Explicit check-first consent releases one unknown closing for replacement."""
        if confirm_duplicate is not True or not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{64}', revision):
            raise ImageConflict('Check Discord and confirm the closing note before posting again')
        job = {'season_id': sid, 'pool': pool, 'target_version': version}
        with self.store.tx() as db:
            row = self._update_row(db, job)
            recovery = self._closing_recovery(db, row)
            if not recovery or not secrets.compare_digest(recovery['revision'], revision):
                raise ImageConflict('The closing note or publication changed; review again')
            receipt = recovery['receipt']
            archived = {**receipt, 'status': 'uncertain_checked_for_replacement', 'checked_by': str(actor)}
            db.execute('INSERT INTO roster_image_sequence_closing_history(request_id,sequence_id,receipt_json) VALUES(?,?,?)',
                       (receipt['request_id'], row['sequence_id'], json.dumps(archived, sort_keys=True)))
            db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=? AND request_id=?', (row['sequence_id'], receipt['request_id']))
            plan = json.loads(row['plan_json'])
            plan[row['step']]['previous_request_id'] = plan[row['step']]['request_id']
            plan[row['step']]['request_id'] = secrets.token_hex(12)
            newest = db.execute('SELECT MAX(target_version) FROM roster_image_update_intents WHERE season_id=? AND pool=?', (sid, pool)).fetchone()[0]
            state = 'queued' if newest == version == recovery['publication_version'] else 'superseded'
            db.execute('UPDATE roster_image_update_intents SET state=?,plan_json=?,owner_token=NULL,current_request_id=NULL,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                       (state, json.dumps(plan, sort_keys=True), sid, pool, version))
            db.execute('INSERT INTO roster_audit(season_id,actor_id,action,after_json) VALUES(?,?,?,?)',
                       (sid, str(actor), 'roster_image_update_closing_recovery', json.dumps({'pool': pool, 'version': version,
                        'request_id': receipt['request_id'], 'publisher': row['actor_id'], 'newest_version': recovery['publication_version']})))
            return dict(self._update_row(db, job))

    def reconcile_image_updates(self, sid=None, pool=None):
        """Advance unknown steps only from a confirmed current manual receipt."""
        query = "SELECT * FROM roster_image_update_intents WHERE state='uncertain'"
        parameters = []
        if sid is not None:
            query += ' AND season_id=?'
            parameters.append(sid)
        if pool is not None:
            query += ' AND pool=?'
            parameters.append(pool)
        changed = 0
        with self.store.tx() as db:
            for job in db.execute(query, parameters).fetchall():
                if not job['plan_json']:
                    continue
                plan = json.loads(job['plan_json'])
                if job['step'] >= len(plan):
                    continue
                step = plan[job['step']]
                confirmed = self._recovered_update_receipt(db, job, step)
                if not confirmed:
                    continue
                status, receipt, post = confirmed
                successful = status in ('posted', 'dropped', 'dismissed')
                if successful and step.get('convert_closing'):
                    original = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (step['request_id'],)).fetchone()
                    closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (job['sequence_id'],)).fetchone()
                    if (original and closing and closing['status'] == 'posted'
                            and closing['message_id'] == original['message_id']
                            and closing['channel_id'] == original['channel_id']):
                        replacement_message = post['message_id'] if post and post['message_id'] != closing['message_id'] else None
                        self._archive_update_closing(db, job, original, replacement_message=replacement_message)
                next_step = job['step'] + int(successful)
                latest = db.execute('SELECT version,withdrawn_at FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1', (job['season_id'],)).fetchone()
                season = db.execute('SELECT status FROM seasons WHERE id=?', (job['season_id'],)).fetchone()
                binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (job['season_id'],)).fetchone()
                newest = db.execute('SELECT MAX(target_version) FROM roster_image_update_intents WHERE season_id=? AND pool=?', (job['season_id'], job['pool'])).fetchone()[0]
                visible_latest = bool(latest and latest['version'] == job['target_version'] == newest
                    and not latest['withdrawn_at'] and season and season['status'] == 'draft'
                    and binding and binding['cycle'] == job['cycle'])
                if not visible_latest:
                    state = 'superseded'
                elif successful:
                    state = 'complete' if next_step == job['total'] else 'queued'
                else:
                    state = 'stopped'
                error = None if successful else 'The checked delivery failed; select Retry when ready'
                db.execute('UPDATE roster_image_update_intents SET state=?,step=?,owner_token=NULL,current_request_id=NULL,error=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=? AND state=\'uncertain\'',
                           (state, next_step, error, *self._update_key(job)))
                db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,after_json) VALUES(?,?,?,?,?)',
                           (job['season_id'], step.get('clan_tag') or None, job['actor_id'], 'roster_image_update_reconciled',
                            json.dumps({'pool': job['pool'], 'version': job['target_version'], 'status': status,
                                        'request_id': receipt['request_id'], 'manual_actor': receipt.get('actor_id')})))
                changed += 1
        return changed

    @staticmethod
    def _recovered_update_receipt(db, job, step):
        if step['kind'] == 'closing':
            closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=? AND request_id=?', (job['sequence_id'], step['request_id'])).fetchone()
            if closing and closing['status'] in ('posted', 'failed'):
                if closing['status'] == 'posted' and not closing['message_id']:
                    return None
                return closing['status'], dict(closing), None
            return None
        post = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=? AND clan_tag=?', (job['season_id'], job['pool'], step['clan_tag'])).fetchone()
        if not post or post['status'] not in ('posted', 'dropped', 'dismissed', 'failed'):
            return None
        receipt = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (post['request_id'],)).fetchone()
        if (not receipt or receipt['season_id'] != job['season_id'] or receipt['pool'] != job['pool']
                or receipt['clan_tag'] != step['clan_tag'] or receipt['target_version'] < job['target_version']):
            return None
        if post['status'] == 'dismissed':
            if receipt['operation'] != 'post' or post['message_id']:
                return None
        elif (receipt['status'] != post['status'] or
              post['status'] in ('posted', 'dropped') and
              (type(post['posted_version']) is not int or post['posted_version'] < job['target_version'])):
            return None
        if post['status'] == 'posted' and not post['message_id']:
            return None
        if post['status'] == 'dropped' and step['kind'] != 'drop':
            return None
        return post['status'], dict(receipt), dict(post)

    def confirm_image_update(self, job, native_announcements):
        """Resolve an unavailable publication-time read before any external effect."""
        with self.store.tx() as db:
            if not self._update_current(db, job):
                raise ImageConflict('A newer publication superseded this image update')
            destination = announced_image_pools(db, job['season_id'], native_announcements).get(job['pool'])
            if destination is None:
                db.execute("UPDATE roster_image_update_intents SET state='complete',confirmation_pending=0,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?", self._update_key(job))
            else:
                db.execute('UPDATE roster_image_update_intents SET sequence_id=?,announcement_message_id=?,channel_id=?,confirmation_pending=0,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                           (destination['sequence_id'], destination['announcement_message_id'], destination['channel_id'], *self._update_key(job)))
            return dict(self._update_row(db, job))

    def plan_image_update(self, job, plan):
        if not isinstance(plan, list):
            raise ImageConflict('Invalid image update plan')
        if any(not isinstance(step, dict) or step.get('kind') not in ('post', 'update', 'drop', 'closing')
               or not re.fullmatch(r'[a-f0-9]{24}', step.get('request_id', '')) for step in plan):
            raise ImageConflict('Invalid image update step')
        frozen = json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False)
        with self.store.tx() as db:
            if not self._update_current(db, job):
                raise ImageConflict('A newer publication superseded this image update')
            row = self._update_row(db, job)
            if row['confirmation_pending']:
                raise ImageConflict('Announcement confirmation is unavailable')
            if row['plan_json'] and row['plan_json'] != frozen:
                raise ImageConflict('Image update plan is already frozen')
            db.execute('UPDATE roster_image_update_intents SET plan_json=?,total=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                       (frozen, len(plan), *self._update_key(job)))
            return dict(self._update_row(db, job))

    def begin_image_update_step(self, job, request_id, clan):
        with self.store.tx() as db:
            if not self._update_current(db, job):
                return False
            row = self._update_row(db, job)
            if row['current_request_id'] or row['confirmation_pending'] or row['plan_json'] is None:
                return False
            plan = json.loads(row['plan_json'])
            if row['step'] >= len(plan) or plan[row['step']]['request_id'] != request_id:
                return False
            db.execute('UPDATE roster_image_update_intents SET current_request_id=?,current_clan=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                       (request_id, clan, *self._update_key(job)))
            return True

    def finish_image_update_step(self, job, status, error=None):
        if status not in ('posted', 'dropped', 'failed', 'uncertain'):
            raise ImageConflict('Invalid image update result')
        with self.store.tx() as db:
            row = self._update_row(db, job)
            if not row or row['state'] != 'running' or row['owner_token'] != job.get('owner_token') or not row['current_request_id']:
                raise ImageConflict('The image update step changed')
            successful = status in ('posted', 'dropped')
            step = row['step'] + int(successful)
            state = ('complete' if step == row['total'] else 'running') if successful else 'uncertain' if status == 'uncertain' else 'stopped'
            if successful and not self._update_current(db, job):
                state = 'superseded'
            db.execute('UPDATE roster_image_update_intents SET state=?,step=?,error=?,current_request_id=NULL,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                       (state, step, error, *self._update_key(job)))
            return dict(self._update_row(db, job))

    def finish_image_update(self, job, status='complete', error=None):
        if status not in ('complete', 'stopped', 'uncertain', 'superseded'):
            raise ImageConflict('Invalid image update state')
        with self.store.tx() as db:
            row = self._update_row(db, job)
            if not row or row['owner_token'] != job.get('owner_token') or row['state'] != 'running':
                raise ImageConflict('The image update changed')
            if row['current_request_id']:
                raise ImageConflict('An image request still needs a receipt')
            db.execute('UPDATE roster_image_update_intents SET state=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?', (status, error, *self._update_key(job)))
            return dict(self._update_row(db, job))

    def abandon_image_update_step(self, job, request_id, error=None):
        """Release only a step that has no durable external request claim."""
        with self.store.tx() as db:
            row = self._update_row(db, job)
            if (not row or row['state'] != 'running' or row['owner_token'] != job.get('owner_token')
                    or row['current_request_id'] != request_id):
                return False
            if (db.execute('SELECT 1 FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()
                    or db.execute('SELECT 1 FROM roster_image_sequence_closing WHERE request_id=?', (request_id,)).fetchone()):
                return False
            state = 'stopped' if self._update_current(db, job) else 'superseded'
            db.execute('UPDATE roster_image_update_intents SET state=?,current_request_id=NULL,error=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?',
                       (state, error, *self._update_key(job)))
            return True

    def recover_image_updates(self):
        """Run once on worker startup; preserve interruption as an unknown outcome."""
        with self.store.tx() as db:
            jobs = db.execute("SELECT * FROM roster_image_update_intents WHERE state='running'").fetchall()
            for job in jobs:
                request_id = job['current_request_id']
                receipt = db.execute('SELECT status FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone() if request_id else None
                closing = db.execute('SELECT status FROM roster_image_sequence_closing WHERE request_id=?', (request_id,)).fetchone() if request_id else None
                confirmed = receipt or closing
                step = job['step']
                if confirmed and confirmed['status'] in ('posted', 'dropped'):
                    step += 1
                    error, state = None, 'complete' if step == job['total'] else 'queued'
                elif confirmed and confirmed['status'] == 'failed':
                    error, state = 'Delivery failed; review before retrying', 'stopped'
                elif request_id and confirmed:
                    error = 'Delivery interrupted; check Discord before retrying'
                    db.execute("UPDATE roster_image_requests SET status='uncertain',error=? WHERE request_id=? AND status='sending'", (error, request_id))
                    db.execute("UPDATE roster_image_posts SET status='uncertain',error=? WHERE request_id=? AND status='sending'", (error, request_id))
                    db.execute("UPDATE roster_image_sequence_closing SET status='uncertain',error=? WHERE request_id=? AND status='sending'", (error, request_id))
                    state = 'uncertain'
                else:
                    error, state = None, 'queued'
                db.execute('UPDATE roster_image_update_intents SET state=?,step=?,owner_token=NULL,current_request_id=NULL,error=?,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?', (state, step, error, *self._update_key(job)))

    def resume_image_update(self, sid, pool, version, actor):
        """Explicit send-authorized retry; unknown outcomes require existing recovery."""
        job = {'season_id': sid, 'pool': pool, 'target_version': version}
        with self.store.tx() as db:
            row = self._update_row(db, job)
            if not row or row['state'] != 'stopped':
                raise ImageConflict('Check the image update before retrying')
            if db.execute("SELECT 1 FROM roster_image_posts WHERE season_id=? AND pool=? AND status IN ('sending','uncertain')", (sid, pool)).fetchone():
                raise ImageConflict('Check Discord before retrying this update')
            plan = json.loads(row['plan_json']) if row['plan_json'] else None
            if plan and row['step'] < len(plan):
                step = plan[row['step']]
                step['previous_request_id'] = step['request_id']
                plan[row['step']]['request_id'] = secrets.token_hex(12)
                if step['kind'] == 'closing' and row['sequence_id']:
                    closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (row['sequence_id'],)).fetchone()
                    if closing:
                        if closing['status'] != 'failed' or closing['request_id'] != step['previous_request_id']:
                            raise ImageConflict('Check the closing note before retrying')
                        db.execute('INSERT INTO roster_image_sequence_closing_history(request_id,sequence_id,receipt_json) VALUES(?,?,?)',
                                   (closing['request_id'], row['sequence_id'], json.dumps(dict(closing), sort_keys=True)))
                        db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=? AND request_id=?', (row['sequence_id'], closing['request_id']))
            db.execute("UPDATE roster_image_update_intents SET state='queued',owner_token=NULL,plan_json=?,current_request_id=NULL,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE season_id=? AND pool=? AND target_version=?",
                       (json.dumps(plan, sort_keys=True) if plan is not None else None, sid, pool, version))
            db.execute('INSERT INTO roster_audit(season_id,actor_id,action,after_json) VALUES(?,?,?,?)',
                       (sid, str(actor), 'roster_image_update_retry', json.dumps({'pool': pool, 'version': version,
                                                                             'publisher': row['actor_id']})))
            return dict(self._update_row(db, job))

    def claim_closing_conversion(self, job, clan, request_id, frozen):
        """Reserve the old closing for a new clan without changing its receipt."""
        if frozen.get('payload', {}).get('allowed_mentions') != {'parse': []}:
            raise ImageConflict('Image updates must disable mentions')
        with self.store.tx() as db:
            if not self._update_current(db, job):
                raise ImageConflict('A newer publication superseded this image update')
            current = self._update_row(db, job)
            if current['current_request_id'] != request_id or not current['sequence_id']:
                raise ImageConflict('The closing conversion is not the active step')
            prior = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                return dict(prior), False
            closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (current['sequence_id'],)).fetchone()
            if (not closing or closing['status'] != 'posted' or not closing['message_id']
                    or closing['channel_id'] != current['channel_id']):
                raise ImageConflict('The posted closing note changed')
            old_post = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=? AND clan_tag=?',
                                  (job['season_id'], job['pool'], clan)).fetchone()
            old_request = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (old_post['request_id'],)).fetchone() if old_post else None
            failed_conversion = bool(old_post and old_request and old_post['status'] == 'failed'
                and old_request['status'] == 'failed' and old_request['operation'] == 'post'
                and old_request['target_version'] <= job['target_version']
                and old_request['message_id'] == closing['message_id'] == old_post['message_id']
                and old_request['channel_id'] == closing['channel_id'] == old_post['channel_id']
                and (old_request['target_version'] < job['target_version']
                     or json.loads(old_request['payload_json']) == frozen))
            if (has_active_image_message(old_post) and not failed_conversion
                    or old_post and old_post['status'] in ('sending', 'uncertain')):
                raise ImageConflict('This clan already has an image receipt')
            db.execute("INSERT INTO roster_image_requests(request_id,operation,season_id,pool,clan_tag,target_version,channel_id,message_id,payload_json,status,actor_id) VALUES(?,'post',?,?,?,?,?,?,?,'sending',?)",
                       (request_id, job['season_id'], job['pool'], clan, job['target_version'], closing['channel_id'], closing['message_id'], json.dumps(frozen), current['actor_id']))
            db.execute("INSERT INTO roster_image_posts(season_id,pool,clan_tag,channel_id,message_id,status,request_id,posted_by) VALUES(?,?,?,?,?,'sending',?,?) ON CONFLICT(season_id,pool,clan_tag) DO UPDATE SET channel_id=excluded.channel_id,message_id=excluded.message_id,status='sending',request_id=excluded.request_id,posted_by=excluded.posted_by,error=NULL,updated_at=CURRENT_TIMESTAMP",
                       (job['season_id'], job['pool'], clan, closing['channel_id'], closing['message_id'], request_id, current['actor_id']))
            return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()), True

    @staticmethod
    def _archive_update_closing(db, job, receipt, *, deleted=False, replacement_message=None):
        closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (job['sequence_id'],)).fetchone()
        if not closing or closing['message_id'] != receipt['message_id'] or closing['channel_id'] != receipt['channel_id']:
            raise ImageConflict('The closing receipt changed during conversion')
        archived = dict(closing)
        archived['status'] = 'deleted_confirmed' if deleted else 'converted_to_clan'
        if replacement_message:
            archived['status'] = 'uncertain_conversion_replaced'
            archived['replacement_message_id'] = replacement_message
        archived['clan_tag'] = receipt['clan_tag']
        archived['target_version'] = receipt['target_version']
        db.execute('INSERT INTO roster_image_sequence_closing_history(request_id,sequence_id,receipt_json) VALUES(?,?,?)',
                   (closing['request_id'], job['sequence_id'], json.dumps(archived, sort_keys=True)))
        db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=? AND request_id=?', (job['sequence_id'], closing['request_id']))
        failed_mappings = db.execute("SELECT p.* FROM roster_image_posts p JOIN roster_image_requests r ON r.request_id=p.request_id "
            "WHERE p.season_id=? AND p.pool=? AND p.status='failed' AND r.status='failed' AND r.operation='post' "
            'AND p.message_id=? AND r.message_id=p.message_id AND p.channel_id=? AND r.channel_id=p.channel_id',
            (job['season_id'], job['pool'], closing['message_id'], closing['channel_id'])).fetchall()
        for failed in failed_mappings:
            db.execute("UPDATE roster_image_posts SET message_id=NULL,status='dismissed',error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=? AND request_id=? AND status='failed'",
                       (failed['id'], failed['request_id']))
            db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,after_json) VALUES(?,?,?,?,?)',
                       (job['season_id'], failed['clan_tag'], job['actor_id'], 'roster_image_failed_conversion_released',
                        json.dumps({'request_id': failed['request_id'], 'old_closing_message_id': closing['message_id']})))

    def finish_closing_conversion(self, job, receipt, status, message_id=None, error=None, deleted=False):
        if status not in ('posted', 'failed', 'uncertain') or (deleted and status != 'failed'):
            raise ImageConflict('Invalid closing conversion result')
        if status == 'posted' and str(message_id) != receipt['message_id']:
            raise ImageConflict('A conversion must keep the same message')
        with self.store.tx() as db:
            current = self._update_row(db, job)
            row = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (receipt['request_id'],)).fetchone()
            if (not current or current['owner_token'] != job.get('owner_token')
                    or current['state'] != 'running' or current['current_request_id'] != receipt['request_id']
                    or not row or row['status'] != 'sending'):
                raise ImageConflict('The closing conversion changed')
            if status == 'posted' or deleted:
                self._archive_update_closing(db, current, row, deleted=deleted)
            if deleted:
                replacement = hashlib.sha256((receipt['request_id'] + ':closing-deleted').encode()).hexdigest()[:24]
                db.execute("UPDATE roster_image_requests SET status='failed',error='Closing message was deleted',replacement_request_id=? WHERE request_id=?", (replacement, receipt['request_id']))
                db.execute("INSERT INTO roster_image_requests(request_id,operation,season_id,pool,clan_tag,target_version,channel_id,payload_json,status,actor_id) VALUES(?,'post',?,?,?,?,?,?,'sending',?)",
                           (replacement, row['season_id'], row['pool'], row['clan_tag'], row['target_version'], row['channel_id'], row['payload_json'], row['actor_id']))
                db.execute("UPDATE roster_image_posts SET request_id=?,message_id=NULL,status='sending',error=NULL WHERE request_id=?", (replacement, receipt['request_id']))
                plan = json.loads(current['plan_json'])
                step = plan[current['step']]
                if step['request_id'] != receipt['request_id']:
                    raise ImageConflict('The closing conversion plan changed')
                step['convert_closing'] = False
                step['previous_request_id'] = step['request_id']
                step['request_id'] = replacement
                db.execute('UPDATE roster_image_update_intents SET current_request_id=?,plan_json=? WHERE season_id=? AND pool=? AND target_version=?',
                           (replacement, json.dumps(plan, sort_keys=True), *self._update_key(job)))
                return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (replacement,)).fetchone())
            db.execute('UPDATE roster_image_requests SET status=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE request_id=?', (status, error, receipt['request_id']))
            db.execute('UPDATE roster_image_posts SET status=?,posted_version=CASE WHEN ? THEN ? ELSE posted_version END,error=?,posted_at=CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE posted_at END,updated_at=CURRENT_TIMESTAMP WHERE request_id=?',
                       (status, status == 'posted', row['target_version'], error, status == 'posted', receipt['request_id']))
            db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,after_json) VALUES(?,?,?,?,?)',
                       (row['season_id'], row['clan_tag'], row['actor_id'], 'roster_image_closing_conversion', json.dumps({'status': status, 'version': row['target_version'], 'message_id': row['message_id']})))
            return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (receipt['request_id'],)).fetchone())

    def claim_image_update_closing(self, job, request_id, payload):
        if payload.get('allowed_mentions') != {'parse': []}:
            raise ImageConflict('Closing notes must disable mentions')
        with self.store.tx() as db:
            if not self._update_current(db, job):
                raise ImageConflict('A newer publication superseded this image update')
            current = self._update_row(db, job)
            if current['current_request_id'] != request_id or not current['sequence_id']:
                raise ImageConflict('The closing note is not the active step')
            prior = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (current['sequence_id'],)).fetchone()
            if prior:
                if (prior['status'] != 'failed' or prior['message_id']
                        or prior['request_id'] == request_id):
                    return dict(prior), False
                if prior['channel_id'] != current['channel_id']:
                    raise ImageConflict('The closing destination changed')
                db.execute('INSERT INTO roster_image_sequence_closing_history(request_id,sequence_id,receipt_json) VALUES(?,?,?)',
                           (prior['request_id'], current['sequence_id'], json.dumps(dict(prior), sort_keys=True)))
                db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=? AND request_id=?',
                           (current['sequence_id'], prior['request_id']))
            db.execute("INSERT INTO roster_image_sequence_closing(sequence_id,request_id,channel_id,payload_json,status) VALUES(?,?,?,?,'sending')",
                       (current['sequence_id'], request_id, current['channel_id'], json.dumps(payload, sort_keys=True)))
            return dict(db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (current['sequence_id'],)).fetchone()), True

    def finish_image_update_closing(self, job, receipt, status, message_id=None, error=None, retry_after=None):
        if status not in ('posted', 'failed', 'uncertain'):
            raise ImageConflict('Invalid closing result')
        if status == 'posted' and not re.fullmatch(r'\d{15,22}', str(message_id or '')):
            raise ImageConflict('A confirmed closing message is required')
        request_id = receipt['request_id']
        with self.store.tx() as db:
            current = self._update_row(db, job)
            if (not current or current['state'] != 'running' or current['owner_token'] != job.get('owner_token')
                    or current['current_request_id'] != request_id):
                raise ImageConflict('The closing step changed')
            changed = db.execute("UPDATE roster_image_sequence_closing SET status=?,message_id=?,error=?,retry_after=?,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=? AND request_id=? AND status='sending'",
                                 (status, message_id, error, retry_after, current['sequence_id'], request_id))
            if not changed.rowcount:
                raise ImageConflict('The closing receipt changed')
            return dict(db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (current['sequence_id'],)).fetchone())

    def test_channel(self):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM announcement_test_settings WHERE id=1').fetchone()
            return ({'channel_id': row['channel_id'], 'channel_name': row['channel_name'],
                     'revision': row['revision']} if row else
                    {'channel_id': '', 'channel_name': '', 'revision': 0})

    def configure_test_channel(self, channel_id, channel_name, actor, expected_revision):
        if (type(expected_revision) is not int or expected_revision < 0
                or not isinstance(channel_id, str) or not re.fullmatch(r'\d{15,22}', channel_id)
                or not isinstance(channel_name, str) or not channel_name):
            raise ValueError('Choose a test channel and a valid revision')
        with self.store.tx() as db:
            prior = db.execute('SELECT revision FROM announcement_test_settings WHERE id=1').fetchone()
            revision = prior['revision'] if prior else 0
            if revision != expected_revision:
                raise ImageConflict('Test channel changed; reload before saving')
            db.execute("""INSERT INTO announcement_test_settings
                (id,channel_id,channel_name,revision,configured_by) VALUES(1,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET channel_id=excluded.channel_id,
                channel_name=excluded.channel_name,revision=excluded.revision,
                configured_by=excluded.configured_by,configured_at=CURRENT_TIMESTAMP""",
                (channel_id, channel_name, revision + 1, str(actor)))
        return {'channel_id': channel_id, 'channel_name': channel_name, 'revision': revision + 1}

    def prepare_test_sequence(self, *, request_id, sid, pool, version, channel, actor, plan):
        """Freeze a test independently of production occurrence/post records."""
        if (not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{24}', request_id)
                or pool not in ('main', 'lazy') or type(version) is not int or version < 1
                or not isinstance(channel, str) or not re.fullmatch(r'\d{15,22}', channel)
                or not isinstance(actor, str) or not actor
                or not isinstance(plan, list) or len(plan) < 2):
            raise ImageConflict('Invalid full-test review')
        if any(not isinstance(step, dict) or step.get('payload', {}).get('allowed_mentions') != {'parse': [], 'roles': []}
               for step in plan):
            raise ImageConflict('Every test message must disable mentions')
        frozen = json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False)
        values = (sid, pool, version, channel, actor, frozen)
        with self.store.tx() as db:
            prior = db.execute('SELECT * FROM roster_image_test_sequences WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if tuple(prior[k] for k in ('season_id','pool','target_version','channel_id','actor_id','plan_json')) != values:
                    raise ImageConflict('Test request belongs to a different review')
                first = db.execute("SELECT message_id FROM roster_image_test_receipts WHERE request_id=? AND step=0 AND status='posted'", (request_id,)).fetchone()
                return dict(prior) | {'first_message_id': first['message_id'] if first else None}
            publication = db.execute('SELECT version FROM roster_publications WHERE season_id=? AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            if not publication or publication['version'] != version:
                raise ImageConflict('Published roster changed; review the test again')
            db.execute("INSERT INTO roster_image_test_sequences(request_id,season_id,pool,target_version,channel_id,actor_id,plan_json,status) VALUES(?,?,?,?,?,?,?,'ready')", (request_id, *values))
        return self.test_sequence(request_id)

    def pending_test_sequences(self):
        with self.store.read() as db:
            return [dict(row) for row in db.execute("SELECT * FROM roster_image_test_sequences WHERE status='ready' ORDER BY created_at")]

    def stop_test_sequence(self, request_id, error):
        with self.store.tx() as db:
            db.execute("UPDATE roster_image_test_sequences SET status='failed',error=?,updated_at=CURRENT_TIMESTAMP WHERE request_id=? AND status='ready'", (error, request_id))

    def test_sequence(self, request_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_test_sequences WHERE request_id=?', (request_id,)).fetchone()
            if not row:
                return None
            first = db.execute(
                "SELECT message_id FROM roster_image_test_receipts WHERE request_id=? AND step=0 AND status='posted'",
                (request_id,),
            ).fetchone()
            return dict(row) | {'first_message_id': first['message_id'] if first else None}

    def claim_test_step(self, request_id):
        """Never replay an in-flight test after a crash or uncertain response."""
        import hashlib
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_test_sequences WHERE request_id=?', (request_id,)).fetchone()
            if not row or row['status'] != 'ready':
                raise ImageConflict('Test is not ready; check its delivery before retrying')
            step = row['next_step']
            plan = json.loads(row['plan_json'])
            if step >= len(plan):
                raise ImageConflict('Test already completed')
            nonce = hashlib.sha256(f'{request_id}:{step}'.encode()).hexdigest()[:24]
            db.execute("INSERT INTO roster_image_test_receipts(request_id,step,nonce,status) VALUES(?,?,?,'sending')", (request_id, step, nonce))
            db.execute("UPDATE roster_image_test_sequences SET status='sending',updated_at=CURRENT_TIMESTAMP WHERE request_id=?", (request_id,))
            return {'step': step, 'nonce': nonce, 'item': plan[step]}

    def finish_test_step(self, request_id, step, *, status, message_id=None, error=None,
                         only_sending=False, expected_actor=None):
        if status not in ('posted', 'failed', 'uncertain'):
            raise ImageConflict('Invalid test delivery result')
        if status == 'posted' and (not isinstance(message_id, str) or not re.fullmatch(r'\d{15,22}', message_id)):
            raise ImageConflict('A confirmed test message is required')
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_test_sequences WHERE request_id=?', (request_id,)).fetchone()
            if only_sending and (not row or row['status'] != 'sending'
                                 or row['next_step'] != step
                                 or row['actor_id'] != expected_actor):
                return dict(row) if row else None
            if not row or row['status'] != 'sending' or row['next_step'] != step:
                raise ImageConflict('Test result no longer matches the active step')
            db.execute("UPDATE roster_image_test_receipts SET status=?,message_id=?,error=? WHERE request_id=? AND step=? AND status='sending'", (status, message_id, error, request_id, step))
            next_step = step + 1 if status == 'posted' else step
            next_status = ('complete' if next_step == len(json.loads(row['plan_json'])) else 'ready') if status == 'posted' else status
            db.execute('UPDATE roster_image_test_sequences SET status=?,next_step=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE request_id=?', (next_status, next_step, error, request_id))
        return self.test_sequence(request_id)

    def prepare_sequence(self, *, sequence_id, sid, pool, cycle, version,
                         generation, channel, actor, plan):
        """Freeze reviewed text/render inputs before queuing the announcement.

        The native bridge will carry sequence_id so an older announcement cannot
        unlock a newly created sequence. This method makes no external calls.
        PNGs are regenerated from the immutable publication, never stored here.
        """
        if (not isinstance(sequence_id, str)
                or not re.fullmatch(r'[a-f0-9]{24}', sequence_id)
                or pool not in ('main', 'lazy')
                or not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', cycle)
                or not re.fullmatch(r'\d{15,22}', channel)
                or type(version) is not int or version < 1
                or not isinstance(generation, str) or not generation
                or not isinstance(actor, str) or not actor):
            raise ImageConflict('Invalid reviewed sequence')
        # JSON serialization rejects bytes, including accidental PNG payloads.
        frozen = json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False)
        expected = (sid, pool, cycle, version, generation, channel, actor, frozen)
        with self.store.tx() as db:
            prior = db.execute(
                'SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                (sequence_id,),
            ).fetchone()
            if prior:
                actual = tuple(prior[k] for k in (
                    'season_id', 'pool', 'cycle', 'target_version', 'generation',
                    'channel_id', 'actor_id', 'plan_json',
                ))
                if actual != expected:
                    raise ImageConflict('Sequence ID belongs to a different review')
                return dict(prior)
            existing = db.execute(
                'SELECT sequence_id FROM roster_image_sequences '
                'WHERE (season_id=? AND pool=?) OR (cycle=? AND pool=?)',
                (sid, pool, cycle, pool),
            ).fetchone()
            if existing:
                raise ImageConflict('This pool already has a sequence; refresh its status')
            season = db.execute('SELECT status FROM seasons WHERE id=?', (sid,)).fetchone()
            latest = db.execute(
                'SELECT version FROM roster_publications WHERE season_id=? '
                'AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,),
            ).fetchone()
            if not season or season['status'] != 'draft' or not latest or latest['version'] != version:
                raise ImageConflict('Published roster changed; refresh and review')
            db.execute(
                'INSERT INTO roster_image_sequences(sequence_id,season_id,pool,cycle,'
                'target_version,generation,channel_id,actor_id,plan_json) '
                'VALUES(?,?,?,?,?,?,?,?,?)', (sequence_id, *expected),
            )
            return dict(db.execute(
                'SELECT * FROM roster_image_sequences WHERE sequence_id=?', (sequence_id,),
            ).fetchone())

    def pool_sequence(self, sid, pool):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_sequences WHERE season_id=? AND pool=?',
                             (sid, pool)).fetchone()
            return dict(row) if row else None

    def revise_unsent_sequence(self, sequence_id, *, version, generation, channel, actor, plan):
        """Refresh a known-unsent review; callers must first check the native queue.

        Once the announcement is confirmed, its plan and destination never change.
        """
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            if not row or self._announcement_allowed(db, row) or row['status'] != 'stopped':
                raise ImageConflict('This sequence has already started; refresh its status')
            latest = db.execute('SELECT version FROM roster_publications WHERE season_id=? '
                                'AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1',
                                (row['season_id'],)).fetchone()
            if not latest or latest['version'] != version:
                raise ImageConflict('Published roster changed; refresh and review')
            db.execute("UPDATE roster_image_sequences SET target_version=?,generation=?,channel_id=?,"
                       "actor_id=?,plan_json=?,status='awaiting_announcement',error=NULL,"
                       'updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                       (version, generation, channel, actor,
                        json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False), sequence_id))
            return dict(db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                                   (sequence_id,)).fetchone())

    def pending_sequences(self):
        with self.store.read() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM roster_image_sequences WHERE status IN ('awaiting_announcement','ready') "
                'ORDER BY created_at,sequence_id')]

    def stop_sequence(self, sequence_id, error):
        with self.store.tx() as db:
            db.execute("UPDATE roster_image_sequences SET status='stopped',resume_requested=0,error=?,"
                       "updated_at=CURRENT_TIMESTAMP WHERE sequence_id=? AND status!='complete'",
                       (error, sequence_id))

    def sequence(self, sequence_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _announcement_allowed(db, row):
        return bool(row['announcement_message_id'] or db.execute(
            'SELECT 1 FROM roster_image_sequence_assumptions WHERE sequence_id=?',
            (row['sequence_id'],),
        ).fetchone())

    def announcement_assumption(self, sequence_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_sequence_assumptions WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            return dict(row) if row else None

    def assume_announcement(self, expected, bridge, actor):
        """Explicit staff continuation; no fabricated Discord ID or announcement queue."""
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                             (expected['sequence_id'],)).fetchone()
            if not row or dict(row) != expected or row['status'] not in ('stopped', 'awaiting_announcement'):
                raise ImageConflict('Sequence changed; review again')
            receipt = bridge.get('receipt') or {}
            if (bridge.get('status') != 'sent' or receipt.get('status') != 'sent'
                    or receipt.get('occurrence_id') != f"{row['cycle']}|roster|{row['pool']}"
                    or str(receipt.get('channel_id') or bridge.get('channel_id')) != row['channel_id']
                    or row['announcement_message_id']
                    or (receipt.get('message_id') and
                        not (row['status'] == 'stopped'
                             and bridge.get('sequence_id') == row['sequence_id']
                             and bridge.get('generation') == row['generation']
                             and bridge.get('publication_version') == row['target_version']))):
                raise ImageConflict('A sent announcement in this channel is required')
            db.execute('INSERT INTO roster_image_sequence_assumptions(sequence_id,actor_id,native_receipt_json) VALUES(?,?,?)',
                       (row['sequence_id'], actor, json.dumps(receipt, sort_keys=True)))
            db.execute("UPDATE roster_image_sequences SET status='ready',actor_id=?,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?",
                       (actor, row['sequence_id']))

    def confirm_sequence_announcement(self, sequence_id, bridge):
        """Unlock only from this job's matching, confirmed native receipt.

        The caller supplies a server-read bridge row, never browser evidence.
        A bare sent-occurrence marker without a destination/message is insufficient.
        """
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            if not row:
                raise ImageConflict('Sequence not found')
            receipt = bridge.get('receipt') or {}
            matches = (
                bridge.get('sequence_id') == sequence_id
                and bridge.get('status') == 'sent'
                and bridge.get('cycle') == row['cycle']
                and bridge.get('pool') == row['pool']
                and bridge.get('generation') == row['generation']
                and bridge.get('publication_version') == row['target_version']
                and str(bridge.get('channel_id')) == row['channel_id']
                and str(bridge.get('requested_by')) == row['actor_id']
                and receipt.get('status') == 'sent'
                and receipt.get('occurrence_id') == f"{row['cycle']}|roster|{row['pool']}"
                and str(receipt.get('channel_id')) == row['channel_id']
                and bool(receipt.get('message_id'))
            )
            if not matches:
                raise ImageConflict('Announcement is not confirmed for this sequence')
            message = str(receipt['message_id'])
            if row['announcement_message_id'] and row['announcement_message_id'] != message:
                raise ImageConflict('Announcement receipt changed; check before continuing')
            db.execute(
                "UPDATE roster_image_sequences SET status='ready',announcement_message_id=?,"
                "updated_at=CURRENT_TIMESTAMP WHERE sequence_id=? AND status='awaiting_announcement'",
                (message, sequence_id),
            )
            return dict(db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                                   (sequence_id,)).fetchone())

    def channels(self):
        with self.store.read() as db:
            return [dict(r) for r in db.execute('SELECT * FROM roster_image_channels ORDER BY pool')]

    def configure(self, pool, channel, name, actor):
        with self.store.tx() as db:
            old = db.execute('SELECT * FROM roster_image_channels WHERE pool=?', (pool,)).fetchone()
            db.execute('INSERT INTO roster_image_channels(pool,channel_id,channel_name,configured_by) VALUES(?,?,?,?) '
                       'ON CONFLICT(pool) DO UPDATE SET channel_id=excluded.channel_id,channel_name=excluded.channel_name,'
                       'configured_by=excluded.configured_by,configured_at=CURRENT_TIMESTAMP', (pool, channel, name, actor))
            new = dict(db.execute('SELECT * FROM roster_image_channels WHERE pool=?', (pool,)).fetchone())
            db.execute('INSERT INTO roster_audit(season_id,actor_id,action,before_json,after_json) VALUES(?,?,?,?,?)',
                       (0, actor, 'roster_image_channel', json.dumps(dict(old)) if old else None, json.dumps(new)))
            return new

    def posts(self, sid):
        with self.store.read() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM roster_image_posts WHERE season_id=? ORDER BY pool,clan_tag', (sid,))]
            last = db.execute('SELECT version,published_at,withdrawn_at FROM roster_publications WHERE season_id=? ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            published = db.execute('SELECT version,published_at FROM roster_publications WHERE season_id=? AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            for row in rows:
                receipt = db.execute('SELECT operation,target_version,payload_json FROM roster_image_requests WHERE request_id=?', (row['request_id'],)).fetchone()
                row['operation'] = receipt['operation'] if receipt else 'post'
                row['target_version'] = receipt['target_version'] if receipt else row['posted_version']
                row['clan_name'] = json.loads(receipt['payload_json']).get('name', row['clan_tag']) if receipt else row['clan_tag']
            return {'posts': rows, 'published': dict(published) if published else None, 'last_publication': dict(last) if last else None}

    def publication(self, sid, version=None):
        """Read immutable publication rows; no draft roster is used for images."""
        with self.store.read() as db:
            season = db.execute('SELECT * FROM seasons WHERE id=?', (sid,)).fetchone()
            if version is None:
                pub = db.execute('SELECT * FROM roster_publications WHERE season_id=? AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            else:
                pub = db.execute('SELECT * FROM roster_publications WHERE season_id=? AND version=?', (sid, version)).fetchone()
            if not season or not pub:
                return None
            accounts = [dict(r) for r in db.execute('SELECT * FROM publication_accounts WHERE publication_id=? ORDER BY town_hall DESC,player_name,tag', (pub['id'],))]
            return dict(season), dict(pub), accounts

    def posted_league(self, sid, pool, clan):
        """Newest usable league actually posted for this season, pool and clan."""
        with self.store.read() as db:
            rows = db.execute(
                "SELECT payload_json FROM roster_image_requests "
                "WHERE season_id=? AND pool=? AND clan_tag=? AND status='posted' "
                "AND operation IN ('post','update') "
                "ORDER BY updated_at DESC,rowid DESC",
                (sid, pool, clan),
            )
            for row in rows:
                try:
                    payload = json.loads(row['payload_json'])
                except (TypeError, ValueError):
                    continue
                league = payload.get('league') if isinstance(payload, dict) else None
                if isinstance(league, str) and league.strip() and league.strip().casefold() != 'league unavailable':
                    return league.strip()
        return None

    def receipt(self, request_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()
            return dict(row) if row else None

    def current(self, sid, pool, clan):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=? AND clan_tag=?', (sid, pool, clan)).fetchone()
            return dict(row) if row else None

    def dismiss(self, sid, pool, clan, version, actor):
        """Acknowledge a removed clan's unknown new post; never call Discord."""
        with self.store.tx() as db:
            latest = db.execute('SELECT * FROM roster_publications WHERE season_id=? AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            if not latest or latest['version'] != version:
                raise ImageConflict('A newer roster is published. Refresh before checking images.')
            clans = {c['tag']: c for c in json.loads(latest['clans_json'])}
            accounts = db.execute('SELECT pool FROM publication_accounts WHERE publication_id=? AND assigned_clan_tag=?', (latest['id'], clan)).fetchall()
            if any((clans.get(clan, {}).get('pool') or a['pool']) == pool for a in accounts):
                raise ImageConflict('This clan is still in the published pool.')
            row = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=? AND clan_tag=?', (sid, pool, clan)).fetchone()
            if row and row['status'] == 'dismissed' and not row['message_id']:
                return dict(row)
            receipt = db.execute('SELECT operation FROM roster_image_requests WHERE request_id=?', (row['request_id'],)).fetchone() if row else None
            if not row or row['status'] != 'uncertain' or row['message_id'] or not receipt or receipt['operation'] != 'post':
                raise ImageConflict('Only an uncertain new post for a removed clan can be marked checked.')
            db.execute("UPDATE roster_image_posts SET status='dismissed',error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?", (row['id'],))
            updated = dict(db.execute('SELECT * FROM roster_image_posts WHERE id=?', (row['id'],)).fetchone())
            db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,before_json,after_json) VALUES(?,?,?,?,?,?)',
                       (sid, clan, actor, 'roster_image_dismiss', json.dumps(dict(row)), json.dumps(updated)))
            return updated

    def retry_sequence_image(self, sequence_id, request_id):
        """Reclaim only a known rejection, preserving the frozen body and nonce."""
        with self.store.tx() as db:
            receipt = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                 (request_id,)).fetchone()
            if not receipt or receipt['status'] != 'failed':
                raise ImageConflict('Only a confirmed rejection can be retried automatically')
            payload = json.loads(receipt['payload_json'])
            self._check_sequence_image(db, sequence_id, receipt['season_id'], receipt['pool'],
                                       receipt['clan_tag'], receipt['target_version'], request_id,
                                       receipt['channel_id'], payload)
            current = db.execute('SELECT request_id FROM roster_image_posts WHERE season_id=? '
                                 'AND pool=? AND clan_tag=?',
                                 (receipt['season_id'], receipt['pool'], receipt['clan_tag'])).fetchone()
            if not current or current['request_id'] != request_id:
                raise ImageConflict('A newer image action replaced this receipt')
            db.execute("UPDATE roster_image_requests SET status='sending',error=NULL,retry_after=NULL,"
                       'updated_at=CURRENT_TIMESTAMP WHERE request_id=?', (request_id,))
            db.execute("UPDATE roster_image_posts SET status='sending',error=NULL,"
                       'updated_at=CURRENT_TIMESTAMP WHERE request_id=?', (request_id,))
            return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                   (request_id,)).fetchone())

    def recover_sequence_message(self, sequence_id, request_id, new_request_id, actor):
        """Explicit duplicate-warning confirmation; never called by the worker."""
        if not re.fullmatch(r'[a-f0-9]{24}', new_request_id) or new_request_id == request_id:
            raise ImageConflict('A fresh recovery request is required')
        with self.store.tx() as db:
            job = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            if not job or job['status'] != 'stopped' or not self._announcement_allowed(db, job):
                raise ImageConflict('Sequence changed; refresh before recovering')
            plan = json.loads(job['plan_json'])
            if plan['closing']['request_id'] == request_id:
                receipt = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                                     (sequence_id,)).fetchone()
                if not receipt or receipt['request_id'] != request_id or receipt['status'] not in ('sending', 'uncertain'):
                    raise ImageConflict('Closing receipt changed; refresh before recovering')
                db.execute('INSERT INTO roster_image_sequence_closing_history VALUES(?,?,?)',
                           (request_id, sequence_id, json.dumps(dict(receipt))))
                db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence_id,))
                plan['closing']['request_id'] = new_request_id
            else:
                item = next((item for item in plan['clans'] if item['request_id'] == request_id), None)
                receipt = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                     (request_id,)).fetchone()
                current = db.execute('SELECT request_id FROM roster_image_posts WHERE season_id=? '
                                     'AND pool=? AND clan_tag=?',
                                     (job['season_id'], job['pool'], item['tag'] if item else '')).fetchone()
                if (not item or not receipt or receipt['status'] not in ('sending', 'uncertain')
                        or not current or current['request_id'] != request_id or receipt['message_id']):
                    raise ImageConflict('Image receipt changed; refresh before recovering')
                db.execute("UPDATE roster_image_requests SET status='uncertain',updated_at=CURRENT_TIMESTAMP "
                           'WHERE request_id=?', (request_id,))
                db.execute("UPDATE roster_image_posts SET status='uncertain',updated_at=CURRENT_TIMESTAMP "
                           'WHERE request_id=?', (request_id,))
                item['request_id'] = new_request_id
                item['confirm_duplicate'] = True
            db.execute("UPDATE roster_image_sequences SET plan_json=?,actor_id=?,status='ready',"
                       'resume_requested=1,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                       (json.dumps(plan, sort_keys=True, separators=(',', ':')), actor, sequence_id))
            db.execute('INSERT INTO roster_audit(season_id,actor_id,action,after_json) VALUES(?,?,?,?)',
                       (job['season_id'], actor, 'roster_sequence_duplicate_confirmed',
                        json.dumps({'sequence_id': sequence_id, 'previous_request_id': request_id,
                                    'request_id': new_request_id})))

    def request_sequence_resume(self, sequence_id, actor):
        with self.store.tx() as db:
            changed = db.execute("UPDATE roster_image_sequences SET status='ready',resume_requested=1,"
                                 "actor_id=?,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=? "
                                 "AND status='stopped' AND (announcement_message_id IS NOT NULL OR sequence_id IN (SELECT sequence_id FROM roster_image_sequence_assumptions))",
                                 (actor, sequence_id))
            if not changed.rowcount:
                raise ImageConflict('Sequence changed; refresh before resuming')

    def closing_receipt(self, sequence_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            return dict(row) if row else None

    def resume_sequence(self, sequence_id):
        with self.store.tx() as db:
            db.execute("UPDATE roster_image_sequences SET status='ready',error=NULL,updated_at=CURRENT_TIMESTAMP "
                       "WHERE sequence_id=? AND status='stopped' AND (announcement_message_id IS NOT NULL OR sequence_id IN (SELECT sequence_id FROM roster_image_sequence_assumptions))",
                       (sequence_id,))

    def repost_deleted_closing(self, sequence_id, message_id, actor):
        """After a confirmed 10008, queue one fresh frozen closing message."""
        import hashlib
        with self.store.tx() as db:
            job = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?', (sequence_id,)).fetchone()
            receipt = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence_id,)).fetchone()
            if (not job or job['status'] != 'complete' or not receipt
                    or receipt['status'] != 'posted' or receipt['message_id'] != message_id):
                raise ImageConflict('Closing message changed; refresh before updating')
            old = dict(receipt)
            old['status'] = 'deleted_confirmed'
            db.execute('INSERT INTO roster_image_sequence_closing_history VALUES(?,?,?)',
                       (receipt['request_id'], sequence_id, json.dumps(old)))
            plan = json.loads(job['plan_json'])
            plan['closing']['request_id'] = hashlib.sha256((receipt['request_id'] + ':deleted-repost').encode()).hexdigest()[:24]
            db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence_id,))
            db.execute("UPDATE roster_image_sequences SET status='ready',plan_json=?,actor_id=?,error=NULL,resume_requested=1,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?",
                       (json.dumps(plan, sort_keys=True), str(actor), sequence_id))
            return dict(db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?', (sequence_id,)).fetchone())

    def claim_sequence_closing(self, sequence_id, *, retry_failed=False):
        """Claim the final note only after all images are durably confirmed."""
        with self.store.tx() as db:
            prior = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                               (sequence_id,)).fetchone()
            if prior:
                if retry_failed and prior['status'] == 'failed':
                    db.execute("UPDATE roster_image_sequence_closing SET status='sending',error=NULL,"
                               'retry_after=NULL,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                               (sequence_id,))
                    return dict(db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                                           (sequence_id,)).fetchone()), True
                return dict(prior), False
            sequence = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                                  (sequence_id,)).fetchone()
            if (not sequence or sequence['status'] != 'ready'
                    or not self._announcement_allowed(db, sequence)):
                raise ImageConflict('Announcement sequence is not ready for the closing note')
            plan = json.loads(sequence['plan_json'])
            for item in plan.get('clans', []):
                receipt = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                     (item.get('request_id'),)).fetchone()
                if (not receipt or receipt['status'] != 'posted' or not receipt['message_id']
                        or (receipt['season_id'], receipt['pool'], receipt['clan_tag'],
                            receipt['target_version'], receipt['channel_id'])
                        != (sequence['season_id'], sequence['pool'], item.get('tag'),
                            sequence['target_version'], sequence['channel_id'])):
                    raise ImageConflict('A clan image is not confirmed; stop before the closing note')
            closing = plan.get('closing') or {}
            if (not re.fullmatch(r'[a-f0-9]{24}', closing.get('request_id', ''))
                    or not isinstance(closing.get('payload'), dict)
                    or closing['payload'].get('allowed_mentions') != {'parse': []}):
                raise ImageConflict('Closing note is missing from the reviewed sequence')
            db.execute(
                'INSERT INTO roster_image_sequence_closing(sequence_id,request_id,channel_id,'
                "payload_json,status) VALUES(?,?,?,?,'sending')",
                (sequence_id, closing['request_id'], sequence['channel_id'],
                 json.dumps(closing['payload'], sort_keys=True)),
            )
            return dict(db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                                   (sequence_id,)).fetchone()), True

    def finish_sequence_closing(self, sequence_id, *, status, message=None, error=None, retry_after=None, expected_request_id=None):
        if status not in ('posted', 'failed', 'uncertain'):
            raise ImageConflict('Invalid closing-note result')
        if status == 'posted' and not re.fullmatch(r'\d{15,22}', str(message or '')):
            raise ImageConflict('A confirmed closing message ID is required')
        with self.store.tx() as db:
            row = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                             (sequence_id,)).fetchone()
            if expected_request_id is not None and (not row or row['request_id'] != expected_request_id):
                archived = db.execute('SELECT receipt_json FROM roster_image_sequence_closing_history '
                                      'WHERE request_id=? AND sequence_id=?',
                                      (expected_request_id, sequence_id)).fetchone()
                if archived:
                    return json.loads(archived['receipt_json'])
                raise ImageConflict('Closing attempt changed; do not overwrite its receipt')
            if not row:
                raise ImageConflict('Closing note has not been claimed')
            if row['status'] != 'sending':
                return dict(row)
            if status == 'posted' and any(
                json.loads(item['receipt_json']).get('status') == 'deleted_confirmed'
                for item in db.execute('SELECT receipt_json FROM roster_image_sequence_closing_history WHERE sequence_id=?', (sequence_id,))
            ):
                error = 'Reposted (old message was deleted)'
            db.execute('UPDATE roster_image_sequence_closing SET status=?,message_id=?,error=?,'
                       'retry_after=?,updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                       (status, str(message) if message else None, error, retry_after, sequence_id))
            retry = status == 'failed' and retry_after is not None
            db.execute('UPDATE roster_image_sequences SET status=?,resume_requested=?,'
                       'updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                       ('complete' if status == 'posted' else 'ready' if retry else 'stopped',
                        int(retry), sequence_id))
            return dict(db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?',
                                   (sequence_id,)).fetchone())

    def _check_sequence_image(self, db, sequence_id, sid, pool, clan, version,
                              request_id, channel, payload):
        """Check ordering and destination inside the image-receipt transaction."""
        sequence = db.execute('SELECT * FROM roster_image_sequences WHERE sequence_id=?',
                              (sequence_id,)).fetchone()
        if (not sequence or sequence['status'] != 'ready'
                or not self._announcement_allowed(db, sequence)
                or (sequence['season_id'], sequence['pool'], sequence['target_version'],
                    sequence['channel_id']) != (sid, pool, version, channel)):
            raise ImageConflict('Announcement sequence is not ready for image delivery')
        if payload.get('payload', {}).get('allowed_mentions') != {'parse': []}:
            raise ImageConflict('Sequence image messages must not allow mentions')
        items = json.loads(sequence['plan_json']).get('clans', [])
        for item in items:
            if item.get('tag') == clan:
                if item.get('request_id') != request_id or item.get('frozen') != payload:
                    raise ImageConflict('Image does not match the frozen sequence review')
                return
            receipt = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                 (item.get('request_id'),)).fetchone()
            if (not receipt or receipt['status'] != 'posted' or not receipt['message_id']
                    or (receipt['season_id'], receipt['pool'], receipt['clan_tag'],
                        receipt['target_version'], receipt['channel_id'])
                    != (sid, pool, item.get('tag'), version, channel)):
                raise ImageConflict('Previous clan is not confirmed; stop and check its status')
        raise ImageConflict('Clan is not part of the reviewed sequence')

    def claim(self, sid, pool, clan, version, request_id, operation, channel, message, payload, actor, *, confirm_duplicate=False, sequence_id=None, announcement_channel=None, image_update_job=None):
        """Atomic durable intent; no external call is made with the transaction held."""
        with self.store.tx() as db:
            prior = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if (prior['season_id'], prior['pool'], prior['clan_tag'], prior['target_version'], prior['operation']) != (sid, pool, clan, version, operation):
                    raise ImageConflict('Request ID belongs to a different action')
                return dict(prior), False
            latest = db.execute('SELECT version FROM roster_publications WHERE season_id=? AND withdrawn_at IS NULL ORDER BY version DESC LIMIT 1', (sid,)).fetchone()
            if not latest:
                raise ImageConflict('Publish the roster before posting images')
            if latest['version'] != version and sequence_id is None:
                raise ImageConflict('A newer roster is published. Refresh before posting images.')
            old = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=? AND clan_tag=?', (sid, pool, clan)).fetchone()
            if old and old['status'] == 'sending':
                # A crashed worker must never cause an automatic duplicate delivery.
                active = db.execute("SELECT status FROM roster_image_requests WHERE request_id=? AND updated_at > datetime('now','-60 seconds')", (old['request_id'],)).fetchone()
                if active:
                    raise ImageConflict('Another post for this clan is in progress')
                db.execute("UPDATE roster_image_posts SET status='uncertain',error='Delivery interrupted; check Discord',updated_at=CURRENT_TIMESTAMP WHERE id=?", (old['id'],))
                db.execute("UPDATE roster_image_requests SET status='uncertain',error='Delivery interrupted; check Discord',updated_at=CURRENT_TIMESTAMP WHERE request_id=?", (old['request_id'],))
                return {'status': 'uncertain', 'error': 'Delivery interrupted; check Discord'}, False
            if operation == 'post' and has_active_image_message(old):
                raise ImageConflict('This clan already has a message · use Update')
            if operation == 'post' and old and old['status'] == 'uncertain' and not confirm_duplicate:
                raise ImageConflict('This clan may already have posted · confirm Post again anyway')
            if operation == 'update' and old and old['status'] == 'uncertain':
                uncertain = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (old['request_id'],)).fetchone()
                if uncertain and uncertain['operation'] == 'post':
                    sequence = db.execute('SELECT * FROM roster_image_sequences WHERE season_id=? AND pool=?', (sid, pool)).fetchone()
                    closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence['sequence_id'],)).fetchone() if sequence else None
                    if (not sequence or not sequence['announcement_message_id'] or not closing
                            or closing['status'] != 'posted' or not closing['message_id']
                            or old['message_id'] != message or uncertain['message_id'] != message
                            or closing['message_id'] != message
                            or closing['channel_id'] != channel or old['channel_id'] != channel
                            or uncertain['channel_id'] != channel or uncertain['target_version'] > version):
                        raise ImageConflict('Check the unknown post before changing its operation')
            if old and old['status'] in ('posted', 'dropped') and old['posted_version'] == version:
                if (operation == 'drop') == (old['status'] == 'dropped'):
                    return dict(old), False
            # Recheck the saved destination after asynchronous render/validation.
            if image_update_job is not None:
                job = self._update_row(db, image_update_job)
                if (not self._update_current(db, image_update_job) or not job
                        or job['confirmation_pending'] or job['current_request_id'] != request_id
                        or (job['season_id'], job['pool'], job['target_version'], job['actor_id']) != (sid, pool, version, actor)
                        or payload.get('payload', {}).get('allowed_mentions') != {'parse': []}):
                    raise ImageConflict('The automatic image update changed')
                if old and old['status'] in ('sending', 'uncertain'):
                    raise ImageConflict('Check Discord before updating this clan')
                closing = db.execute('SELECT status FROM roster_image_sequence_closing WHERE sequence_id=?', (job['sequence_id'],)).fetchone() if job['sequence_id'] else None
                if closing and closing['status'] in ('sending', 'uncertain'):
                    raise ImageConflict('Check the closing note before updating images')
                if operation == 'post' and (channel != job['channel_id'] if job['sequence_id'] else announcement_channel != channel):
                    raise ImageConflict('The announcement destination changed')
                if operation != 'post' and (not old or old['message_id'] != message or old['channel_id'] != channel):
                    raise ImageConflict('The posted message changed. Refresh before editing.')
            elif operation == 'post' and sequence_id is not None:
                self._check_sequence_image(db, sequence_id, sid, pool, clan, version,
                                           request_id, channel, payload)
            elif operation == 'post' and announcement_channel is not None:
                if announcement_channel != channel:
                    raise ImageConflict('The announcement destination changed; review again')
                sequence = db.execute('SELECT status FROM roster_image_sequences WHERE season_id=? AND pool=?', (sid, pool)).fetchone()
                if sequence and sequence['status'] != 'complete':
                    raise ImageConflict('Finish the announcement image sequence first')
            elif operation == 'post':
                selected = db.execute('SELECT channel_id FROM roster_image_channels WHERE pool=?', (pool,)).fetchone()
                if not selected or selected['channel_id'] != channel:
                    raise ImageConflict('The image channel changed. Review the destination again.')
            elif not old or old['message_id'] != message or old['channel_id'] != channel:
                raise ImageConflict('The posted message changed. Refresh before editing.')
            db.execute('INSERT INTO roster_image_requests(request_id,operation,season_id,pool,clan_tag,target_version,channel_id,message_id,payload_json,status,actor_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (request_id, operation, sid, pool, clan, version, channel, message, json.dumps(payload), 'sending', actor))
            db.execute('INSERT INTO roster_image_posts(season_id,pool,clan_tag,channel_id,message_id,status,request_id,posted_by) VALUES(?,?,?,?,?,?,?,?) '
                       'ON CONFLICT(season_id,pool,clan_tag) DO UPDATE SET channel_id=excluded.channel_id,message_id=excluded.message_id,status=excluded.status,request_id=excluded.request_id,error=NULL,posted_by=excluded.posted_by,updated_at=CURRENT_TIMESTAMP',
                       (sid, pool, clan, channel, message, 'sending', request_id, actor))
            return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (request_id,)).fetchone()), True

    def check_archive_deleted_sequence(self, sid, pool, deleted_message_id):
        """Preflight every archive refusal before changing the native occurrence."""
        if pool not in ('main', 'lazy') or not re.fullmatch(r'\d{15,22}', str(deleted_message_id)):
            raise ImageConflict('A confirmed deleted announcement receipt is required')
        with self.store.read() as db:
            self._deleted_sequence_state(db, sid, pool, deleted_message_id)

    @staticmethod
    def _deleted_sequence_state(db, sid, pool, deleted_message_id):
        previous = db.execute(
            'SELECT 1 FROM roster_image_sequence_archives WHERE season_id=? AND pool=? AND deleted_message_id=?',
            (sid, pool, str(deleted_message_id)),
        ).fetchone()
        if previous:
            return None, [], None, True
        sequence = db.execute('SELECT * FROM roster_image_sequences WHERE season_id=? AND pool=?', (sid, pool)).fetchone()
        posts = db.execute('SELECT * FROM roster_image_posts WHERE season_id=? AND pool=?', (sid, pool)).fetchall()
        if any(post['status'] in ('sending', 'uncertain') for post in posts):
            raise ImageConflict('Check unfinished image deliveries before resending the announcement')
        closing = None
        if sequence:
            if (sequence['announcement_message_id'] != str(deleted_message_id)
                    or sequence['status'] not in ('complete', 'stopped')):
                raise ImageConflict('The previous image sequence must finish or stop before resending')
            closing = db.execute('SELECT * FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence['sequence_id'],)).fetchone()
            if closing and closing['status'] in ('sending', 'uncertain'):
                raise ImageConflict('Check the unfinished closing message before resending')
        return sequence, posts, closing, False

    def archive_deleted_sequence(self, sid, pool, deleted_message_id, actor):
        """Retain the old sequence/mappings before an explicit fresh resend.

        No Discord messages or individual delivery receipts are deleted. Replay
        of the same confirmed announcement deletion cannot erase its replacement.
        """
        if pool not in ('main', 'lazy') or not re.fullmatch(r'\d{15,22}', str(deleted_message_id)):
            raise ImageConflict('A confirmed deleted announcement receipt is required')
        with self.store.tx() as db:
            sequence, posts, closing, archived = self._deleted_sequence_state(db, sid, pool, deleted_message_id)
            if archived:
                return False
            db.execute('INSERT INTO roster_image_sequence_archives(season_id,pool,deleted_message_id,sequence_json,closing_json,posts_json,actor_id) VALUES(?,?,?,?,?,?,?)',
                       (sid, pool, str(deleted_message_id), json.dumps(dict(sequence)) if sequence else None,
                        json.dumps(dict(closing)) if closing else None, json.dumps([dict(post) for post in posts]), str(actor)))
            if sequence:
                db.execute('DELETE FROM roster_image_sequence_closing WHERE sequence_id=?', (sequence['sequence_id'],))
                db.execute('DELETE FROM roster_image_sequences WHERE sequence_id=?', (sequence['sequence_id'],))
            db.execute('DELETE FROM roster_image_posts WHERE season_id=? AND pool=?', (sid, pool))
            return True

    def repost_deleted(self, receipt):
        """Convert a confirmed-deleted edit into a distinct durable NEW attempt."""
        import hashlib
        replacement = hashlib.sha256((receipt['request_id'] + ':deleted-repost').encode()).hexdigest()[:24]
        with self.store.tx() as db:
            current = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (receipt['request_id'],)).fetchone()
            post = db.execute('SELECT * FROM roster_image_posts WHERE request_id=?', (receipt['request_id'],)).fetchone()
            if not current or not post or current['status'] != 'sending' or current['operation'] != 'update' or not current['message_id']:
                raise ImageConflict('The edited message changed; refresh before reposting')
            db.execute("UPDATE roster_image_requests SET status='deleted_confirmed',replacement_request_id=?,updated_at=CURRENT_TIMESTAMP WHERE request_id=?", (replacement, receipt['request_id']))
            db.execute("INSERT INTO roster_image_requests(request_id,operation,season_id,pool,clan_tag,target_version,channel_id,payload_json,status,actor_id) VALUES(?,'post',?,?,?,?,?,?,'sending',?)",
                       (replacement, current['season_id'], current['pool'], current['clan_tag'], current['target_version'], current['channel_id'], current['payload_json'], current['actor_id']))
            db.execute("UPDATE roster_image_posts SET request_id=?,message_id=NULL,status='sending',error=NULL,updated_at=CURRENT_TIMESTAMP WHERE request_id=?", (replacement, receipt['request_id']))
            db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,after_json) VALUES(?,?,?,?,?)',
                       (current['season_id'], current['clan_tag'], current['actor_id'], 'roster_image_deleted', json.dumps({'message_id': current['message_id'], 'request_id': receipt['request_id'], 'replacement_request_id': replacement})))
            return dict(db.execute('SELECT * FROM roster_image_requests WHERE request_id=?', (replacement,)).fetchone())

    def finish(self, receipt, status, message=None, error=None, retry_after=None, *, clear_message=False,
               sequence_id=None, only_sending=False):
        with self.store.tx() as db:
            if only_sending:
                current = db.execute('SELECT * FROM roster_image_requests WHERE request_id=?',
                                     (receipt['request_id'],)).fetchone()
                post = db.execute('SELECT * FROM roster_image_posts WHERE request_id=?',
                                  (receipt['request_id'],)).fetchone()
                identity = ('request_id', 'actor_id', 'operation', 'season_id', 'pool',
                            'clan_tag', 'target_version', 'channel_id')
                if (not current or not post or current['status'] != 'sending'
                        or post['status'] != 'sending'
                        or post['posted_by'] != receipt['actor_id']
                        or any(current[key] != receipt[key] for key in identity)):
                    return dict(post) if post else dict(current) if current else None
            db.execute('UPDATE roster_image_requests SET status=?,message_id=COALESCE(?,message_id),error=?,retry_after=?,updated_at=CURRENT_TIMESTAMP WHERE request_id=?',
                       (status, message, error, retry_after, receipt['request_id']))
            if sequence_id is not None and status in ('failed', 'uncertain'):
                retry = status == 'failed' and retry_after is not None
                db.execute('UPDATE roster_image_sequences SET status=?,resume_requested=?,error=?,'
                           'updated_at=CURRENT_TIMESTAMP WHERE sequence_id=?',
                           ('ready' if retry else 'stopped', int(retry), error, sequence_id))
            successful = status in ('posted', 'dropped')
            db.execute('UPDATE roster_image_posts SET status=?,message_id=CASE WHEN ? THEN NULL ELSE COALESCE(?,message_id) END,error=?,posted_version=CASE WHEN ? THEN ? ELSE posted_version END,posted_at=CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE posted_at END,updated_at=CURRENT_TIMESTAMP WHERE request_id=?',
                       (status, clear_message, message, error, successful, receipt['target_version'], successful, receipt['request_id']))
            details = {k: receipt[k] for k in ('pool', 'clan_tag', 'target_version', 'request_id')}
            details.update(status=status, message_id=message or receipt['message_id'], error=error)
            db.execute('INSERT INTO roster_audit(season_id,tag,actor_id,action,after_json) VALUES(?,?,?,?,?)',
                       (receipt['season_id'], receipt['clan_tag'], receipt['actor_id'], 'roster_image_' + receipt['operation'], json.dumps(details)))
            return dict(db.execute('SELECT * FROM roster_image_posts WHERE request_id=?', (receipt['request_id'],)).fetchone())


class ImageConflict(Exception):
    """Durable concurrency or publication conflict; no Discord request permitted."""
