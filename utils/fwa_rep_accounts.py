"""Read the saved FWA Rep account list without initializing or changing SQLite."""
import os
import sqlite3
from pathlib import Path

from utils.clash_tags import normalize


def read_rep_tags():
    path = os.getenv("CWL_WEB_DB_PATH", "").strip()
    if not path:
        raise RuntimeError("FWA Rep list unavailable")
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2) as db:
        tags = set()
        for row in db.execute("SELECT tag FROM bonus_raffle_rep_accounts"):
            value = normalize(row[0]) if isinstance(row[0], str) else ''
            if not value.startswith('#') or not value[1:] or any(char not in '0289PYLQGRJCUV' for char in value[1:]):
                raise ValueError("FWA Rep list unavailable")
            tags.add(value)
        return tags
