"""Majority-acknowledged Mongo recovery checkpoints for the dashboard database.

SQLite remains the relational working copy. A changed transaction is published
in Mongo *before* its local commit/success response. Only one leased writer may
publish. Ambiguous writes fence this process until authoritative recovery from Mongo.
"""

import asyncio
from contextlib import contextmanager
from collections import OrderedDict
from copy import deepcopy
import threading
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import logging
import os
from pathlib import Path
import sqlite3
import shutil
import tempfile
import time
import uuid
import zlib
from utils.ints import strict_int

from bson import BSON

from pymongo import MongoClient, ReturnDocument, ReadPreference, UpdateOne, timeout
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from utils.mongo_routes import collection_for

MAX_RAW = 64 * 1024 * 1024
MAX_COMPRESSED = 12 * 1024 * 1024
MAX_PART_RAW = 256 * 1024
LEASE_SECONDS = 90
UPLOAD_BATCH_BYTES = 64 * 1024
UPLOAD_BATCH_COUNT = 100


class DashboardDurabilityError(RuntimeError):
    """Do not report success or retry external delivery after this error."""


class DashboardDurabilityAttention(DashboardDurabilityError):
    """A permanent fence requires operator attention, not a transient retry."""


def utcnow():
    return datetime.now(timezone.utc)


def encode(db):
    raw = "\n".join(db.iterdump()).encode("utf-8")
    if len(raw) > MAX_RAW:
        raise DashboardDurabilityError(
            "Dashboard recovery image exceeds its safe size limit."
        )
    payload = zlib.compress(raw)
    if len(payload) > MAX_COMPRESSED:
        raise DashboardDurabilityError(
            "Dashboard recovery image exceeds its Mongo document limit."
        )
    return {
        "format": 1,
        "payload": payload,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "raw_bytes": len(raw),
        "tables": table_counts(db),
    }


def table_counts(db):
    names = [
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {
        name: db.execute(
            'SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"'
        ).fetchone()[0]
        for name in names
    }


class DashboardPartMissing(DashboardDurabilityError):
    """A snapshot raced collection export or removal of an obsolete part."""


def _unpack_image(payload, raw_bytes, checksum, *, limit=MAX_RAW):
    if (not isinstance(payload, bytes) or len(payload) > MAX_COMPRESSED
            or not strict_int(raw_bytes) or not 0 <= raw_bytes <= limit
            or not isinstance(checksum, str) or len(checksum) != 64):
        raise DashboardDurabilityError("Dashboard recovery checksum or size check failed.")
    unpacker = zlib.decompressobj()
    raw = unpacker.decompress(payload, limit + 1)
    if (len(raw) > limit or not unpacker.eof or unpacker.unused_data
            or len(raw) != raw_bytes or hashlib.sha256(raw).hexdigest() != checksum):
        raise DashboardDurabilityError("Dashboard recovery checksum or size check failed.")
    return raw


def image_part_hashes(document):
    """Validate the ordered manifest before loading any part documents."""
    parts = document.get("parts")
    if (not isinstance(parts, list) or not parts or len(parts) > MAX_RAW
            or any(not isinstance(value, str) or len(value) != 64
                   or any(char not in "0123456789abcdef" for char in value)
                   for value in parts)
            or len(set(parts)) != len(parts)):
        raise DashboardDurabilityError("Invalid dashboard recovery part manifest.")
    return parts


def decode(document, parts=None):
    """Decode either recovery format using already fetched immutable parts.

    Format 2 stores SQL fragments in manifest order. Their raw hashes and the
    complete ordered image hash are verified before SQLite executes any SQL.
    """
    if not strict_int(document.get("format")):
        raise DashboardDurabilityError("Unsupported dashboard recovery format.")
    if document.get("format") == 1:
        raw = _unpack_image(document.get("payload"), document.get("raw_bytes"), document.get("sha256"))
    elif document.get("format") == 2:
        hashes = image_part_hashes(document)
        if not isinstance(parts, dict):
            raise DashboardPartMissing("Dashboard recovery parts are unavailable.")
        if set(parts) - set(hashes):
            raise DashboardDurabilityError("Unexpected dashboard recovery part.")
        chunks = []
        raw_size = compressed_size = 0
        for digest in hashes:
            part = parts.get(digest)
            if part is None:
                raise DashboardPartMissing("Dashboard recovery part is missing.")
            if not isinstance(part, dict) or part.get("_id") != digest:
                raise DashboardDurabilityError("Dashboard recovery part identity check failed.")
            if not strict_int(part.get("raw_bytes")) or part["raw_bytes"] <= 0:
                raise DashboardDurabilityError("Dashboard recovery part must contain data.")
            payload = part.get("payload")
            chunk = _unpack_image(payload, part["raw_bytes"], digest,
                                  limit=min(MAX_PART_RAW, MAX_RAW - raw_size))
            raw_size += len(chunk)
            compressed_size += len(payload)
            if compressed_size > MAX_COMPRESSED:
                raise DashboardDurabilityError("Dashboard recovery image exceeds its Mongo document limit.")
            chunks.append(chunk)
        raw = b"".join(chunks)
        if (not strict_int(document.get("raw_bytes")) or len(raw) != document["raw_bytes"]
                or hashlib.sha256(raw).hexdigest() != document.get("sha256")):
            raise DashboardDurabilityError("Dashboard recovery checksum or size check failed.")
    else:
        raise DashboardDurabilityError("Unsupported dashboard recovery format.")
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(raw.decode("utf-8"))
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchall()
            or table_counts(db) != document["tables"]
            or not {"seasons", "signups", "roster_entries"}.issubset(document["tables"])
        ):
            raise DashboardDurabilityError("Dashboard recovery integrity check failed.")
        return db
    except Exception:
        db.close()
        raise


