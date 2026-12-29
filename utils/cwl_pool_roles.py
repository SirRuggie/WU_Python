"""Single SQLite owner for CWL pool-role settings, outbox, leases and receipts.

Signup triggers share the existing transaction. Discord is never called here.
The dashboard remains the sole SQLite writer; the bot uses its loopback bridge.
"""

from __future__ import annotations

import hashlib
import json
import math
import calendar
import re
import time
from datetime import datetime, timezone
from uuid import uuid4

from utils.lazy_cwl_store import expires_at_for

GUILD_ID = 644963518025826315
POOLS = ("main", "lazy")
LEASE_SECONDS = 200
ID = re.compile(r"[1-9][0-9]{14,21}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS cwl_pool_role_settings (
 pool TEXT PRIMARY KEY CHECK(pool IN ('main','lazy')), role_id TEXT,
 revision INTEGER NOT NULL DEFAULT 0, next_expiry TEXT, updated_by TEXT
);
INSERT OR IGNORE INTO cwl_pool_role_settings(pool) VALUES ('main'),('lazy');
CREATE TABLE IF NOT EXISTS cwl_pool_role_jobs (
 id TEXT PRIMARY KEY, job_key TEXT NOT NULL UNIQUE, pool TEXT NOT NULL,
 role_id TEXT NOT NULL, setting_revision INTEGER NOT NULL,
 kind TEXT NOT NULL, intent TEXT NOT NULL DEFAULT 'add', season_id INTEGER, cycle_cutoff REAL NOT NULL DEFAULT 0, user_id TEXT, cursor TEXT NOT NULL DEFAULT '0',
 generation INTEGER NOT NULL DEFAULT 1, requested_at REAL NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'pending',
 attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL DEFAULT 0,
 lease_token TEXT, lease_until REAL, message TEXT,
 created_at REAL NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS cwl_pool_roles_ready
 ON cwl_pool_role_jobs(state,next_at,created_at);
CREATE INDEX IF NOT EXISTS cwl_pool_roles_pool ON cwl_pool_role_jobs(pool,setting_revision,kind,state);
CREATE TABLE IF NOT EXISTS cwl_pool_role_clock (
 id INTEGER PRIMARY KEY CHECK(id=1), next_at REAL NOT NULL, last_prune REAL NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO cwl_pool_role_clock(id,next_at) VALUES (1,0);
CREATE TABLE IF NOT EXISTS cwl_pool_role_audit (
 id INTEGER PRIMARY KEY, pool TEXT NOT NULL, role_id TEXT, user_id TEXT,
 actor_id TEXT, action TEXT NOT NULL, details_json TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class Conflict(ValueError):
    pass


def active_season(db):
    row = db.execute(
        "SELECT x.id FROM member_season m JOIN seasons x ON x.id=m.season_id WHERE m.id=1 AND x.status='draft'"
    ).fetchone()
    return row[0] if row else None


def members(db, pool, season_id=None):
    season_id = active_season(db) if season_id is None else season_id
    return [
        row[0]
        for row in db.execute(
            "SELECT DISTINCT user_id FROM signups WHERE season_id=? AND pool=? ORDER BY user_id",
            (season_id, pool),
        )
        if ID.fullmatch(row[0])
    ]


def member_basis(db, pool):
    return hashlib.sha256(
        json.dumps([active_season(db), members(db, pool)]).encode()
    ).hexdigest()


def initialize(db):
    db.executescript(SCHEMA)
    if "requested_at" not in {
        r[1] for r in db.execute("PRAGMA table_info(cwl_pool_role_jobs)")
    }:
        db.execute(
            "ALTER TABLE cwl_pool_role_jobs ADD COLUMN requested_at REAL NOT NULL DEFAULT 0"
        )
        db.execute("UPDATE cwl_pool_role_jobs SET requested_at=created_at")

    if "last_prune" not in {
        r[1] for r in db.execute("PRAGMA table_info(cwl_pool_role_clock)")
    }:
        db.execute(
            "ALTER TABLE cwl_pool_role_clock ADD COLUMN last_prune REAL NOT NULL DEFAULT 0"
        )

    columns = {r[1] for r in db.execute("PRAGMA table_info(cwl_pool_role_jobs)")}
    for name, declaration in (
        ("intent", "TEXT NOT NULL DEFAULT 'add'"),
        ("season_id", "INTEGER"),
        ("cycle_cutoff", "REAL NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            db.execute(
                f"ALTER TABLE cwl_pool_role_jobs ADD COLUMN {name} {declaration}"
            )
    clock_columns = {r[1] for r in db.execute("PRAGMA table_info(cwl_pool_role_clock)")}
    for name, declaration in (
        ("progress_version", "INTEGER NOT NULL DEFAULT 0"),
        ("last_backup_version", "INTEGER NOT NULL DEFAULT 0"),
        ("last_backup_attempt", "REAL NOT NULL DEFAULT 0"),
        (
            "recovery_paused",
            "INTEGER NOT NULL DEFAULT 0 CHECK(recovery_paused IN (0,1))",
        ),
    ):
        if name not in clock_columns:
            db.execute(
                f"ALTER TABLE cwl_pool_role_clock ADD COLUMN {name} {declaration}"
            )
    # Only the member-facing draft season participates. A job retains its own
    # season scope; unarchived historical drafts never contribute to its count.
    stamp = "((julianday('now')-2440587.5)*86400.0)"

    def enqueue(uid, pool, season, intent):
        supersede = (
            f"""UPDATE cwl_pool_role_jobs SET state='superseded',lease_token=NULL
          WHERE kind='remove' AND user_id={uid} AND state IN ('pending','leased')
          AND role_id IN (SELECT role_id FROM cwl_pool_role_settings WHERE pool={pool})
          AND {season}=(SELECT season_id FROM member_season WHERE id=1);"""
            if intent == "add"
            else ""
        )
        cancel_guard = (
            f" AND NOT EXISTS (SELECT 1 FROM signups s WHERE s.season_id={season} AND s.pool={pool} AND s.user_id={uid})"
            if intent == "cancel"
            else ""
        )
        return supersede + f"""
        INSERT INTO cwl_pool_role_jobs
          (id,job_key,pool,role_id,setting_revision,kind,intent,season_id,user_id,requested_at)
        SELECT lower(hex(randomblob(16))),
          'sync:'||r.pool||':'||{season}||':'||{uid}||':'||r.revision,
          r.pool,r.role_id,r.revision,'sync','{intent}',{season},{uid},{stamp}
        FROM cwl_pool_role_settings r WHERE r.pool={pool}
          AND r.role_id IS NOT NULL AND {uid}<>''
          AND {season}=(SELECT season_id FROM member_season WHERE id=1)
          AND EXISTS(SELECT 1 FROM seasons WHERE id={season} AND status='draft')
          AND {uid} NOT GLOB '*[^0-9]*' AND length({uid}) BETWEEN 15 AND 22
          AND substr({uid},1,1)<>'0' {cancel_guard}
        ON CONFLICT(job_key) DO UPDATE SET generation=generation+1,
          intent=excluded.intent,season_id=excluded.season_id,
          state='pending',attempts=0,next_at=0,lease_token=NULL,lease_until=NULL,requested_at={stamp};
        """

    for event, name, body in (
        (
            "INSERT",
            "insert",
            enqueue("NEW.user_id", "NEW.pool", "NEW.season_id", "add"),
        ),
        (
            "DELETE",
            "delete",
            enqueue("OLD.user_id", "OLD.pool", "OLD.season_id", "cancel"),
        ),
        (
            "UPDATE",
            "update",
            enqueue("OLD.user_id", "OLD.pool", "OLD.season_id", "cancel")
            + enqueue("NEW.user_id", "NEW.pool", "NEW.season_id", "add"),
        ),
    ):
        for suffix in ("", "_v2", "_v3"):
            db.execute(f"DROP TRIGGER IF EXISTS cwl_pool_role_{name}{suffix}")
        condition = (
            "WHEN OLD.user_id<>NEW.user_id OR OLD.pool<>NEW.pool OR OLD.season_id<>NEW.season_id"
            if event == "UPDATE"
            else ""
        )
        db.executescript(
            f"CREATE TRIGGER IF NOT EXISTS cwl_pool_role_{name}_v4 AFTER {event} ON signups {condition} BEGIN {body} END;"
        )

    # Only a deliberate season switch backfills its existing signups.
    db.execute("DROP TRIGGER IF EXISTS cwl_pool_role_season_v1")
    db.executescript(f"""
        CREATE TRIGGER IF NOT EXISTS cwl_pool_role_season_v2
        AFTER UPDATE OF season_id ON member_season
        WHEN OLD.season_id IS NOT NEW.season_id
        BEGIN
          INSERT INTO cwl_pool_role_jobs
            (id,job_key,pool,role_id,setting_revision,kind,intent,season_id,user_id,requested_at)
          SELECT lower(hex(randomblob(16))),
            'sync:'||r.pool||':'||NEW.season_id||':'||s.user_id||':'||r.revision,
            r.pool,r.role_id,r.revision,'sync','add',NEW.season_id,s.user_id,{stamp}
          FROM cwl_pool_role_settings r
          JOIN (SELECT DISTINCT season_id,pool,user_id FROM signups) s
            ON s.pool=r.pool AND s.season_id=NEW.season_id
          WHERE r.role_id IS NOT NULL
            AND EXISTS(SELECT 1 FROM seasons WHERE id=NEW.season_id AND status='draft')
            AND s.user_id NOT GLOB '*[^0-9]*' AND length(s.user_id) BETWEEN 15 AND 22
            AND substr(s.user_id,1,1)<>'0'
          ON CONFLICT(job_key) DO UPDATE SET generation=generation+1,
            intent='add',state='pending',attempts=0,next_at=0,
            lease_token=NULL,lease_until=NULL
          WHERE cwl_pool_role_jobs.requested_at >= COALESCE((
            SELECT CAST(strftime('%s',next_expiry,'-1 month') AS REAL)
            FROM cwl_pool_role_settings WHERE pool=excluded.pool
          ),0);
        END;
    """)


def recovery_paused(db):
    return bool(
        db.execute(
            "SELECT recovery_paused FROM cwl_pool_role_clock WHERE id=1"
        ).fetchone()[0]
    )



def work_state(db, *, recovery_error=None, last_contact, now):
    """Read configured role health without changing progress or queue state."""
    if not any(configured_role_ids(db).values()):
        return "ok"
    if recovery_error or recovery_paused(db):
        return "paused"
    if now - last_contact > 120:
        return "unavailable"
    return "ok"

def clear_pause_if_off(db):
    if db.execute(
        "SELECT 1 FROM cwl_pool_role_settings WHERE role_id IS NOT NULL"
    ).fetchone():
        return False
    db.execute(
        "UPDATE cwl_pool_role_clock SET recovery_paused=0,progress_version=progress_version+1 WHERE id=1 AND recovery_paused=1"
    )
    return True


def pause_recovery(db):
    db.execute(
        "UPDATE cwl_pool_role_clock SET recovery_paused=1,progress_version=progress_version+1 WHERE id=1 AND recovery_paused=0"
    )


def audit(db, pool, action, details, *, role_id=None, user_id=None, actor_id=None):
    db.execute(
        "INSERT INTO cwl_pool_role_audit(pool,role_id,user_id,actor_id,action,details_json) "
        "VALUES (?,?,?,?,?,?)",
        (pool, role_id, user_id, actor_id, action, json.dumps(details)),
    )


def configured_role_ids(db):
    """Read the two configured pool roles without touching worker progress."""
    result = {"main": None, "lazy": None}
    for row in db.execute("SELECT pool,role_id FROM cwl_pool_role_settings"):
        if row["pool"] in result:
            result[row["pool"]] = str(row["role_id"]) if row["role_id"] else None
    return result


def snapshot(db):
    result = []
    for row in db.execute("SELECT * FROM cwl_pool_role_settings ORDER BY pool"):
        setting = dict(row)
        scan = db.execute(
            "SELECT * FROM cwl_pool_role_jobs WHERE pool=? AND setting_revision=? "
            "AND kind='scan' AND state<>'superseded' ORDER BY created_at DESC,id DESC LIMIT 1",
            (row["pool"], row["revision"]),
        ).fetchone()
        base = "pool=? AND setting_revision=? AND state<>'superseded'"
        args = [row["pool"], row["revision"]]
        condition = base + " AND kind='sync'"
        stage = "signup"
        scanning = bool(scan and scan["state"] in ("pending", "leased"))
        if scan:
            prefix = f"expiry:{row['pool']}:{row['revision']}:"
            cutoff = datetime.fromisoformat(scan["job_key"][len(prefix) :]).timestamp()
            removal = base + " AND kind='remove' AND job_key LIKE ?"
            removal_args = [*args, scan["job_key"] + ":%"]
            waiting = db.execute(
                "SELECT 1 FROM cwl_pool_role_jobs WHERE "
                + removal
                + " AND state IN ('pending','leased') LIMIT 1",
                removal_args,
            ).fetchone()
            newer = db.execute(
                "SELECT 1 FROM cwl_pool_role_jobs WHERE "
                + base
                + " AND kind='sync' AND requested_at>=? LIMIT 1",
                [*args, cutoff],
            ).fetchone()
            if scanning or waiting or not newer:
                condition, args, stage = removal, removal_args, "expiry"
            else:
                condition += " AND requested_at>=?"
                args.append(cutoff)
        counts = {
            r[0]: r[1]
            for r in db.execute(
                "SELECT state,COUNT(*) FROM cwl_pool_role_jobs WHERE "
                + condition
                + " GROUP BY state",
                args,
            )
        }
        failure = db.execute(
            "SELECT message FROM cwl_pool_role_jobs WHERE "
            + condition
            + " AND message<>'' AND state IN ('failed','pending','leased') "
            "ORDER BY requested_at DESC,created_at DESC LIMIT 1",
            args,
        ).fetchone()
        if scan and scan["state"] in ("failed", "pending") and scan["message"]:
            failure = [scan["message"]]
        setting.update(
            member_count=len(members(db, row["pool"])),
            member_basis=member_basis(db, row["pool"]),
            progress=counts,
            scanning=scanning,
            stage=stage,
            failure=failure[0] if failure else None,
        )
        result.append(setting)
    waiting = db.execute(
        "SELECT COUNT(*) FROM cwl_pool_role_jobs j "
        "JOIN cwl_pool_role_settings s ON s.pool=j.pool AND s.role_id=j.role_id "
        "AND s.revision=j.setting_revision "
        "WHERE j.state IN ('pending','leased') "
        "AND (j.season_id IS NULL OR j.season_id=?)",
        (active_season(db),),
    ).fetchone()[0]
    return {"pools": result, "season_id": active_season(db), "waiting": waiting}


def _insert(db, key, setting, kind, uid=None):
    db.execute(
        "INSERT OR IGNORE INTO cwl_pool_role_jobs"
        "(id,job_key,pool,role_id,setting_revision,kind,user_id,requested_at,intent,season_id,cycle_cutoff) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            uuid4().hex,
            key,
            setting["pool"],
            setting["role_id"],
            setting.get("revision", setting.get("setting_revision")),
            kind,
            uid,
            time.time(),
            setting.get("intent", "add"),
            setting.get("season_id"),
            setting.get("cycle_cutoff", 0),
        ),
    )


def save(db, pool, role_id, revision, basis, actor, *, now=None):
    if pool not in POOLS or (role_id is not None and not ID.fullmatch(role_id)):
        raise ValueError("Choose a valid pool and role.")
    if type(revision) is not int:
        raise ValueError("Invalid settings revision.")
    old = db.execute(
        "SELECT * FROM cwl_pool_role_settings WHERE pool=?", (pool,)
    ).fetchone()
    if old["revision"] != revision or member_basis(db, pool) != basis:
        raise Conflict("Signups or settings changed. Review the count again.")
    clear_pause_if_off(db)
    if role_id == old["role_id"]:
        return snapshot(db)  # A same-role Save never discards cleanup/cancel work.
    now = now or datetime.now(timezone.utc)
    next_expiry = (
        expires_at_for(now, section="MAIN" if pool == "main" else "FWA").isoformat()
        if role_id
        else None
    )
    db.execute(
        "UPDATE cwl_pool_role_settings SET role_id=?,revision=revision+1,next_expiry=?,"
        "updated_by=? WHERE pool=?",
        (role_id, next_expiry, actor, pool),
    )
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='superseded',lease_token=NULL "
        "WHERE pool=? AND state IN ('pending','leased')",
        (pool,),
    )
    clear_pause_if_off(db)

    setting = dict(old) | {
        "role_id": role_id,
        "revision": revision + 1,
        "season_id": active_season(db),
    }
    if role_id:
        for uid in members(db, pool):
            _insert(
                db,
                f"sync:{pool}:{active_season(db)}:{uid}:{revision+1}",
                setting,
                "sync",
                uid,
            )
    audit(
        db,
        pool,
        "setting_saved",
        {"before": old["role_id"], "after": role_id},
        role_id=role_id,
        actor_id=actor,
    )
    return snapshot(db)



def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        parsed = parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        return parsed.timestamp()
    except (ValueError, OverflowError):
        return None


def _restart_cutoff(setting, now):
    due = datetime.fromisoformat(setting["next_expiry"])
    if due.tzinfo is None:
        raise Conflict("Role work settings are invalid. Refresh before restarting.")
    if due <= now:
        following = expires_at_for(
            due, section="MAIN" if setting["pool"] == "main" else "FWA"
        )
        while following <= now:
            due, following = following, expires_at_for(
                following, section="MAIN" if setting["pool"] == "main" else "FWA"
            )
        return due.timestamp()
    month = due.month - 1 or 12
    year = due.year if due.month > 1 else due.year - 1
    return due.replace(
        year=year, month=month, day=min(due.day, calendar.monthrange(year, month)[1])
    ).timestamp()


def _restart_inputs(db):
    settings = [dict(row) for row in db.execute("SELECT * FROM cwl_pool_role_settings")]
    jobs = [dict(row) for row in db.execute("SELECT * FROM cwl_pool_role_jobs")]
    if len(settings) != 2 or {row["pool"] for row in settings} != set(POOLS):
        raise Conflict("Role work settings are invalid. Refresh before restarting.")
    for row in settings:
        if (
            type(row["revision"]) is not int
            or row["revision"] < 0
            or (row["role_id"] is not None and (
                not isinstance(row["role_id"], str) or not ID.fullmatch(row["role_id"])
            ))
            or (row["role_id"] and _timestamp(row["next_expiry"]) is None)
        ):
            raise Conflict("Role work settings are invalid. Refresh before restarting.")
    for job in jobs:
        numeric = ("requested_at", "cycle_cutoff", "next_at", "created_at")
        if (
            job["pool"] not in POOLS
            or not isinstance(job["role_id"], str)
            or not ID.fullmatch(job["role_id"])
            or type(job["setting_revision"]) is not int
            or job["setting_revision"] < 0
            or job["kind"] not in ("sync", "remove", "scan")
            or job["intent"] not in ("add", "cancel")
            or job["state"] not in ("pending", "leased", "done", "failed", "superseded")
            or type(job["generation"]) is not int
            or job["generation"] < 1
            or type(job["attempts"]) is not int
            or job["attempts"] < 0
            or not isinstance(job["cursor"], str)
            or not job["cursor"].isdigit()
            or any(type(job[key]) not in (int, float) or not math.isfinite(job[key]) for key in numeric)
            or (job["kind"] != "scan" and (
                not isinstance(job["user_id"], str) or not ID.fullmatch(job["user_id"])
            ))
            or (job["season_id"] is not None and (
                type(job["season_id"]) is not int or job["season_id"] < 1
            ))
            or (job["state"] == "leased" and (
                not isinstance(job["lease_token"], str)
                or not job["lease_token"]
                or type(job["lease_until"]) not in (int, float)
                or not math.isfinite(job["lease_until"])
            ))
        ):
            raise Conflict("Stored role work is invalid. Refresh before restarting.")
    return settings, jobs


def _audit_signup_proof(db, signup):
    transitions = {
        "member_signup", "staff_signup", "member_pool_change", "staff_pool_change",
        "member_withdrawal", "staff_remove_signup",
    }
    for event in db.execute(
        "SELECT action,before_json,after_json,created_at FROM roster_audit "
        "WHERE season_id=? AND tag=? ORDER BY id DESC",
        (signup["season_id"], signup["tag"]),
    ):
        if event["action"] not in transitions:
            continue
        try:
            before = json.loads(event["before_json"]) if event["before_json"] else None
            after = json.loads(event["after_json"]) if event["after_json"] else None
        except (ValueError, TypeError):
            return None
        if event["action"] in ("member_signup", "staff_signup") and before is not None:
            continue  # An ordinary edit is not a new registration.
        if (
            not isinstance(after, dict)
            or after.get("user_id") != signup["user_id"]
            or after.get("pool") != signup["pool"]
            or after.get("season_id") != signup["season_id"]
            or after.get("tag") != signup["tag"]
        ):
            return None  # A prior registration cannot prove the current one.
        return _timestamp(event["created_at"])
    return None


def restart(db, expectations, actor, *, recovery_error=None, now=None):
    """Resume role work atomically while retaining expiry and unfinished intents."""
    now = now or datetime.now(timezone.utc)
    settings, jobs = _restart_inputs(db)
    if not any(setting["role_id"] for setting in settings) or (
        not recovery_error and not recovery_paused(db)
    ):
        raise Conflict("Role work is not paused. Refresh the current state.")
    for setting in settings:
        expected = expectations[setting["pool"]]
        if setting["revision"] != expected["revision"] or member_basis(db, setting["pool"]) != expected["member_basis"]:
            raise Conflict("Signups or settings changed. Review the count again.")
    season = active_season(db)
    unverified = {pool: 0 for pool in POOLS}
    unverified_members = set()
    queued = {pool: 0 for pool in POOLS}
    for setting in settings:
        if not setting["role_id"] or season is None:
            continue
        cutoff = _restart_cutoff(setting, now)
        for uid in members(db, setting["pool"], season):
            existing = [
                job for job in jobs
                if job["pool"] == setting["pool"]
                and job["role_id"] == setting["role_id"]
                and job["setting_revision"] == setting["revision"]
                and job["season_id"] == season
                and job["kind"] == "sync"
                and job["intent"] == "add"
                and job["user_id"] == uid
            ]
            proven = [job for job in existing if job["requested_at"] >= cutoff]
            if proven:
                job = max(proven, key=lambda row: (row["requested_at"], row["created_at"]))
                db.execute(
                    "UPDATE cwl_pool_role_jobs SET generation=generation+1,state='pending',"
                    "attempts=0,next_at=0,lease_token=NULL,lease_until=NULL,message=NULL WHERE id=?",
                    (job["id"],),
                )
                queued[setting["pool"]] += 1
                continue
            signups = [dict(row) for row in db.execute(
                "SELECT * FROM signups WHERE season_id=? AND pool=? AND user_id=?",
                (season, setting["pool"], uid),
            )]
            times = [_audit_signup_proof(db, row) for row in signups]
            recent = [stamp for stamp in times if stamp is not None and stamp >= cutoff]
            if recent:
                stamp = max(recent)
                key = f"sync:{setting['pool']}:{season}:{uid}:{setting['revision']}"
                # Preserve a cancellation receipt while keeping the new add on
                # the canonical key that a later withdrawal supersedes.
                db.execute(
                    "UPDATE cwl_pool_role_jobs SET job_key='retained:'||id "
                    "WHERE job_key=?",
                    (key,),
                )
                db.execute(
                    "INSERT INTO cwl_pool_role_jobs "
                    "(id,job_key,pool,role_id,setting_revision,kind,intent,season_id,user_id,requested_at) "
                    "VALUES (?,?,?,?,?,'sync','add',?,?,?)",
                    (uuid4().hex, key, setting["pool"], setting["role_id"],
                     setting["revision"], season, uid, stamp),
                )
                queued[setting["pool"]] += 1
            elif not all(
                (proof is not None and proof < cutoff)
                or (
                    (updated := _timestamp(signup["updated_at"])) is not None
                    and updated < cutoff
                )
                for signup, proof in zip(signups, times)
            ):
                unverified[setting["pool"]] += 1
                unverified_members.add(uid)
    # Preserve the pending operation's meaning and cursor while fencing every old lease.
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='pending',generation=generation+1,"
        "attempts=0,next_at=0,lease_token=NULL,lease_until=NULL WHERE state='leased'"
    )
    db.execute(
        "UPDATE cwl_pool_role_clock SET recovery_paused=0,progress_version=progress_version+1 WHERE id=1"
    )
    counts = {"unverified": unverified, "unverified_count": len(unverified_members)}
    audit(db, "all", "work_restarted", {"queued": queued} | counts, actor_id=actor)
    return snapshot(db) | counts


def _due(db, now):
    for row in db.execute(
        "SELECT * FROM cwl_pool_role_settings WHERE role_id IS NOT NULL"
    ).fetchall():
        due = datetime.fromisoformat(row["next_expiry"])
        if due > now:
            continue
        # Catch up once at the latest due cycle, using the saved-list calculation.
        following = expires_at_for(
            due, section="MAIN" if row["pool"] == "main" else "FWA"
        )
        while following <= now:
            due, following = following, expires_at_for(
                following, section="MAIN" if row["pool"] == "main" else "FWA"
            )
        db.execute(
            "UPDATE cwl_pool_role_jobs SET state='superseded',lease_token=NULL "
            "WHERE pool=? AND setting_revision=? AND kind='sync' "
            "AND state IN ('pending','leased') AND requested_at<?",
            (row["pool"], row["revision"], due.timestamp()),
        )
        setting = dict(row) | {"cycle_cutoff": due.timestamp()}
        _insert(
            db,
            f"expiry:{row['pool']}:{row['revision']}:{due.isoformat()}",
            setting,
            "scan",
        )
        db.execute(
            "UPDATE cwl_pool_role_settings SET next_expiry=? WHERE pool=?",
            (following.isoformat(), row["pool"]),
        )


def _valid(db, job):
    if job["season_id"] is not None and job["season_id"] != active_season(db):
        return False
    return db.execute(
        "SELECT 1 FROM cwl_pool_role_settings WHERE pool=? AND role_id=? "
        "AND revision=?",
        (job["pool"], job["role_id"], job["setting_revision"]),
    ).fetchone()


def desired(db, job):
    if job["kind"] == "remove":
        return False
    # If the operator chooses the same physical role for both pools, retain it
    # while this member is signed up in either configured pool.
    return any(
        job["user_id"] in members(db, row[0], job["season_id"])
        for row in db.execute(
            "SELECT pool FROM cwl_pool_role_settings WHERE role_id=?", (job["role_id"],)
        )
    )


def skip_change(db, job):
    if job["kind"] == "sync" and job["intent"] == "cancel":
        return desired(db, job)  # Retain an existing role, never add on cancel.
    if job["kind"] == "remove":
        return bool(
            db.execute(
                "SELECT 1 FROM cwl_pool_role_jobs j JOIN cwl_pool_role_settings r ON r.pool=j.pool AND r.role_id=j.role_id AND r.revision=j.setting_revision WHERE j.kind='sync' AND j.intent='add' AND j.user_id=? AND j.role_id=? AND j.season_id=? AND j.requested_at>=? LIMIT 1",
                (
                    job["user_id"],
                    job["role_id"],
                    active_season(db),
                    job["cycle_cutoff"],
                ),
            ).fetchone()
        )
    return False


def claim(db, *, now=None):
    if recovery_paused(db):
        return None
    now = now or datetime.now(timezone.utc)
    _due(db, now)
    stamp = now.timestamp()
    last = db.execute(
        "SELECT last_prune FROM cwl_pool_role_clock WHERE id=1"
    ).fetchone()[0]
    if (
        stamp - last > 86400
        and db.execute(
            "SELECT 1 FROM cwl_pool_role_settings WHERE role_id IS NOT NULL"
        ).fetchone()
    ):
        db.execute(
            "DELETE FROM cwl_pool_role_jobs WHERE state IN ('done','failed','superseded') AND created_at<?",
            (stamp - 90 * 86400,),
        )
        db.execute(
            "DELETE FROM cwl_pool_role_audit WHERE action<>'setting_saved' AND unixepoch(created_at)<?",
            (stamp - 90 * 86400,),
        )
        db.execute("UPDATE cwl_pool_role_clock SET last_prune=? WHERE id=1", (stamp,))
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='pending',lease_token=NULL,message=COALESCE(message,'Role work was not confirmed. Checking current roles.') WHERE state='leased' "
        "AND lease_until<=?",
        (stamp,),
    )
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='superseded' WHERE state='pending' AND NOT EXISTS "
        "(SELECT 1 FROM cwl_pool_role_settings r WHERE r.pool=cwl_pool_role_jobs.pool "
        "AND r.role_id=cwl_pool_role_jobs.role_id AND r.revision=cwl_pool_role_jobs.setting_revision)"
    )
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='superseded',lease_token=NULL WHERE season_id IS NOT NULL AND (season_id<>? OR ? IS NULL) AND state IN ('pending','leased')",
        (active_season(db), active_season(db)),
    )
    row = db.execute(
        "SELECT * FROM cwl_pool_role_jobs WHERE state='pending' AND next_at<=? "
        "ORDER BY CASE kind WHEN 'scan' THEN 0 WHEN 'remove' THEN 1 ELSE 2 END,created_at,id LIMIT 1",
        (stamp,),
    ).fetchone()
    if row is None:
        return None
    job = dict(row)
    clock = db.execute("SELECT next_at FROM cwl_pool_role_clock WHERE id=1").fetchone()[
        0
    ]
    if stamp < clock:
        return None
    db.execute("UPDATE cwl_pool_role_clock SET next_at=? WHERE id=1", (stamp + 3,))
    token = uuid4().hex
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state='leased',lease_token=?,lease_until=?,"
        "attempts=attempts+1 WHERE id=?",
        (token, stamp + LEASE_SECONDS, job["id"]),
    )
    return job | {
        "lease_token": token,
        "lease_until": stamp + LEASE_SECONDS,
        "desired": desired(db, job) if job["kind"] != "scan" else None,
        "skip": skip_change(db, job),
    }


