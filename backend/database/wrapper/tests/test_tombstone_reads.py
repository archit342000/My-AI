"""
Cross-cutting guard: no read of a synced entity returns a tombstone (MA-119, `docs/sync.md` "rev and tombstones").

(a) Behavioural sweep: tombstone one row of each entity and call every public read of the wrappers.
(b) Source guard: every `SELECT` over `messages`, `chats`, `skills`, `personas` or `memories` in `wrapper/*.py` must mention
    `deleted_at`, unless it is allowlisted below with the reason it must see tombstones or reads an internal column by key.
Write statements are covered by the behavioural tests of each wrapper.
"""
import ast
import re
from pathlib import Path

from backend.database.wrapper.tests.sync_helpers import migrated_db

WRAPPER_DIR = Path(__file__).resolve().parents[1]
TABLES = r"(messages|chats|skills|personas|memories)"

# (file, a fragment of the normalized statement, reason)
ALLOWED = [
    ("base.py", "SELECT message_order_map FROM chats", "internal pointer read by chat id"),
    ("base.py", "SELECT * FROM chats WHERE id = ?", "raw fetch: callers (`_live_chat`, `ensure_chat_exists`) decide about tombstones"),
    ("history_ops.py", "SELECT message_order_map FROM chats", "internal order map read by chat id"),
    ("artifact_ops.py", "SELECT message_order_map FROM chats", "internal order map read by chat id"),
    ("message_ops.py", "SELECT message_order_map FROM chats", "internal order map read by chat id"),
    ("message_ops.py", "SELECT last_user_id, last_assistant_id, message_order_map FROM chats", "internal pointers by chat id"),
    ("message_ops.py", "SELECT history_compression FROM chats", "internal summary boundary by chat id"),
    ("message_ops.py", "SELECT 1 FROM messages WHERE uuid = ?", "uuid uniqueness spans tombstones (a deleted message is never resurrected)"),
    ("sync_ops.py", "AS parent_uuid FROM messages m JOIN chats c", "sync pull must see tombstones (it delivers them)"),
    ("chat_ops.py", "SELECT id FROM chats WHERE user_id = ?", "child-row cleanup of a deleted chat covers tombstoned chats too"),
]


def _statements():
    """Yield (file name, normalized SQL text) for every string literal or f-string in the wrappers that selects."""
    for path in sorted(WRAPPER_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parts = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}  # pieces of an f-string
        for node in ast.walk(tree):
            if id(node) in parts:
                continue
            if isinstance(node, ast.JoinedStr):
                text = "".join(p.value if isinstance(p, ast.Constant) else "{}" for p in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
            else:
                continue
            if re.search(r"\bSELECT\b", text) and re.search(rf"\b(FROM|JOIN)\s+{TABLES}\b", text):
                yield path.name, " ".join(text.split())


def test_every_select_over_a_synced_table_filters_tombstones_or_is_allowlisted():
    offenders = []
    for name, sql in _statements():
        if "deleted_at" in sql:
            continue
        if any(name == f and fragment in sql for f, fragment, _ in ALLOWED):
            continue
        offenders.append((name, sql[:140]))
    assert offenders == [], "unfiltered read of a synced table: add `deleted_at IS NULL` or allowlist it with a reason"


def test_every_allowlist_entry_still_matches_a_statement():
    statements = list(_statements())
    stale = [(f, frag) for f, frag, _ in ALLOWED if not any(n == f and frag in sql for n, sql in statements)]
    assert stale == []


def test_the_guard_scans_the_wrappers_and_sees_selects_with_joins():
    statements = list(_statements())
    assert len({name for name, _ in statements}) >= 5
    assert any("JOIN chats" in sql or "LEFT JOIN chats" in sql for _, sql in statements)


def test_every_public_read_skips_tombstoned_rows():
    with migrated_db() as db:
        ws = db.create_workspace("W", "u1")
        db.save_chat("live", "Live", 1.0, enable_thinking=1, user_id="u1", workspace_id=ws["id"])
        db.save_chat("dead", "Dead", 1.0, enable_thinking=1, user_id="u1", workspace_id=ws["id"])
        for chat in ("live", "dead"):
            db.add_message(chat, "user", f"{chat} user")
            db.add_message(chat, "assistant", f"{chat} assistant")
        db.delete_chat("dead")
        db.add_skill("s_live", "keep", "d", "i", "u1")
        db.add_skill("s_dead", "gone", "d", "i", "u1")
        db.delete_skill("s_dead", "u1")
        keep = db.create_persona("Keep", "c", "u1", is_default=0)
        gone = db.create_persona("Gone", "c", "u1", is_default=1)
        db.delete_persona(gone["id"], "u1")
        db.add_preference("keep", "t", "u1")
        dead_pref = db.add_preference("gone", "t", "u1")
        db.delete_preference(dead_pref, "u1")

        assert [c["id"] for c in db.get_all_chats("u1")] == ["live"]
        assert [c["id"] for c in db.get_listed_chats("u1")] == ["live"]
        assert db.get_all_chat_ids() == ["live"]
        assert db.get_chat("dead") is None and db.get_chat_full("dead") is None and db.get_chat_owner("dead") is None
        assert db.get_messages("dead") == [] and db.get_last_assistant_message("dead") is None
        assert [m["content"] for m in db.get_messages("live")] == ["live user", "live assistant"]
        assert db.ensure_chat_exists("dead", "u1") is None
        assert db.get_expired_temporary_chats("u1", 1e12) == []
        assert [s["id"] for s in db.get_all_skills("u1")] == ["s_live"]
        assert db.get_skill("s_dead", "u1") is None and db.get_skill_by_name("gone", "u1") is None
        assert [p["id"] for p in db.get_all_personas("u1")] == [keep["id"]]
        assert db.get_persona(gone["id"], "u1") is None and db.get_default_persona("u1") is None
        assert db.persona_name_exists("Gone", "u1") is False
        assert [p["content"] for p in db.get_all_preferences("u1")] == ["keep"]