def _read_part_documents(collection, hashes):
    """Fetch one bounded manifest batch and always close its cursor."""
    if not hashes:
        return {}
    expected = set(hashes)
    cursor = collection.find({"_id": {"$in": hashes}})
    try:
        parts = {}
        for part in cursor:
            if (not isinstance(part, dict) or not isinstance(part.get("_id"), str)
                    or part["_id"] not in expected or part["_id"] in parts):
                raise DashboardDurabilityError("Unexpected or duplicate dashboard recovery part.")
            parts[part["_id"]] = part
        return parts
    finally:
        cursor.close()


def read_image(collection, key="warriors-united-dashboard", *, document=None):
    """Read a complete image, rereading the head once if a part is missing."""
    for attempt in range(2):
        head = document if attempt == 0 and document is not None else collection.find_one({"_id": key})
        if not head:
            raise DashboardDurabilityError("Dashboard recovery state is missing.")
        if head.get("format") != 2:
            return head, decode(head)
        parts = _read_part_documents(collection, image_part_hashes(head))
        try:
            return head, decode(head, parts)
        except DashboardPartMissing:
            if attempt:
                raise
    raise DashboardPartMissing("Dashboard recovery parts are unavailable.")


def canonical_image_sha256(document, collection=None):
    """Compare local SQL with either format without depending on fragment order."""
    if document.get("format", 1) == 1:
        return document["sha256"]
    _, db = read_image(collection, document=document)
    try:
        return encode(db)["sha256"]
    finally:
        db.close()


def _current_snapshot(document):
    lease = document.get("lease_until") if document else None
    return bool(document and strict_int(document.get("revision"))
                and document["revision"] >= 0 and document.get("owner")
                and isinstance(lease, datetime)
                and (lease.replace(tzinfo=timezone.utc) if lease.tzinfo is None
                     else lease.astimezone(timezone.utc)) > utcnow())


async def _snapshot_documents(collection, document, *, cached_parts=None):
    """Fetch complete immutable parts, rereading a missing manifest once."""
    available = dict(cached_parts or {})
    for attempt in range(2):
        if not _current_snapshot(document):
            raise DashboardDurabilityError("CWL season hosting state unavailable.")
        if document.get("format") != 2:
            return document, None
        hashes = image_part_hashes(document)
        parts = {digest: available[digest] for digest in hashes if digest in available}
        missing = set(hashes) - set(parts)
        rows = []
        if missing:
            cursor = collection.find({"_id": {"$in": [digest for digest in hashes if digest in missing]}})
            try:
                rows = await cursor.to_list(length=len(missing) + 1)
            finally:
                await cursor.close()
        expected = missing
        for part in rows:
            if (not isinstance(part, dict) or not isinstance(part.get("_id"), str)
                    or part["_id"] not in expected or part["_id"] in parts):
                raise DashboardDurabilityError("Unexpected or duplicate dashboard recovery part.")
            parts[part["_id"]] = part
        available.update(parts)
        if len(parts) == len(hashes):
            return document, parts
        if attempt:
            raise DashboardPartMissing("Dashboard recovery part is missing.")
        document = await collection.find_one({"_id": "warriors-united-dashboard"})
        if not document:
            raise DashboardDurabilityError("Dashboard recovery state is missing.")
    raise DashboardPartMissing("Dashboard recovery parts are unavailable.")


def reconcile_sqlite(target, recovered):
    """Replace rows inside the caller's transaction, preserving current schema.

    Never replace the working file underneath open connections. Reject schema
    changes rather than guessing how to migrate a recovery image.
    SQLite sequences remain monotonic even when an uncertain insert rolled back.
    """

    def tables(db):
        return {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }

    names = tables(target)
    if names != tables(recovered):
        raise DashboardDurabilityAttention(
            "Recovery schema differs from the running dashboard."
        )

    def triggers(db):
        return dict(
            db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")
        )

    owned_triggers = triggers(target)
    if owned_triggers != triggers(recovered):
        raise DashboardDurabilityAttention(
            "Recovery trigger schema differs from the running dashboard."
        )

    def quoted(name):
        return '"' + name.replace('"', '""') + '"'

    from utils.cwl_dashboard_parts import rowid_column

    columns = {}
    for name in names:
        current = [
            tuple(row)
            for row in target.execute("PRAGMA table_info(" + quoted(name) + ")")
        ]
        prior = [
            tuple(row)
            for row in recovered.execute("PRAGMA table_info(" + quoted(name) + ")")
        ]
        if current != prior:
            raise DashboardDurabilityAttention(
                "Recovery columns differ from the running dashboard."
            )
        columns[name] = [row[1] for row in current]
        identity = rowid_column(recovered, name)
        if identity is not None and identity not in columns[name]:
            columns[name].insert(0, identity)

    def sequences(db):
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'"
        ).fetchone()
        return (
            dict(db.execute("SELECT name,seq FROM sqlite_sequence")) if exists else {}
        )

    sequence = sequences(target)
    for name, number in sequences(recovered).items():
        sequence[name] = max(sequence.get(name, 0), number)
    target.execute("PRAGMA defer_foreign_keys=ON")
    # Transactional DDL prevents revision/audit triggers replaying restored rows.
    # The exact current definitions are recreated before commit (rollback restores
    # them too); no application write can interleave with BEGIN IMMEDIATE.
    for name in owned_triggers:
        target.execute("DROP TRIGGER " + quoted(name))
    for name in names:
        target.execute("DELETE FROM " + quoted(name))
    for name in names:
        fields = ",".join(map(quoted, columns[name]))
        marks = ",".join("?" for _ in columns[name])
        target.executemany(
            "INSERT INTO " + quoted(name) + "(" + fields + ") VALUES(" + marks + ")",
            recovered.execute("SELECT " + fields + " FROM " + quoted(name)),
        )
    for name, number in sequence.items():
        row = target.execute(
            "SELECT seq FROM sqlite_sequence WHERE name=?", (name,)
        ).fetchone()
        if row:
            target.execute(
                "UPDATE sqlite_sequence SET seq=MAX(seq,?) WHERE name=?", (number, name)
            )
        else:
            target.execute(
                "INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)", (name, number)
            )
    for definition in owned_triggers.values():
        target.execute(definition)
    if target.execute("PRAGMA foreign_key_check").fetchone():
        raise DashboardDurabilityAttention("Recovery rows violate current relationships.")