def owned(db, job_id, token, generation):
    if recovery_paused(db):
        return None
    row = db.execute(
        "SELECT * FROM cwl_pool_role_jobs WHERE id=? AND state='leased' "
        "AND lease_token=? AND generation=?",
        (job_id, token, generation),
    ).fetchone()
    return (
        dict(row)
        if row
        and row["lease_until"]
        and row["lease_until"] > time.time()
        and _valid(db, row)
        else None
    )


def validate(db, job_id, token, generation):
    job = owned(db, job_id, token, generation)
    return {
        "valid": bool(job),
        "desired": desired(db, job) if job and job["kind"] != "scan" else None,
        "skip": skip_change(db, job) if job else False,
    }


def finish(
    db,
    job_id,
    token,
    generation,
    *,
    message="",
    failed=False,
    retry=False,
    page=None,
    cursor=None,
):
    job = owned(db, job_id, token, generation)
    if job is None:
        return {"accepted": False}
    if page is not None:
        if (
            job["kind"] != "scan"
            or not isinstance(page, list)
            or len(page) > 1000
            or any(not isinstance(uid, str) or not ID.fullmatch(uid) for uid in page)
            or not isinstance(cursor, str)
            or not re.fullmatch(r"0|[1-9][0-9]{0,21}", cursor)
        ):
            raise ValueError("Invalid expiry page.")
        if int(cursor) < int(job["cursor"]) or (
            page and int(cursor) <= int(job["cursor"])
        ):
            raise ValueError("Expiry cursor did not advance.")
        for uid in set(page):
            _insert(db, f"{job['job_key']}:{uid}", job, "remove", uid)
        if int(cursor) > int(job["cursor"]):
            db.execute(
                "UPDATE cwl_pool_role_jobs SET cursor=?,state='pending',lease_token=NULL "
                "WHERE id=?",
                (cursor, job_id),
            )
            return {"accepted": True}
    if retry:
        db.execute(
            "UPDATE cwl_pool_role_jobs SET state='pending',message=?,next_at=?,lease_token=NULL WHERE id=?",
            (
                message[:250],
                time.time() + min(3600, 30 * max(1, job["attempts"])),
                job_id,
            ),
        )
        if job["attempts"] == 1 or job.get("message") != message[:250]:
            audit(
                db,
                job["pool"],
                "role_retry",
                {"job_id": job_id, "message": message[:250]},
                role_id=job["role_id"],
                user_id=job["user_id"],
                actor_id="bot",
            )
        return {"accepted": True}
    status = "failed" if failed else "done"
    db.execute(
        "UPDATE cwl_pool_role_jobs SET state=?,message=?,lease_token=NULL WHERE id=?",
        (status, message[:250], job_id),
    )
    audit(
        db,
        job["pool"],
        "role_" + status,
        {"job_id": job_id, "kind": job["kind"], "message": message[:250]},
        role_id=job["role_id"],
        user_id=job["user_id"],
        actor_id="bot",
    )
    return {"accepted": True}


