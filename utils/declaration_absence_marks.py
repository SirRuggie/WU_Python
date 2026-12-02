"""Per-season staff Declaration marks. Caller transactions own commit and rollback."""

import asyncio
import hashlib
import json

SCHEMA = """
CREATE TABLE IF NOT EXISTS declaration_absence_marks (
 season_id INTEGER NOT NULL REFERENCES seasons(id), tag TEXT NOT NULL,
 didnt_join INTEGER NOT NULL DEFAULT 0 CHECK(didnt_join IN (0,1)),
 revision INTEGER NOT NULL DEFAULT 0, updated_by TEXT, updated_at TEXT,
 PRIMARY KEY(season_id, tag)
);
CREATE TABLE IF NOT EXISTS declaration_absence_mark_audit (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 tag TEXT NOT NULL, actor_id TEXT NOT NULL, before_value INTEGER NOT NULL,
 after_value INTEGER NOT NULL, revision INTEGER NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class Coordinator:
    """Serialize a season's explicit mark commit with each delivery decision."""

    def __init__(self):
        self._locks = {}

    def season(self, season_id):
        return self._locks.setdefault(season_id, asyncio.Lock())


class MarkConflict(ValueError):
    pass


def marks(db, season_id):
    return {
        row["tag"]: dict(row)
        for row in db.execute(
            "SELECT * FROM declaration_absence_marks WHERE season_id=?", (season_id,)
        )
    }


def mark(db, season_id, player_tag):
    row = db.execute(
        "SELECT * FROM declaration_absence_marks WHERE season_id=? AND tag=?",
        (season_id, player_tag),
    ).fetchone()
    return dict(row) if row else dict(
        season_id=season_id, tag=player_tag, didnt_join=False, revision=0
    )


def save(db, season_id, player_tag, value, revision, actor):
    if type(value) is not bool or type(revision) is not int or not 0 <= revision < 2**63:
        raise ValueError("Expected Didn't join boolean and mark revision")
    before = mark(db, season_id, player_tag)
    if before["revision"] != revision:
        raise MarkConflict("Changed by someone else. Refresh.")
    if bool(before["didnt_join"]) == value:
        return before, before
    db.execute(
        "INSERT INTO declaration_absence_marks"
        "(season_id,tag,didnt_join,revision,updated_by,updated_at) "
        "VALUES (?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(season_id,tag) DO UPDATE SET "
        "didnt_join=excluded.didnt_join,revision=excluded.revision,"
        "updated_by=excluded.updated_by,updated_at=excluded.updated_at",
        (season_id, player_tag, int(value), revision + 1, str(actor)),
    )
    db.execute(
        "INSERT INTO declaration_absence_mark_audit"
        "(season_id,tag,actor_id,before_value,after_value,revision) VALUES (?,?,?,?,?,?)",
        (season_id, player_tag, str(actor), int(before["didnt_join"]), int(value), revision + 1),
    )
    return before, mark(db, season_id, player_tag)


def overlay(db, season_id, accounts):
    saved = marks(db, season_id)
    for account in accounts:
        value = saved.get(account["tag"], {})
        account["didnt_join"] = bool(value.get("didnt_join"))
        account["didnt_join_revision"] = value.get("revision", 0)
    return accounts


def review_signature(accounts, pool):
    """Bind every pool account's mark revision, including a mark cleared again."""
    rows = sorted(
        (row["tag"], bool(row.get("didnt_join")), row.get("didnt_join_revision", 0))
        for row in accounts
        if (row.get("hosting_pool") or row.get("pool")) == pool
    )
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
