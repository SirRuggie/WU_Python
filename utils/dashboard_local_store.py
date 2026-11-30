"""Local session and notification-claim owner for migration-aware dashboards."""

from contextlib import contextmanager
import os
import json
import logging
import tempfile
from pathlib import Path
import re
import sqlite3


SCHEMA = """
CREATE TABLE sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, username TEXT NOT NULL,
 guild_owner INTEGER NOT NULL, csrf TEXT NOT NULL, expires_at INTEGER NOT NULL,
 display_name TEXT, avatar_url TEXT, is_bot INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX sessions_owner_expiry ON sessions(user_id,expires_at DESC);
CREATE TABLE push_deliveries (
 subscription_id TEXT NOT NULL, event TEXT NOT NULL, offset INTEGER NOT NULL,
 expires_at INTEGER NOT NULL, PRIMARY KEY(subscription_id,event,offset)
);
CREATE INDEX push_delivery_expiry ON push_deliveries(expires_at);
CREATE TABLE migration_complete (
 id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL,
 source_digest TEXT NOT NULL
);
"""
LOG = logging.getLogger(__name__)

SESSION_FIELDS = (
    "token_hash", "user_id", "username", "guild_owner", "csrf", "expires_at",
    "display_name", "avatar_url", "is_bot",
)


class LocalStoreUnavailable(RuntimeError):
    """Local auth or send receipts cannot safely be used."""


def local_path(main_path):
    path = Path(main_path).expanduser()
    return path.with_name(path.name + ".local.sqlite3")


def completion_path(main_path):
    path = local_path(main_path)
    return path.with_name(path.name + ".complete")


def _schema_description(db):
    tables = {}
    for name in ("sessions", "push_deliveries", "migration_complete"):
        tables[name] = [tuple(row) for row in db.execute(f"PRAGMA table_info({name})")]
    indexes = {
        row[0]: row[1] for row in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
    }
    return tables, indexes


with sqlite3.connect(":memory:") as _reference:
    _reference.executescript(SCHEMA)
    EXPECTED_SCHEMA = _schema_description(_reference)
_reference.close()