@contextmanager
def database_lock(path):
    """Prevent a recovery/seed operation racing the local web process."""
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(str(target) + ".recovery.lock", "a") as lock:
        os.chmod(lock.name, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DashboardDurabilityAttention(
                "The dashboard database is already in use."
            ) from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class MongoDashboardState:
    def __init__(self, collection, key="warriors-united-dashboard"):
        self.collection = collection
        self.key = key
        self.owner = uuid.uuid4().hex
        self.revision = None
        self.poisoned = False
        self.acquired = False
        self.previous_local_path = None
        self.previous_local_paths = []
        self.local_recovery_interrupted = False
        self._known_head = None
        self._receipts = {}
        self.operation_lock = threading.RLock()
        self._part_cache = OrderedDict()
        self._part_cache_bytes = 0
        self._confirmed_parts = frozenset()
        self._maintenance_refreshed = None
        self.last_part_read = {}
        self._publishing = False

    @classmethod
    def open(cls, uri, *, routes=None):
        if not uri:
            raise DashboardDurabilityError(
                "MONGODB_URI is required for dashboard recovery."
            )
        client = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            timeoutMS=10000,
            tz_aware=True,
            appName="wu-dashboard-durability",
            maxPoolSize=10,
        )
        collection = collection_for(
            client, "cwl_dashboard_state", routes=routes
        ).with_options(
            write_concern=WriteConcern(w="majority", j=True),
            read_concern=ReadConcern("majority"),
            read_preference=ReadPreference.PRIMARY,
        )
        result = cls(collection)
        result.client = client
        return result

    def seed(self, path):
        """Explicit one-time migration. Never upsert/overwrite an existing head."""
        source = Path(path).resolve()
        if not source.is_file() or not source.stat().st_size:
            raise DashboardDurabilityError(
                "Cannot initialize Mongo from a missing/empty database."
            )
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as db:
            db.execute("BEGIN")
            document = encode(db)
        check = decode(document)
        check.close()
        self.collection.insert_one(
            {
                "_id": self.key,
                **document,
                "revision": 1,
                "owner": None,
                "lease_until": utcnow(),
                "saved_at": utcnow(),
            }
        )
        return document["tables"]

    def acquire(self):
        with self.operation_lock:
            return self._acquire()

    def _acquire(self):
        now = utcnow()
        document = self.collection.find_one_and_update(
            {"_id": self.key, "$or": [{"owner": None}, {"lease_until": {"$lte": now}}]},
            {
                "$set": {
                    "owner": self.owner,
                    "lease_until": now + timedelta(seconds=LEASE_SECONDS),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if document is None:
            raise DashboardDurabilityError(
                "Mongo recovery state is missing or another dashboard owns the writer lease. Never start an empty replacement; initialize once or wait for the previous lease to expire."
            )
        self.revision = document["revision"]
        self.acquired = True
        self._confirmed_parts = frozenset()
        self._known_head = self._fingerprint(document)
        return document

    def _remember_part(self, part):
        digest = part.get("_id")
        if not strict_int(part.get("raw_bytes")) or part["raw_bytes"] <= 0:
            raise DashboardDurabilityError("Dashboard recovery part must contain data.")
        _unpack_image(part.get("payload"), part["raw_bytes"], digest, limit=MAX_PART_RAW)
        saved = {"_id": digest, "payload": bytes(part["payload"]), "raw_bytes": part["raw_bytes"]}
        prior = self._part_cache.pop(digest, None)
        if prior:
            self._part_cache_bytes -= len(prior["payload"])
        self._part_cache[digest] = saved
        self._part_cache_bytes += len(saved["payload"])
        while self._part_cache_bytes > MAX_COMPRESSED or len(self._part_cache) > 4096:
            _, removed = self._part_cache.popitem(last=False)
            self._part_cache_bytes -= len(removed["payload"])

    def _fetch_parts(self, hashes):
        parts = _read_part_documents(self.collection, hashes)
        for part in parts.values():
            self._remember_part(part)
        return parts

    def decode_image(self, document):
        """Decode an exact receipt, using only this process's verified parts."""
        with self.operation_lock:
            if document.get("format") != 2:
                head, recovered = read_image(self.collection, self.key, document=document)
                if self._fingerprint(head) != self._fingerprint(document):
                    recovered.close()
                    raise DashboardDurabilityError("Dashboard recovery head changed while reading its parts.")
                return recovered
            hashes = image_part_hashes(document)
            held = {digest: self._part_cache[digest] for digest in hashes if digest in self._part_cache}
            missing = [digest for digest in hashes if digest not in held]
            fetched = self._fetch_parts(missing)
            if len(fetched) != len(missing):
                head = self.collection.find_one({"_id": self.key})
                if self._fingerprint(head or {}) != self._fingerprint(document):
                    raise DashboardDurabilityError("Dashboard recovery head changed while reading its parts.")
                absent = [digest for digest in missing if digest not in fetched]
                fetched.update(self._fetch_parts(absent))
            self.last_part_read = {"cache_hits": len(held), "downloaded_parts": len(fetched),
                                   "part_payload_bytes": sum(len(part["payload"]) for part in fetched.values())}
            return decode(document, {**held, **fetched})

    def read_image(self):
        """Read and verify the latest image without acquiring the writer lease."""
        return read_image(self.collection, self.key)

    def restore(self, path):
        document = self.acquire()
        recovered = self.decode_image(document)
        self._confirmed_parts = frozenset(image_part_hashes(document)) if document.get("format") == 2 else frozenset()
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            # Do not overwrite unconsumed progress if a prior startup crashed
            # between replacing the working database and merging role receipts.
            self.previous_local_path = None
            self.previous_local_paths = []
            backup = target.with_name(target.name + ".before-mongo")
            receipt = backup.with_name(backup.name + ".consumed")
            consumed = (
                backup.exists()
                and receipt.exists()
                and receipt.read_text()
                == hashlib.sha256(backup.read_bytes()).hexdigest()
            )
            self.local_recovery_interrupted = backup.exists() and not consumed
            if backup.exists() and not consumed:
                self.previous_local_paths.append(backup)
                self.previous_local_paths.extend(
                    sorted(backup.parent.glob(backup.name + ".pending-*"))
                )
            if target.exists() and target.stat().st_size:
                destination = (
                    backup.with_name(backup.name + ".pending-" + uuid.uuid4().hex)
                    if self.local_recovery_interrupted
                    else backup
                )
                try:
                    with sqlite3.connect(target) as old, sqlite3.connect(
                        destination
                    ) as saved:
                        old.backup(saved)
                except sqlite3.DatabaseError:
                    shutil.copy2(target, destination)
                with destination.open("rb") as saved:
                    os.fsync(saved.fileno())
                os.chmod(destination, 0o600)
                self.previous_local_paths.append(destination)
                if destination == backup:
                    receipt.unlink(missing_ok=True)
            if self.previous_local_paths:
                self.previous_local_path = self.previous_local_paths[0]
            fd, name = tempfile.mkstemp(prefix=target.name + ".", dir=target.parent)
            os.close(fd)
            temporary = Path(name)
            with sqlite3.connect(temporary) as db:
                recovered.backup(db)
            with temporary.open("rb") as saved:
                os.fsync(saved.fileno())
            # No local process may be running during restore (database_lock).
            # Old journals must never replay into the recovered database.
            for suffix in ("-wal", "-shm", "-journal"):
                Path(str(target) + suffix).unlink(missing_ok=True)
            os.replace(temporary, target)
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            recovered.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return document["tables"]

    def mark_local_recovery_complete(self):
        """Called only after SQLite FULL-commit of recovered role progress."""
        if self.previous_local_path is None:
            return
        backup = self.previous_local_path
        receipt = backup.with_name(backup.name + ".consumed")
        fd, name = tempfile.mkstemp(prefix=receipt.name + ".", dir=receipt.parent)
        try:
            with os.fdopen(fd, "w") as saved:
                saved.write(hashlib.sha256(backup.read_bytes()).hexdigest())
                saved.flush()
                os.fsync(saved.fileno())
            os.chmod(name, 0o600)
            os.replace(name, receipt)
            # Include consumed copies left if a prior boot died after receipt
            # rename but before cleanup; retain the base investigation proof.
            for pending in backup.parent.glob(backup.name + ".pending-*"):
                suffix = pending.name.removeprefix(backup.name + ".pending-")
                if len(suffix) == 32 and all(
                    char in "0123456789abcdef" for char in suffix
                ):
                    pending.unlink(missing_ok=True)
            directory = os.open(receipt.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(name).unlink(missing_ok=True)

    def save_role_progress(self, image):
        """Independent coalesced role recovery copy; never fences the main head."""
        self.check()
        revision = self.revision
        document = {
            **image,
            "dashboard_revision": revision,
            "saved_at": utcnow(),
            "writer": self.owner,
        }
        key = self.key + ":pool-roles-progress"
        # Read the copy before the head: a writer fenced during handover cannot
        # subsequently adopt the new owner's copy as its compare-and-swap basis.
        prior = self.collection.find_one(
            {"_id": key},
            {"dashboard_revision": 1, "version": 1, "writer": 1, "saved_at": 1},
        )
        head = self.collection.find_one(
            {"_id": self.key}, {"owner": 1, "revision": 1, "lease_until": 1}
        )
        if (
            not head
            or head.get("owner") != self.owner
            or head.get("revision") != revision
            or self.revision != revision
            or not isinstance(head.get("lease_until"), datetime)
            or head["lease_until"] <= utcnow()
        ):
            raise DashboardDurabilityError("Role backup writer lease was lost.")
        if (
            prior
            and prior.get("dashboard_revision") == revision
            and prior.get("version", -1) > image["version"]
        ):
            return False
        # A stale, higher copy revision can be replaced only by the actual head
        # owner, and only if its exact metadata still matches what was observed.
        selector = {"_id": key}
        if prior:
            for field in ("dashboard_revision", "version", "writer", "saved_at"):
                selector[field] = prior[field] if field in prior else {"$exists": False}
        else:
            selector["dashboard_revision"] = {"$exists": False}
        result = self.collection.update_one(
            selector, {"$set": document}, upsert=prior is None
        )
        return bool(result.matched_count or result.upserted_id)

    def load_role_progress(self):
        return self.collection.find_one({"_id": self.key + ":pool-roles-progress"})

    def require_attention(self, reason):
        if not getattr(self, "attention_reason", None):
            self.attention_reason = reason
            logging.getLogger(__name__).critical(
                "Dashboard storage needs attention; saves remain fenced: %s", reason
            )
        self.poisoned = True
        return DashboardDurabilityAttention(
            "Dashboard storage needs attention. Saves are unavailable; contact an administrator."
        )

    def check(self):
        if getattr(self, "attention_reason", None):
            raise self.require_attention(self.attention_reason)
        if self.poisoned:
            raise DashboardDurabilityError(
                "Dashboard storage is recovering; saves are temporarily unavailable. Check saved results before retrying."
            )

    def heartbeat(self):
        with self.operation_lock:
            return self._heartbeat()

    def _heartbeat(self):
        self.check()
        try:
            result = self.collection.update_one(
                {"_id": self.key, "owner": self.owner, "revision": self.revision},
                {"$set": {"lease_until": utcnow() + timedelta(seconds=LEASE_SECONDS)}},
            )
            if result.matched_count != 1:
                raise self.require_attention("Dashboard writer lease was lost.")
        except DashboardDurabilityAttention:
            raise
        except Exception:
            self.poisoned = True
            raise DashboardDurabilityError(
                "Mongo storage could not confirm the dashboard writer lease."
            ) from None

    def publish(self, db):
        with self.operation_lock:
            self._publishing = True
            try:
                self._publish_parts(db)
            finally:
                self._publishing = False

    def _publish_parts(self, db):
        from utils.cwl_dashboard_parts import encode_parts

        self.check()
        document, parts = encode_parts(db)
        token = uuid.uuid4().hex
        receipt = (self.revision + 1, document["sha256"], token)
        self._receipts[token] = receipt
        try:
            hashes = document["parts"]
            changed = [digest for digest in hashes if digest not in self._confirmed_parts]
            present = set()
            if changed:
                cursor = self.collection.find({"_id": {"$in": changed}}, {"_id": 1})
                try:
                    present = {part["_id"] for part in cursor}
                finally:
                    cursor.close()
            unknown = [digest for digest in changed if digest in present and digest not in self._part_cache]
            existing = self._fetch_parts(unknown)
            if len(existing) != len(unknown):
                raise DashboardPartMissing("Dashboard recovery part disappeared before reuse.")
            missing = [digest for digest in changed if digest not in present]
            now = utcnow()
            # BSON command budget bounds cold-upload calls. One valid part may
            # exceed this target (up to MAX_PART_RAW); send it alone, never split
            # an immutable compressed payload or silently reject valid images.
            batch, batch_bytes = [], 1024
            for digest in missing:
                inserted = {**parts[digest], "last_used_at": now}
                operation = {"q": {"_id": digest}, "u": {"$setOnInsert": inserted}, "upsert": True}
                size = len(BSON.encode(operation)) + 16
                if batch and (batch_bytes + size > UPLOAD_BATCH_BYTES or len(batch) >= UPLOAD_BATCH_COUNT):
                    self.collection.bulk_write(batch, ordered=True)
                    batch, batch_bytes = [], 1024
                batch.append(UpdateOne(operation["q"], operation["u"], upsert=True))
                batch_bytes += size
            if batch:
                self.collection.bulk_write(batch, ordered=True)
            if changed:
                result = self.collection.update_many(
                    {"_id": {"$in": changed}}, {"$set": {"last_used_at": now}})
                if result.matched_count != len(changed):
                    raise DashboardPartMissing("Dashboard recovery part disappeared before publication.")
            for part in parts.values():
                self._remember_part(part)
            result = self.collection.update_one(
                {"_id": self.key, "owner": self.owner, "revision": self.revision},
                {"$set": {**document, "write_token": token, "saved_at": now,
                          "lease_until": now + timedelta(seconds=LEASE_SECONDS)},
                 "$unset": {"payload": ""}, "$inc": {"revision": 1}},
            )
            if result.matched_count != 1:
                raise self.require_attention("Dashboard writer lease or revision was lost.")
            self.revision += 1
            self._known_head = receipt
            self._confirmed_parts = frozenset(document["parts"])
            self._receipts = {token: receipt}
        except DashboardDurabilityAttention:
            raise
        except Exception:
            self.poisoned = True
            raise DashboardDurabilityError(
                "Mongo could not confirm this save. Changes may have reached recovery storage. Wait for storage recovery, then check the saved result before retrying."
            ) from None

    def cleanup_parts(self, *, limit=20, refresh=True):
        """Delete one guarded old-unused batch between complete writer jobs.

        One Python commit call may be resent internally by PyMongo. There is no
        transaction callback retry and no application-save retry here.
        """
        if not strict_int(limit) or not 1 <= limit <= 20:
            raise ValueError("Cleanup batch must contain 1 to 20 parts.")
        if not self.operation_lock.acquire(blocking=False):
            return {"status": "busy", "deleted": 0}
        try:
            if self.poisoned or not self.acquired or self._publishing:
                return {"status": "inactive", "deleted": 0}
            now = utcnow()
            cutoff = now - timedelta(hours=48)
            client = self.collection.database.client
            with timeout(2):
                with client.start_session() as session:
                    session.start_transaction(
                        read_concern=ReadConcern("snapshot"),
                        write_concern=WriteConcern(w="majority", j=True),
                        read_preference=ReadPreference.PRIMARY,
                        max_commit_time_ms=250,
                    )
                    head = self.collection.find_one({"_id": self.key}, session=session)
                    if (not head or head.get("owner") != self.owner
                            or self._fingerprint(head) != self._known_head):
                        return {"status": "lost_owner", "deleted": 0}
                    revision, digest, token = self._known_head
                    guarded = self.collection.update_one(
                        {"_id": self.key, "owner": self.owner, "revision": revision,
                         "sha256": digest, "write_token": token,
                         "lease_until": {"$gt": now}},
                        {"$set": {"lease_until": now + timedelta(seconds=LEASE_SECONDS)}},
                        session=session,
                    )
                    if guarded.matched_count != 1:
                        return {"status": "lost_owner", "deleted": 0}
                    referenced = image_part_hashes(head) if head.get("format") == 2 else []
                    refresh = refresh or self._maintenance_refreshed != self._known_head
                    if refresh and referenced:
                        refreshed = self.collection.update_many(
                            {"_id": {"$in": referenced}}, {"$set": {"last_used_at": now}}, session=session)
                        if refreshed.matched_count != len(referenced):
                            raise DashboardPartMissing("Referenced maintenance part is missing.")
                    cursor = self.collection.find(
                        {"_id": {"$regex": "^[a-f0-9]{64}$", "$nin": referenced},
                         "last_used_at": {"$lt": cutoff}},
                        {"_id": 1, "last_used_at": 1}, session=session,
                    ).limit(limit).max_time_ms(500)
                    try:
                        candidates = list(cursor)
                    finally:
                        cursor.close()
                    selectors = []
                    for part in candidates:
                        stamp = part.get("last_used_at")
                        if (part.get("_id") in referenced or not isinstance(stamp, datetime)
                                or stamp >= cutoff):
                            raise DashboardDurabilityError("Invalid cleanup candidate.")
                        selectors.append({"_id": part["_id"], "last_used_at": stamp})
                    deleted = 0
                    if selectors:
                        result = self.collection.delete_many({"$or": selectors}, session=session)
                        deleted = result.deleted_count
                    session.commit_transaction()
                    if refresh:
                        self._maintenance_refreshed = self._known_head
                    return {"status": "complete", "deleted": deleted}
        except Exception as error:
            logging.getLogger(__name__).warning(
                "Dashboard part cleanup did not finish (%s); save state retained",
                type(error).__name__,
            )
            return {"status": "failed", "deleted": 0}
        finally:
            self.operation_lock.release()

    @staticmethod
    def _fingerprint(document):
        return (
            document.get("revision"),
            document.get("sha256"),
            document.get("write_token"),
        )

    def recovery_image(self):
        with self.operation_lock:
            return self._recovery_image()

    def _recovery_image(self):
        """Fence every late uncertain CAS before returning authoritative SQLite.

        This does not clear poison or mutate the local working copy. The caller
        must FULL-commit that copy and then call finish_recovery(). A revision
        fence is essential: reading the old image alone cannot rule out a timed
        out write reaching Mongo after the read.
        """
        if getattr(self, "attention_reason", None):
            raise self.require_attention(self.attention_reason)
        if not self.poisoned or not self.acquired:
            raise DashboardDurabilityError("No fenced dashboard recovery is pending.")
        try:
            head = self.collection.find_one({"_id": self.key})
            fingerprint = self._fingerprint(head or {})
            if (
                not head
                or head.get("owner") != self.owner
                or (
                    fingerprint != self._known_head
                    and fingerprint not in self._receipts.values()
                )
            ):
                raise self.require_attention("Recovery head is not a known writer receipt.")
            try:
                checked = self.decode_image(head)
            except (DashboardDurabilityError, sqlite3.DatabaseError, ValueError, KeyError, TypeError, zlib.error):
                raise self.require_attention("Authoritative recovery image is corrupt or unsupported.") from None
            checked.close()
            # Reuse one receipt per base/image across ambiguous recovery retries.
            base, digest, prior_token = fingerprint
            # A majority primary read confirms this revision. Older uncertain
            # CASes can never win again; retain only this/newer race receipts.
            # This stays bounded even if every recovery write loses its reply.
            self.revision = base
            self._known_head = fingerprint
            self._receipts = {
                key: value for key, value in self._receipts.items() if value[0] >= base
            }
            candidate = next(
                (
                    value
                    for value in self._receipts.values()
                    if value[0] == base + 1 and value[1] == digest
                ),
                None,
            )
            token = candidate[2] if candidate else uuid.uuid4().hex
            receipt = (base + 1, digest, token)
            self._receipts[token] = receipt
            result = self.collection.update_one(
                {
                    "_id": self.key,
                    "owner": self.owner,
                    "revision": base,
                    "sha256": digest,
                    "write_token": prior_token,
                },
                {
                    "$set": {
                        "write_token": token,
                        "lease_until": utcnow() + timedelta(seconds=LEASE_SECONDS),
                    },
                    "$inc": {"revision": 1},
                },
            )
            if result.matched_count != 1:
                raise DashboardDurabilityError(
                    "Recovery raced another writer; remain fenced."
                )
            head.update(revision=base + 1, write_token=token)
            self.revision = base + 1
            self._known_head = receipt
            self._confirmed_parts = frozenset(image_part_hashes(head)) if head.get("format") == 2 else frozenset()
            self._receipts = {token: receipt}
            return head
        except Exception as error:
            self.poisoned = True
            if isinstance(error, DashboardDurabilityError):
                raise
            raise DashboardDurabilityError(
                "Dashboard recovery is temporarily unavailable."
            ) from None

    def confirm_recovery(self, document):
        with self.operation_lock:
            return self._confirm_recovery(document)

    def _confirm_recovery(self, document):
        """Renew only the exact fenced receipt before local FULL commit."""
        fingerprint = self._fingerprint(document)
        if fingerprint != self._known_head:
            raise DashboardDurabilityError("Recovery receipt no longer matches.")
        result = self.collection.update_one(
            {
                "_id": self.key,
                "owner": self.owner,
                "revision": fingerprint[0],
                "sha256": fingerprint[1],
                "write_token": fingerprint[2],
            },
            {"$set": {"lease_until": utcnow() + timedelta(seconds=LEASE_SECONDS)}},
        )
        if result.matched_count != 1:
            raise self.require_attention("Recovery writer lease was lost.")

    def finish_recovery(self, document):
        with self.operation_lock:
            return self._finish_recovery(document)

    def _finish_recovery(self, document):
        """Called only after the caller has committed the reconciled local copy."""
        if self._fingerprint(document) != self._known_head:
            raise DashboardDurabilityError("Cannot complete an obsolete recovery.")
        self.poisoned = False

    def close(self):
        try:
            if self.acquired:
                self.collection.update_one(
                    {"_id": self.key, "owner": self.owner},
                    {"$set": {"owner": None, "lease_until": utcnow()}},
                )
        except Exception:
            logging.getLogger(__name__).warning(
                "Could not release dashboard lease; it will expire automatically."
            )
        finally:
            if hasattr(self, "client"):
                self.client.close()


def member_signup_state(db):
    """Read only the authoritative member pointer and signup state from SQL.

    Results settings take precedence over a campaign binding, then the existing
    month label. No configuration, lease or SQL row is changed.
    """
    pointer = db.execute("SELECT season_id,revision FROM member_season WHERE id=1").fetchone()
    if not pointer or type(pointer[1]) is not int or pointer[1] < 0 or type(pointer[0]) is not int:
        raise DashboardDurabilityError("Member season unavailable.")
    row = db.execute("SELECT id,label,signup_open,status,history_only FROM seasons WHERE id=?", (pointer[0],)).fetchone()
    if not row or type(row[2]) is not int or row[2] not in (0, 1) or row[3] not in ("draft", "archived") or row[4] != 0:
        raise DashboardDurabilityError("Member season unavailable.")
    cycle = _season_signup_cycle(db, row)
    # Seasons of the same month: a signup hold bound to one of them must not move to another.
    same_month = []
    for other in db.execute("SELECT id,label FROM seasons WHERE history_only=0 AND id<>?", (row[0],)).fetchall():
        try:
            if _season_signup_cycle(db, other) == cycle:
                same_month.append(other[0])
        except DashboardDurabilityError:
            same_month.append(other[0])  # Unknown month fails closed.
    return {"season_id": row[0], "revision": pointer[1], "cycle": cycle,
            "signup_open": bool(row[2]), "status": row[3], "same_month_season_ids": same_month}


def _season_signup_cycle(db, row):
    """One season's CWL month: Results setting, then campaign binding, then label."""
    import re

    settings = db.execute("SELECT cycle FROM participation_sync_settings WHERE season_id=?", (row[0],)).fetchone()
    binding = db.execute("SELECT cycle FROM manage_campaign_bindings WHERE season_id=?", (row[0],)).fetchone()
    cycle = settings[0] if settings else binding[0] if binding else None
    from_label = cycle is None or cycle == ""
    if from_label:
        cycle = row[1]
    if not isinstance(cycle, str):
        raise DashboardDurabilityError("Member season month unavailable.")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", cycle):
        # Match the existing display-label fallback, preserving an explicit
        # NULL Results setting over a binding. Invalid explicit cycles fail closed.
        if not from_label:
            raise DashboardDurabilityError("Member season month unavailable.")
        try:
            cycle = datetime.strptime(cycle, "%B %Y").strftime("%Y-%m")
        except ValueError:
            raise DashboardDurabilityError("Member season month unavailable.") from None
    return cycle


async def read_member_signup_state(mongo):
    """Majority/primary snapshot read; never acquire a lease or touch a file.

    Decode cost is paid only for signup delivery checks and hold reconciliation.
    This is a fresh committed image, not an atomic SQL/Mongo/Discord transaction.
    """
    import asyncio

    collection = mongo.cwl_dashboard_state.with_options(
        read_concern=ReadConcern("majority"), read_preference=ReadPreference.PRIMARY,
    )
    document = await collection.find_one({"_id": "warriors-united-dashboard"})
    if not _current_snapshot(document):
        raise DashboardDurabilityError("Member season state unavailable.")

    document, parts = await _snapshot_documents(collection, document)
    def read():
        db = decode(document) if parts is None else decode(document, parts)
        try:
            return {**member_signup_state(db), "snapshot_revision": int(document["revision"])}
        finally:
            db.close()
    return await asyncio.to_thread(read)


def lazy_hosting_clans(db):
    """Read the current member season's active Lazy hosts from a decoded image."""
    try:
        season = member_signup_state(db)
        label = db.execute('SELECT label FROM seasons WHERE id=?', (season['season_id'],)).fetchone()[0]
        rows = db.execute(
            "SELECT c.tag,c.name FROM lineup_rules r JOIN clans c ON c.tag=r.tag "
            "WHERE r.season_id=? AND r.pool='lazy' AND c.archived=0 ORDER BY c.name,c.tag",
            (season['season_id'],),
        ).fetchall()
        if not isinstance(label, str) or any(
                not isinstance(tag, str) or not tag.startswith('#') or not isinstance(name, str)
                for tag, name in rows):
            raise DashboardDurabilityError('Lazy CWL season unavailable.')
        return {'season_id': season['season_id'], 'label': label, 'cycle': season['cycle'],
                'clans': [{'tag': tag, 'name': name} for tag, name in rows]}
    except (sqlite3.Error, TypeError, IndexError, ValueError) as exc:
        raise DashboardDurabilityError('Lazy CWL season unavailable.') from exc


async def read_dashboard_snapshot_metadata(mongo):
    """Read revision and lease fields without loading the recovery image."""
    collection = mongo.cwl_dashboard_state.with_options(
        read_concern=ReadConcern('majority'), read_preference=ReadPreference.PRIMARY)
    try:
        document = await collection.find_one(
            {'_id': 'warriors-united-dashboard'},
            {'_id': 1, 'revision': 1, 'owner': 1, 'lease_until': 1, 'format': 1},
        )
        return _hosting_snapshot_metadata(document)
    except DashboardDurabilityError:
        raise
    except Exception as exc:
        raise DashboardDurabilityError('CWL season hosting state unavailable.') from exc


def _hosting_snapshot_metadata(document):
    """Validate metadata without requiring a currently active writer lease."""
    if (not isinstance(document, dict)
            or not strict_int(document.get('revision')) or document['revision'] < 0
            or not isinstance(document.get('owner'), str) or not document['owner']
            or not isinstance(document.get('lease_until'), datetime)
            or not strict_int(document.get('format')) or document['format'] not in (1, 2)):
        raise DashboardDurabilityError('CWL season hosting state unavailable.')
    lease = document['lease_until']
    lease = (lease.replace(tzinfo=timezone.utc) if lease.tzinfo is None
             else lease.astimezone(timezone.utc))
    return {'revision': int(document['revision']), 'owner': document['owner'],
            'lease_until': lease, 'format': int(document['format'])}


async def _read_hosting_snapshot(mongo, read_rows, *, missing_as_empty=False,
                                 include_metadata=False, cached_parts=None,
                                 return_parts=False):
    """Read hosting rules from the published image without leasing or touching disk."""
    import asyncio

    collection = mongo.cwl_dashboard_state.with_options(
        read_concern=ReadConcern('majority'), read_preference=ReadPreference.PRIMARY)
    try:
        document = await collection.find_one({'_id': 'warriors-united-dashboard'})
        if document is None and missing_as_empty:
            return {}
        if not _current_snapshot(document):
            raise DashboardDurabilityError('CWL season hosting state unavailable.')

        document, parts = await _snapshot_documents(collection, document, cached_parts=cached_parts)
        def read():
            db = decode(document) if parts is None else decode(document, parts)
            try:
                result = read_rows(db)
                if include_metadata:
                    metadata = _hosting_snapshot_metadata(document)
                    return {**result, 'snapshot_revision': metadata['revision'],
                            'snapshot_owner': metadata['owner'],
                            'snapshot_lease_until': metadata['lease_until']}
                return result
            finally:
                db.close()
        result = await asyncio.to_thread(read)
        return (result, parts or {}) if return_parts else result
    except DashboardDurabilityError:
        raise
    except Exception as exc:
        raise DashboardDurabilityError('CWL season hosting state unavailable.') from exc


async def read_lazy_hosting_snapshot(mongo):
    """Read hosts bound to the revision and lease of the image actually decoded."""
    return await _read_hosting_snapshot(mongo, lazy_hosting_clans, include_metadata=True)


class LazyHostingSnapshotCache:
    """Retain a verified host list through short dashboard read or lease failures."""

    MAX_AGE_SECONDS = 6 * 60 * 60

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._snapshot = None
        self._verified_at = None
        self._lock = asyncio.Lock()
        self._parts = {}

    def _matches(self, snapshot, cycle, season_id):
        return ((cycle is None or snapshot['cycle'] == cycle)
                and (season_id is None or snapshot['season_id'] == season_id))

    def _clear(self):
        self._snapshot = None
        self._verified_at = None
        self._parts = {}

    def _result(self, *, stale, reason=None):
        age = self._clock() - self._verified_at
        if age < 0 or (stale and age > self.MAX_AGE_SECONDS):
            self._clear()
            raise DashboardDurabilityError('Lazy CWL host list is too old.')
        return {**deepcopy(self._snapshot), 'snapshot_stale': stale,
                'snapshot_stale_reason': reason}

    async def read(self, mongo, *, cycle=None, season_id=None):
        """Use metadata reads normally and reload only a changed or absent image.

        Known season and cycle constraints invalidate an older cached list even
        when the dashboard cannot currently supply a replacement. A matching
        revision read renews fallback age only while its writer lease is healthy.
        Changed manifests reuse verified content-addressed parts still referenced.
        """
        async with self._lock:
            if self._snapshot is not None and not self._matches(
                    self._snapshot, cycle, season_id):
                self._clear()
            try:
                metadata = await read_dashboard_snapshot_metadata(mongo)
            except DashboardDurabilityError:
                if self._snapshot is None:
                    raise
                return self._result(stale=True, reason='read_failed')
            if metadata['lease_until'] <= utcnow():
                if self._snapshot is None:
                    raise DashboardDurabilityError('Lazy CWL host list is unavailable.')
                return self._result(stale=True, reason='lease_expired')
            if (self._snapshot is None
                    or metadata['revision'] != self._snapshot['snapshot_revision']):
                try:
                    snapshot, parts = await _read_hosting_snapshot(
                        mongo, lazy_hosting_clans, include_metadata=True,
                        cached_parts=self._parts, return_parts=True,
                    )
                except DashboardDurabilityError:
                    if self._snapshot is None:
                        raise
                    return self._result(stale=True, reason='read_failed')
                if not self._matches(snapshot, cycle, season_id):
                    self._clear()
                    raise DashboardDurabilityError('Lazy CWL host list has another season.')
                self._snapshot = snapshot
                self._parts = parts
            self._verified_at = self._clock()
            return self._result(stale=False)


async def read_lazy_hosting_clans(mongo):
    """Read the current member season's Lazy hosts from the published snapshot."""
    return await _read_hosting_snapshot(mongo, lazy_hosting_clans)


async def read_saved_weights(mongo, guild_id):
    """Read all saved weights from the published image, retaining no image/cache.

    The existing dashboard image belongs only to Warriors United; reject another
    guild before reading it rather than treating this global image as tenant data.
    This uses the same committed majority/primary read and in-memory decode as
    hosting checks. The caller owns its timeout and decoded-weight cache.
    """
    from utils.clan_weights import replacement_saved_weights
    from utils.constants import WARRIORS_UNITED_GUILD_ID

    if not strict_int(guild_id) or guild_id != WARRIORS_UNITED_GUILD_ID:
        raise DashboardDurabilityError('Saved weights state unavailable.')

    def read(db):
        tables = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'player_weights', 'clan_player_weights'}.intersection(tables):
            raise DashboardDurabilityError('Saved weights state unavailable.')
        db.execute('PRAGMA query_only=ON')
        return replacement_saved_weights(db)

    try:
        return await _read_hosting_snapshot(mongo, read)
    except DashboardDurabilityError as exc:
        raise DashboardDurabilityError('Saved weights state unavailable.') from exc


def cwl_hosting_pools(db, cycle):
    """Use only the published member season when it matches the war month."""
    season = member_signup_state(db)
    if season['cycle'] != cycle:
        return {}
    rows = db.execute(
        "SELECT tag,pool FROM lineup_rules WHERE season_id=? AND pool IN ('main','lazy')",
        (season['season_id'],),
    )
    return dict(rows)


async def read_cwl_hosting_pools(mongo, cycle):
    """Return explicit pools only for the same published member-season month."""
    return await _read_hosting_snapshot(
        mongo, lambda db: cwl_hosting_pools(db, cycle), missing_as_empty=True,
    )