# Role progress is locally committed with SQLite FULL synchronous durability.
# Its separate recovery snapshot never changes the dashboard head/revision.
PROGRESS_TABLES = (
    "cwl_pool_role_settings",
    "cwl_pool_role_jobs",
    "cwl_pool_role_clock",
    "cwl_pool_role_audit",
)


def progress_image(db):
    tables = {}
    for table in PROGRESS_TABLES:
        columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
        if not columns:
            return None
        tables[table] = {
            "columns": columns,
            "rows": [list(row) for row in db.execute(f"SELECT * FROM {table}")],
        }
    clock = dict(
        zip(
            tables[PROGRESS_TABLES[2]]["columns"], tables[PROGRESS_TABLES[2]]["rows"][0]
        )
    )
    raw = json.dumps({"format": 1, "tables": tables}, separators=(",", ":")).encode()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("Role progress recovery image is too large.")
    import zlib

    payload = zlib.compress(raw)
    if len(payload) > 12 * 1024 * 1024:
        raise ValueError("Role progress recovery image exceeds its backup limit.")
    return {
        "format": 1,
        "payload": payload,
        "raw_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "version": clock["progress_version"],
    }


def decode_progress(image):
    import zlib

    if not image or image.get("format") != 1:
        raise ValueError("Role progress recovery format is unavailable.")
    unpacker = zlib.decompressobj()
    raw = unpacker.decompress(image["payload"], 32 * 1024 * 1024 + 1)
    if (
        len(raw) > 32 * 1024 * 1024
        or not unpacker.eof
        or unpacker.unused_data
        or len(raw) != image["raw_bytes"]
        or hashlib.sha256(raw).hexdigest() != image["sha256"]
    ):
        raise ValueError("Role progress recovery checksum failed.")
    value = json.loads(raw)
    if value.get("format") != 1 or set(value.get("tables", {})) != set(PROGRESS_TABLES):
        raise ValueError("Role progress recovery tables are invalid.")
    return value["tables"]


