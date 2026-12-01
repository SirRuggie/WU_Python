"""Explicit auth-ledger transfer for replacement-host fixtures, never production."""

from contextlib import closing
import os
import sqlite3

from utils.dashboard_local_store import DashboardLocalStore, completion_path, local_path


def transfer_local_fixture(source_main, target_main):
    """Transfer a verified SQLite snapshot and matching receipt to a fixture host.

    Mongo deliberately excludes this file. This copies only the auth/claim ledger,
    so role-progress loss/recovery tests retain their separate intended failures.
    Never overwrite an existing target ledger or receipt.
    """
    DashboardLocalStore.open_completed(source_main, required=True, readonly=True)
    target = local_path(target_main)
    receipt = completion_path(target_main)
    assert not target.exists() and not receipt.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    source_uri = local_path(source_main).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with closing(sqlite3.connect(target)) as destination:
            source.backup(destination)
    receipt.write_bytes(completion_path(source_main).read_bytes())
    receipt.chmod(0o600)
    DashboardLocalStore.open_completed(target_main, required=True, readonly=True)
