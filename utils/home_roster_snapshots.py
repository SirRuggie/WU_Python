"""One immutable home roster per season, with restart-safe snapshot retries.

All SQL is owned here. Caller transactions decide durability and commit.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

from utils.clash_tags import normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS home_roster_snapshots (
 season_id INTEGER PRIMARY KEY REFERENCES seasons(id),
 status TEXT NOT NULL CHECK(status IN ('pending','saved','failed')),
 publication_version INTEGER NOT NULL, requested_at TEXT NOT NULL,
 saved_at TEXT, attempts INTEGER NOT NULL DEFAULT 0,
 next_attempt_at TEXT, last_error_class TEXT,
 return_lists_state TEXT, return_lists_filled_at TEXT,
 return_lists_progress TEXT NOT NULL DEFAULT '{}',
 return_lists_attempts INTEGER NOT NULL DEFAULT 0,
 return_lists_next_at TEXT, return_lists_error TEXT
);
CREATE TABLE IF NOT EXISTS home_roster_snapshot_players (
 season_id INTEGER NOT NULL REFERENCES home_roster_snapshots(season_id),
 clan_tag TEXT NOT NULL, player_tag TEXT NOT NULL, name TEXT NOT NULL,
 town_hall INTEGER, role TEXT,
 source TEXT NOT NULL CHECK(source IN ('clan','war')),
 PRIMARY KEY(season_id,clan_tag,player_tag)
);
CREATE INDEX IF NOT EXISTS home_roster_snapshot_due
 ON home_roster_snapshots(status,next_attempt_at);
"""
RETRY_WINDOW = timedelta(hours=6)
LEASE = timedelta(minutes=2)
TAG = re.compile(r'#[0289PYLQGRJCUV]{3,15}\Z')


def utc(value=None):
    value = value or datetime.now(timezone.utc)
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('An aware timestamp is required')
    return value.astimezone(timezone.utc)


def clan_tag(value):
    result = normalize(value)
    if not TAG.fullmatch(result):
        raise ValueError('Invalid Clash tag')
    return result


def hosting_clans(db, season_id):
    """Read this season's durable hosting lineup across both pool overrides."""
    rows = db.execute(
        "SELECT c.tag,c.name,COALESCE(r.pool,c.pool) AS pool FROM lineup l "
        "JOIN clans c ON c.tag=l.tag "
        "LEFT JOIN lineup_rules r ON r.season_id=l.season_id AND r.tag=l.tag "
        "WHERE l.season_id=? AND COALESCE(r.pool,c.pool) IN ('main','lazy') "
        "ORDER BY c.name,c.tag", (season_id,),
    )
    result, seen = [], set()
    for row in rows:
        value = clan_tag(row['tag'])
        name = row['name']
        if value in seen or not isinstance(name, str) or not name.strip():
            raise ValueError('Invalid season hosting clan')
        seen.add(value)
        result.append({'tag': value, 'name': name.strip(), 'pool': row['pool']})
    return result


def get(db, season_id):
    row = db.execute('SELECT * FROM home_roster_snapshots WHERE season_id=?', (season_id,)).fetchone()
    return dict(row) if row else None


def migrate(db):
    """Add fill receipts without queuing historical snapshots."""
    fields = {row[1] for row in db.execute('PRAGMA table_info(home_roster_snapshots)')}
    for name, kind in (
        ('return_lists_state', 'TEXT'), ('return_lists_filled_at', 'TEXT'),
        ('return_lists_progress', "TEXT NOT NULL DEFAULT '{}'"),
        ('return_lists_attempts', 'INTEGER NOT NULL DEFAULT 0'),
        ('return_lists_next_at', 'TEXT'), ('return_lists_error', 'TEXT'),
    ):
        if name not in fields:
            db.execute(f'ALTER TABLE home_roster_snapshots ADD COLUMN {name} {kind}')


def fill_due(db, *, now=None):
    return [dict(row) for row in db.execute(
        "SELECT s.* FROM home_roster_snapshots s JOIN member_season m ON m.id=1 AND m.season_id=s.season_id "
        "WHERE s.status='saved' AND s.return_lists_state='pending' "
        "AND s.return_lists_next_at<=? ORDER BY s.saved_at,s.season_id", (utc(now).isoformat(),))]


