import sqlite3

from backend.database.tests.legacy_fixture import build_legacy_db, COUNTS
from backend.database.tests.legacy_schema import LEGACY_SCHEMA


def test_fixture_builds_a_previous_schema_database(tmp_path):
    path = str(tmp_path / "old.db")
    info = build_legacy_db(path)
    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {name for kind, name, _ in LEGACY_SCHEMA if kind == "table"} <= tables
    for table, expected in info["counts"].items():
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == expected
    assert info["counts"]["chats"] == COUNTS["chats"]
    assert info["counts"]["users"] == 3 and info["counts"]["skills"] == 15
    assert info["counts"]["messages"] >= 2900
    for table in ("chats", "messages", "skills", "personas", "memories"):
        assert "uuid" not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_fixture_is_deterministic(tmp_path):
    a, b = str(tmp_path / "a.db"), str(tmp_path / "b.db")
    build_legacy_db(a)
    build_legacy_db(b)
    ca, cb = sqlite3.connect(a), sqlite3.connect(b)
    assert ca.execute("SELECT content FROM messages ORDER BY id").fetchall() == cb.execute("SELECT content FROM messages ORDER BY id").fetchall()