def recover_progress(db, image):
    """Merge only matching intents; the Mongo head owns signups and settings."""
    tables = decode_progress(image)
    decoded = {}
    for table in PROGRESS_TABLES:
        columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
        data = tables[table]
        if data.get("columns") != columns or not isinstance(data.get("rows"), list):
            raise ValueError("Role progress recovery schema does not match.")
        if any(
            not isinstance(row, list) or len(row) != len(columns)
            for row in data["rows"]
        ):
            raise ValueError("Role progress recovery row is invalid.")
        decoded[table] = [dict(zip(columns, row)) for row in data["rows"]]
    clocks = decoded[PROGRESS_TABLES[2]]
    if (
        len(clocks) != 1
        or clocks[0]["id"] != 1
        or clocks[0]["progress_version"] != image["version"]
    ):
        raise ValueError("Role progress recovery version is invalid.")
    current_clock = db.execute(
        "SELECT * FROM cwl_pool_role_clock WHERE id=1"
    ).fetchone()
    if image["version"] < current_clock["progress_version"]:
        return {"restored": 0, "older": True}
    settings = {row["pool"]: row for row in decoded[PROGRESS_TABLES[0]]}
    current = {
        row["pool"]: dict(row)
        for row in db.execute("SELECT * FROM cwl_pool_role_settings")
    }
    compatible = {
        pool
        for pool, row in settings.items()
        if pool in current
        and row["role_id"] is not None
        and (row["role_id"], row["revision"])
        == (current[pool]["role_id"], current[pool]["revision"])
    }
    restored = 0
    for job in decoded[PROGRESS_TABLES[1]]:
        if job["pool"] not in compatible or not _valid(db, job):
            continue
        if job["state"] not in ("pending", "leased", "done", "failed", "superseded"):
            raise ValueError("Invalid recovered role state.")
        existing = db.execute(
            "SELECT * FROM cwl_pool_role_jobs WHERE id=?", (job["id"],)
        ).fetchone()
        if existing:
            if (
                existing["generation"] != job["generation"]
                or existing["job_key"] != job["job_key"]
                or existing["intent"] != job["intent"]
            ):
                continue
            if existing["state"] in ("done", "failed", "superseded") and job[
                "state"
            ] in ("pending", "leased"):
                continue
            fields = (
                "state",
                "attempts",
                "next_at",
                "lease_token",
                "lease_until",
                "message",
                "cursor",
                "cycle_cutoff",
            )
            db.execute(
                "UPDATE cwl_pool_role_jobs SET "
                + ",".join(field + "=?" for field in fields)
                + " WHERE id=?",
                tuple(job[field] for field in fields) + (job["id"],),
            )
        elif (
            job["kind"] in ("scan", "remove")
            and job["job_key"].startswith(
                f"expiry:{job['pool']}:{job['setting_revision']}:"
            )
            and job["cycle_cutoff"] > 0
        ):
            columns = tables[PROGRESS_TABLES[1]]["columns"]
            db.execute(
                "INSERT INTO cwl_pool_role_jobs ("
                + ",".join(columns)
                + ") VALUES ("
                + ",".join("?" for _ in columns)
                + ")",
                tuple(job[column] for column in columns),
            )
        else:
            continue  # Never restore a signup intent missing from the authoritative head.
        restored += 1
    if compatible and clocks[0]["recovery_paused"]:
        pause_recovery(db)
    for pool in compatible:
        old, new = current[pool]["next_expiry"], settings[pool]["next_expiry"]
        if new and (
            not old or datetime.fromisoformat(new) > datetime.fromisoformat(old)
        ):
            db.execute(
                "UPDATE cwl_pool_role_settings SET next_expiry=? WHERE pool=?",
                (new, pool),
            )
    for row in decoded[PROGRESS_TABLES[3]]:
        if not row["action"].startswith("role_") or row["pool"] not in compatible:
            continue
        try:
            job_id = json.loads(row["details_json"])["job_id"]
        except (ValueError, KeyError, TypeError):
            continue
        if not db.execute(
            "SELECT 1 FROM cwl_pool_role_jobs WHERE id=? AND pool=? AND role_id=?",
            (job_id, row["pool"], row["role_id"]),
        ).fetchone():
            continue
        columns = tables[PROGRESS_TABLES[3]]["columns"]
        db.execute(
            "INSERT OR IGNORE INTO cwl_pool_role_audit ("
            + ",".join(columns)
            + ") VALUES ("
            + ",".join("?" for _ in columns)
            + ")",
            tuple(row[column] for column in columns),
        )
    db.execute(
        "UPDATE cwl_pool_role_clock SET progress_version=MAX(progress_version,?),next_at=MAX(next_at,?),last_prune=MAX(last_prune,?),last_backup_attempt=MAX(last_backup_attempt,?),last_backup_version=MAX(last_backup_version,?) WHERE id=1",
        tuple(
            clocks[0][field]
            for field in (
                "progress_version",
                "next_at",
                "last_prune",
                "last_backup_attempt",
                "last_backup_version",
            )
        ),
    )
    covered = {
        (row["id"], row["generation"], row["job_key"], row["intent"])
        for row in decoded[PROGRESS_TABLES[1]]
        if row["pool"] in compatible
    }
    uncovered = any(
        (row["id"], row["generation"], row["job_key"], row["intent"]) not in covered
        for row in db.execute(
            "SELECT id,generation,job_key,intent FROM cwl_pool_role_jobs WHERE state IN ('pending','leased')"
        )
    )
    return {"restored": restored, "older": False, "uncovered": uncovered}


def local_progress(path):
    """Read only the actual local copy preserved by this startup's restore."""
    import sqlite3
    from pathlib import Path

    source = Path(path)
    if not source.is_file():
        return None
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Local role progress integrity check failed.")
        return progress_image(db)