def fill_current(db, season_id, attempt=None, member_revision=None):
    pointer = db.execute('SELECT season_id,revision FROM member_season WHERE id=1').fetchone()
    row = get(db, season_id)
    return bool(pointer and pointer[0] == season_id and row and row['status'] == 'saved'
                and row.get('return_lists_state') == 'pending'
                and (attempt is None or row['return_lists_attempts'] == attempt)
                and (member_revision is None or pointer[1] == member_revision))


def claim_fill(db, season_id, *, now=None):
    stamp = utc(now)
    if not fill_current(db, season_id):
        return None
    row = get(db, season_id)
    if not row or row.get('return_lists_state') != 'pending' or utc(row['return_lists_next_at']) > stamp:
        return None
    deadline = utc(row['saved_at']) + RETRY_WINDOW
    if stamp >= deadline:
        db.execute("UPDATE home_roster_snapshots SET return_lists_state='failed',return_lists_next_at=NULL,"
                   "return_lists_error='RetryDeadlineExceeded' WHERE season_id=?", (season_id,))
        return None
    db.execute("UPDATE home_roster_snapshots SET return_lists_attempts=return_lists_attempts+1,"
               "return_lists_next_at=? WHERE season_id=?", (min(stamp + LEASE, deadline).isoformat(), season_id))
    claimed = get(db, season_id)
    claimed['_member_revision'] = db.execute('SELECT revision FROM member_season WHERE id=1').fetchone()[0]
    return claimed


def fill_progress(db, season_id, attempt, home, result):
    row = get(db, season_id)
    if not fill_current(db, season_id, attempt):
        raise ValueError('Home return fill claim changed')
    progress = json.loads(row['return_lists_progress'])
    progress[clan_tag(home)] = result
    db.execute('UPDATE home_roster_snapshots SET return_lists_progress=? WHERE season_id=?',
               (json.dumps(progress, sort_keys=True), season_id))


def finish_fill(db, season_id, attempt, *, error=None, now=None):
    row = get(db, season_id)
    if not fill_current(db, season_id, attempt):
        return
    stamp = utc(now)
    if error is None:
        db.execute("UPDATE home_roster_snapshots SET return_lists_state='filled',return_lists_filled_at=?,"
                   "return_lists_next_at=NULL,return_lists_error=NULL WHERE season_id=?", (stamp.isoformat(), season_id))
        return
    deadline = utc(row['saved_at']) + RETRY_WINDOW
    failed = stamp >= deadline
    next_at = min(deadline, stamp + timedelta(minutes=2 ** min(max(attempt - 1, 0), 9)))
    db.execute('UPDATE home_roster_snapshots SET return_lists_state=?,return_lists_next_at=?,return_lists_error=? WHERE season_id=?',
               ('failed' if failed else 'pending', None if failed else next_at.isoformat(), type(error).__name__, season_id))


def request(db, season_id, publication_version, *, now=None):
    stamp = utc(now).isoformat()
    return db.execute(
        'INSERT OR IGNORE INTO home_roster_snapshots'
        '(season_id,status,publication_version,requested_at,next_attempt_at) VALUES (?,\'pending\',?,?,?)',
        (season_id, publication_version, stamp, stamp),
    ).rowcount == 1


def due(db, *, now=None):
    stamp = utc(now).isoformat()
    return [dict(row) for row in db.execute(
        "SELECT * FROM home_roster_snapshots WHERE status='pending' AND next_attempt_at<=? ORDER BY requested_at,season_id",
        (stamp,),
    )]


def claim(db, season_id, *, now=None):
    stamp = utc(now)
    row = get(db, season_id)
    if not row or row['status'] != 'pending':
        return None
    if stamp >= utc(row['requested_at']) + RETRY_WINDOW:
        db.execute("UPDATE home_roster_snapshots SET status='failed',next_attempt_at=NULL,last_error_class='RetryDeadlineExceeded' WHERE season_id=? AND status='pending'", (season_id,))
        return None
    if utc(row['next_attempt_at']) > stamp:
        return None
    db.execute("UPDATE home_roster_snapshots SET attempts=attempts+1,next_attempt_at=? WHERE season_id=? AND status='pending'",
               ((min(stamp + LEASE, utc(row['requested_at']) + RETRY_WINDOW)).isoformat(), season_id))
    return get(db, season_id)


