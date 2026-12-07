"""Helpers of the sync pull tests: raw rows of settings and MCP servers (inserted directly, as a restore or hand edit would) and a full column set."""
import json
import uuid

from backend.database.db_layer import make_connection
from backend.database import sync_log
from backend.sync import wire


def write(sql: str, params: tuple = ()) -> None:
    """Run one write statement and commit."""
    conn = make_connection()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def log(user_id: str, entity: str, ref: str, rev: int, chat_uuid: str = None) -> None:
    """Append one `sync_changes` row (as the write path would)."""
    write("INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, changed_at) VALUES (?, ?, ?, ?, ?, ?)",
          (user_id, entity, ref, chat_uuid, rev, sync_log.now_ms()))


def put_setting(user_id: str, key: str, value, rev: int = 1, deleted_at: int = None) -> None:
    """Insert a `user_settings` row and its log row."""
    write("INSERT OR REPLACE INTO user_settings (user_id, key, value, rev, deleted_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
          (user_id, key, json.dumps(value), rev, deleted_at, 1765000000000))
    log(user_id, "setting", key, rev)


def put_mcp(user_id: str, name: str = "tools", rev: int = 1, deleted_at: int = None, uid: str = None) -> str:
    """Insert an `mcp_servers` row (with a `field_ts` that must never be pulled) and its log row; returns its uuid."""
    uid = uid or str(uuid.uuid4())
    write("INSERT INTO mcp_servers (uuid, user_id, name, url, command, args, enabled, rev, deleted_at, field_ts, created_at) "
          "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, '{\"secret\": 1}', 1765000000000)",
          (uid, user_id, name, "https://mcp.example.com", None, json.dumps(["--flag"]), rev, deleted_at))
    log(user_id, "mcp_server", uid, rev)
    return uid


def page(db, user_id: str, after_seq: int = 0, check: str = None, limit: int = 200) -> dict:
    """`get_sync_page` with the real wire column set."""
    return db.get_sync_page(user_id, after_seq, check, limit, wire.SELECT_COLUMNS)
