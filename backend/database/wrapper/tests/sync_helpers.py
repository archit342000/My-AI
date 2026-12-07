"""Shared helpers of the sync-bookkeeping tests: a per-test migrated database and readers of `sync_changes` and rows."""
import itertools
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from backend.database.cache_layer import cache_layer
from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db


@contextmanager
def migrated_db():
    """A fresh migrated database in a temp dir; yields a `DatabaseWrapper` and removes everything afterwards."""
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "sync.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), patch("backend.database.init_db.DB_PATH", db_path), \
            patch("backend.database.db_wrapper.DB_PATH", db_path):
        with cache_layer._global_lock:
            cache_layer._tables.clear()
        init_db()
        yield DatabaseWrapper()
    shutil.rmtree(tmp_dir)


def query(sql: str, params: tuple = ()) -> list:
    """Run a read and return rows as dicts."""
    conn = make_connection()
    try:
        cur = conn.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def log_rows(entity: str = None, ref: str = None) -> list:
    """`sync_changes` rows in seq order, optionally of one entity or ref."""
    sql, params = "SELECT * FROM sync_changes WHERE 1 = 1", []
    if entity:
        sql += " AND entity = ?"
        params.append(entity)
    if ref:
        sql += " AND ref = ?"
        params.append(ref)
    return query(sql + " ORDER BY seq", tuple(params))


def row(table: str, key: str) -> dict:
    """One row of a synced table by id (with every column), or None."""
    rows = query(f"SELECT * FROM {table} WHERE id = ?", (key,))
    return rows[0] if rows else None


def restamped(before: dict, after: dict) -> set:
    """The synced columns whose `field_ts` stamp differs between two reads of a row (the columns a write changed)."""
    old, new = json.loads(before["field_ts"] or "{}"), json.loads(after["field_ts"] or "{}")
    return {col for col, at in new.items() if old.get(col) != at}


@contextmanager
def rising_clock():
    """Make `sync_log.now_ms` return 1000, 2000, ... so two writes always get different `field_ts` stamps."""
    ticks = itertools.count(1000, 1000)
    with patch("backend.database.sync_log.now_ms", side_effect=lambda: next(ticks)):
        yield