def retry(db, season_id, attempt, error, *, now=None):
    stamp = utc(now)
    row = get(db, season_id)
    if not row or row['status'] != 'pending' or row['attempts'] != attempt:
        return
    deadline = utc(row['requested_at']) + RETRY_WINDOW
    failed = stamp >= deadline
    next_at = min(deadline, stamp + timedelta(minutes=2 ** min(max(attempt - 1, 0), 9)))
    db.execute('UPDATE home_roster_snapshots SET status=?,next_attempt_at=?,last_error_class=? WHERE season_id=? AND status=\'pending\' AND attempts=?',
               ('failed' if failed else 'pending', None if failed else next_at.isoformat(), type(error).__name__, season_id, attempt))


def players(db, season_id, home=None):
    query = 'SELECT clan_tag,player_tag,name,town_hall,role,source FROM home_roster_snapshot_players WHERE season_id=?'
    params = [season_id]
    if home is not None:
        query += ' AND clan_tag=?'
        params.append(clan_tag(home))
    return [dict(row) for row in db.execute(query + ' ORDER BY clan_tag,player_tag', params)]


def validate_players(rows):
    result, seen = [], set()
    for row in rows:
        home, player = clan_tag(row['clan_tag']), clan_tag(row['player_tag'])
        name, th, role, source = row['name'], row.get('town_hall'), row.get('role'), row['source']
        if (not isinstance(name, str) or not name.strip() or len(name) > 120
                or type(th) is not int or not 1 <= th < 100
                or role not in (None, 'leader', 'coLeader', 'admin', 'member')
                or (source == 'clan' and role is None)
                or source not in ('clan', 'war') or (home, player) in seen):
            raise ValueError('Incomplete home roster player')
        seen.add((home, player))
        result.append(dict(clan_tag=home, player_tag=player, name=name, town_hall=th, role=role, source=source))
    return sorted(result, key=lambda row: (row['clan_tag'], row['player_tag']))


def save(db, season_id, rows, *, attempt=None, now=None):
    """Atomically save a complete season in the caller's transaction."""
    rows = validate_players(rows)
    current = get(db, season_id)
    if not current or current['status'] != 'pending' or (attempt is not None and current['attempts'] != attempt):
        return False
    stamp = utc(now)
    if attempt is not None and stamp >= utc(current['requested_at']) + RETRY_WINDOW:
        retry(db, season_id, attempt, TimeoutError(), now=stamp)
        return False
    for row in rows:
        db.execute('INSERT INTO home_roster_snapshot_players(season_id,clan_tag,player_tag,name,town_hall,role,source) VALUES (?,?,?,?,?,?,?)',
                   (season_id, row['clan_tag'], row['player_tag'], row['name'], row['town_hall'], row['role'], row['source']))
    db.execute("UPDATE home_roster_snapshots SET status='saved',saved_at=?,next_attempt_at=NULL,last_error_class=NULL,"
               "return_lists_state='pending',return_lists_next_at=? WHERE season_id=?",
               (stamp.isoformat(), stamp.isoformat(), season_id))
    return True


def validate_backfill_season(db, season_id, *, allow_missing_schema=False):
    row = db.execute('SELECT label FROM seasons WHERE id=?', (season_id,)).fetchone()
    binding = db.execute('SELECT cycle FROM manage_campaign_bindings WHERE season_id=?', (season_id,)).fetchone()
    if row is None or not (binding['cycle'] == '2026-12' if binding else row['label'] == 'December 2026'):
        raise ValueError('Only the December 2026 season is approved for backfill')
    present = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='home_roster_snapshots'").fetchone()
    if not present:
        if allow_missing_schema:
            return
        raise ValueError('Home snapshot schema is unavailable')
    if get(db, season_id):
        raise ValueError('A home snapshot already exists for this season')


def backfill(db, season_id, rows, *, now=None):
    validate_backfill_season(db, season_id)
    version = db.execute('SELECT COALESCE(MAX(version),0) FROM roster_publications WHERE season_id=?', (season_id,)).fetchone()[0]
    if not request(db, season_id, version, now=now):
        raise ValueError('A home snapshot already exists for this season')
    return save(db, season_id, rows, now=now)


def summary(rows):
    rows = validate_players(rows)
    counts = {}
    for row in rows:
        counts[row['clan_tag']] = counts.get(row['clan_tag'], 0) + 1
    raw = json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    return {'clans': counts, 'players': len(rows), 'sha256': hashlib.sha256(raw).hexdigest()}