class DashboardLocalStore:
    """Open an already completed local store without creating or importing data.

    Compatibility release startup uses ``open_completed``. A later separately
    authorized migration creates this schema and its completion marker together.
    All operations use existing files and validate the permanent marker, including
    after a file has been replaced while the process is running.
    """

    def __init__(self, path, *, readonly=False):
        self.readonly = readonly
        self.path = str(Path(path).expanduser())
        self.source_digest = None
        with self._connection() as db:
            self.source_digest = self._validate(db)
            if not readonly:
                db.execute("PRAGMA journal_mode=WAL")
        if not readonly:
            os.chmod(self.path, 0o600)

    @classmethod
    def open_completed(cls, main_path, *, required=False, readonly=False):
        path = local_path(main_path)
        receipt = completion_path(main_path)
        expected = required or receipt.exists()
        if not path.exists():
            if expected:
                raise cls._unavailable(path)
            return None
        try:
            with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
                marker = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='migration_complete'"
                ).fetchone()
                if not marker or not db.execute("SELECT 1 FROM migration_complete").fetchone():
                    if expected:
                        raise cls._unavailable(path)
                    return None
            store = cls(path, readonly=readonly)
            payload = {"version": 1, "source_digest": store.source_digest}
            if receipt.exists():
                if json.loads(receipt.read_text()) != payload:
                    raise cls._unavailable(path)
                if not readonly:
                    os.chmod(receipt, 0o600)
            elif not readonly:
                store.write_completion_receipt(main_path)
                LOG.warning("Recovered dashboard local completion receipt from verified marker: %s", receipt)
            return store
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise cls._unavailable(path) from exc

    def write_completion_receipt(self, main_path):
        """Persist completion expectation after a separately verified local commit."""
        receipt = completion_path(main_path)
        if local_path(main_path) != Path(self.path):
            raise ValueError("Completion receipt must belong to this local store")
        with self._connection() as db:
            digest = self._validate(db)
        payload = json.dumps({"version": 1, "source_digest": digest}, sort_keys=True) + "\n"
        descriptor, name = tempfile.mkstemp(prefix=receipt.name + ".", dir=receipt.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, receipt)
            directory = os.open(receipt.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _unavailable(path):
        return LocalStoreUnavailable(
            f"Dashboard local storage unavailable: {path}. Restore the verified "
            "SQLite backup of this local file with its completed migration marker before restarting."
        )

    def _validate(self, db):
        try:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise self._unavailable(self.path)
            if _schema_description(db) != EXPECTED_SCHEMA:
                raise self._unavailable(self.path)
            markers = db.execute("SELECT id,version,source_digest FROM migration_complete").fetchall()
            if len(markers) != 1:
                raise self._unavailable(self.path)
            marker = markers[0]
            if (marker[0] != 1 or marker[1] != 1 or not isinstance(marker[2], str)
                    or not re.fullmatch("[0-9a-f]{64}", marker[2])):
                raise self._unavailable(self.path)
            if self.source_digest is not None and self.source_digest != marker[2]:
                raise self._unavailable(self.path)
            return marker[2]
        except sqlite3.Error as exc:
            raise self._unavailable(self.path) from exc

    @contextmanager
    def _connection(self):
        db = None
        try:
            path = Path(self.path).resolve(strict=True)
            mode = "ro" if self.readonly else "rw"
            db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=15, isolation_level=None)
            if not self.readonly:
                db.execute("PRAGMA synchronous=FULL")
            yield db
        except (OSError, sqlite3.Error) as exc:
            raise self._unavailable(self.path) from exc
        finally:
            if db is not None:
                db.close()

    @contextmanager
    def tx(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._validate(db)
                db.row_factory = sqlite3.Row
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @contextmanager
    def read(self):
        """Read committed local state without waiting for the writer lock."""
        with self._connection() as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            self._validate(db)
            db.row_factory = sqlite3.Row
            yield db

    def session(self, token_hash, now):
        with self.read() as db:
            row = db.execute(
                "SELECT * FROM sessions WHERE token_hash=? AND expires_at>?",
                (token_hash, now),
            ).fetchone()
            return dict(row) if row else None

    def create_session(self, session, *, now, prune=True):
        values = tuple(session[name] for name in SESSION_FIELDS)
        with self.tx() as db:
            if prune:
                db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            db.execute(
                "INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at,"
                "display_name,avatar_url,is_bot) VALUES (?,?,?,?,?,?,?,?,?)", values,
            )

    def revoke_session(self, token_hash):
        with self.tx() as db:
            return db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,)).rowcount

    def latest_session_name(self, user_id):
        with self.read() as db:
            row = db.execute(
                "SELECT COALESCE(NULLIF(display_name,''),username) AS name FROM sessions "
                "WHERE user_id=? ORDER BY expires_at DESC LIMIT 1", (user_id,),
            ).fetchone()
            return row["name"] if row else None

    def claim_delivery(self, subscription_id, event, offset, expires_at):
        with self.tx() as db:
            return bool(db.execute(
                "INSERT OR IGNORE INTO push_deliveries(subscription_id,event,offset,expires_at) "
                "VALUES (?,?,?,?)", (subscription_id, event, offset, expires_at),
            ).rowcount)

    def delete_subscription_claims(self, subscription_id):
        with self.tx() as db:
            return db.execute(
                "DELETE FROM push_deliveries WHERE subscription_id=?", (subscription_id,),
            ).rowcount

    def prune_claims(self, before):
        with self.tx() as db:
            return db.execute("DELETE FROM push_deliveries WHERE expires_at<?", (before,)).rowcount

    def remove_orphan_claims(self, subscription_ids):
        """The caller supplies authoritative parent IDs inside its writer callback."""
        parents = set(subscription_ids)
        with self.tx() as db:
            orphans = [row[0] for row in db.execute("SELECT DISTINCT subscription_id FROM push_deliveries")
                       if row[0] not in parents]
            for subscription_id in orphans:
                db.execute("DELETE FROM push_deliveries WHERE subscription_id=?", (subscription_id,))
