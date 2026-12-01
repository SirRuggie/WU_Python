"""Local session and notification-claim owner for migration-aware dashboards."""

from contextlib import closing, contextmanager
import os
import hashlib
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


CLAIM_FIELDS = ("subscription_id", "event", "offset", "expires_at")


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
    definitions = [tuple(row) for row in db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name"
    )]
    return tables, indexes, definitions


with sqlite3.connect(":memory:") as _reference:
    _reference.executescript(SCHEMA)
    EXPECTED_SCHEMA = _schema_description(_reference)
_reference.close()


class DashboardLocalStore:
    """Open an already completed local store without creating or importing data.

    Startup uses ``migrate_legacy`` under the dashboard database lock, before
    requests/workers. The verified Part 1 rollback uses ``open_completed``.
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
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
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
            return self._validate_marker(db)
        except sqlite3.Error as exc:
            raise self._unavailable(self.path) from exc

    def _validate_marker(self, db):
        """Constant-size runtime fence; full integrity/schema checks run at open."""
        try:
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

    @classmethod
    def migrate_legacy(cls, main_path):
        """Move once, before HTTP/workers, under the caller's database_lock.

        The main transaction pins the source until rows+marker and the fsynced
        receipt are verified. A completed marker always wins over restored Mongo
        tables, even if those source rows have since changed or been deleted.
        """
        path = local_path(main_path)
        try:
            with closing(sqlite3.connect(main_path, isolation_level=None, timeout=15)) as main:
                main.execute("PRAGMA synchronous=FULL")
                main.execute("PRAGMA foreign_keys=ON")
                main.execute("BEGIN IMMEDIATE")
                try:
                    store = cls.open_completed(main_path)
                    if store is None:
                        tables = {row[0] for row in main.execute(
                            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                        )}
                        legacy = tables & {"sessions", "push_deliveries"}
                        if tables and "sessions" not in legacy:
                            # An existing migrated main file cannot be treated as
                            # a fresh install if its local file/receipt is lost.
                            raise cls._unavailable(path)
                        rows = cls._legacy_rows(main) if legacy else {
                            "sessions": [], "push_deliveries": [],
                        }
                        digest = hashlib.sha256(json.dumps(
                            rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                        ).encode()).hexdigest()
                        if not path.exists():
                            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                            os.close(descriptor)
                        with closing(sqlite3.connect(path, isolation_level=None, timeout=15)) as local:
                            local.execute("PRAGMA journal_mode=WAL")
                            local.execute("PRAGMA synchronous=FULL")
                            local.execute("BEGIN IMMEDIATE")
                            try:
                                existing = local.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                                if not existing:
                                    # executescript commits implicitly: execute each
                                    # schema statement inside this explicit transaction.
                                    for statement in SCHEMA.split(";"):
                                        if statement.strip():
                                            local.execute(statement)
                                if _schema_description(local) != EXPECTED_SCHEMA:
                                    raise cls._unavailable(path)
                                if local.execute("SELECT 1 FROM migration_complete").fetchone():
                                    raise cls._unavailable(path)
                                for table, values in rows.items():
                                    key_size = 1 if table == "sessions" else 3
                                    fields = SESSION_FIELDS if table == "sessions" else CLAIM_FIELDS
                                    columns = ",".join(fields)
                                    where = " AND ".join(f"{field}=?" for field in fields[:key_size])
                                    for value in values:
                                        incumbent = local.execute(
                                            f"SELECT {columns} FROM {table} WHERE {where}", value[:key_size],
                                        ).fetchone()
                                        if incumbent is None:
                                            local.execute(
                                                f"INSERT INTO {table}({columns}) VALUES ({','.join('?' for _ in fields)})", value,
                                            )
                                        elif tuple(incumbent) != tuple(value):
                                            raise LocalStoreUnavailable(
                                                f"Dashboard local migration conflict: {path}; divergent {table} key. "
                                                "Preserve both files and reconcile the conflicting rows before restarting."
                                            )
                                    # Verify every source key and field, including SQLite
                                    # affinity conversions, before the marker can commit.
                                    for value in values:
                                        copied = local.execute(
                                            f"SELECT {columns} FROM {table} WHERE {where}", value[:key_size],
                                        ).fetchone()
                                        if copied is None or tuple(copied) != tuple(value):
                                            raise cls._unavailable(path)
                                local.execute("INSERT INTO migration_complete VALUES(1,1,?)", (digest,))
                                local.commit()
                            except BaseException:
                                local.rollback()
                                raise
                        store = cls.open_completed(main_path, required=True)
                    store.discard_legacy(main)
                    main.commit()
                    return store
                except BaseException:
                    main.rollback()
                    raise
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            raise cls._unavailable(path) from exc

    @staticmethod
    def _legacy_rows(main):
        result = {}
        for table, fields in (("sessions", SESSION_FIELDS), ("push_deliveries", CLAIM_FIELDS)):
            info = [tuple(row) for row in main.execute(f"PRAGMA table_info({table})")]
            if table == "push_deliveries" and not info:
                result[table] = []
                continue
            names = tuple(row[1] for row in info)
            allowed = (SESSION_FIELDS[:6], SESSION_FIELDS[:7], SESSION_FIELDS[:8], SESSION_FIELDS) if table == "sessions" else (CLAIM_FIELDS,)
            expected = EXPECTED_SCHEMA[0][table][:len(info)]
            # Source sessions may predate the optional fields. The old claim FK
            # is intentionally not copied across files; all column contracts stay.
            if names not in allowed or info != expected:
                raise LocalStoreUnavailable(f"Unsupported legacy {table} schema; preserve the source before recovery.")
            expressions = [field if field in names else ("0" if field == "is_bot" else "NULL") for field in fields]
            result[table] = [tuple(row) for row in main.execute(
                f"SELECT {','.join(expressions)} FROM {table} ORDER BY {','.join(fields[:1 if table == 'sessions' else 3])}"
            )]
        return result

    def discard_legacy(self, main):
        """Drop only obsolete tables after checking the authoritative local marker."""
        with self.read():
            pass
        main.execute("DROP TABLE IF EXISTS push_deliveries")
        main.execute("DROP TABLE IF EXISTS sessions")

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
                self._validate_marker(db)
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
            self._validate_marker(db)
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
