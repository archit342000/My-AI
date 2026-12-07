"""Builds a realistic database in the schema `init_db()` produced before the sync migration (MA-118).

The data is synthetic and deterministic (seeded). The owner's real `chats.db` is never read.
"""
import json
import random
import sqlite3

from backend.database.tests.legacy_schema import LEGACY_SCHEMA

ADMIN_EMAIL = "admin@test"
LONG_CONTENT = "x" * (1024 * 1024)
UNICODE_CONTENT = "Zażółć gęślą jaźń \U0001F600 日本語 ‮ rtl \x00-free"

COUNTS = {"users": 3, "chats": 40, "messages": 3000, "skills": 15, "personas": 6, "memories": 25}


def create_legacy_schema(conn: sqlite3.Connection) -> None:
    """Create every table, index and trigger of the previous schema in an empty database."""
    for _kind, _name, sql in LEGACY_SCHEMA:
        conn.execute(sql)


def build_legacy_db(path: str, seed: int = 7) -> dict:
    """
    Create `path` as a previous-schema database full of realistic rows.

    Returns:
        A dict of what was inserted: `counts` per table and `temporary_chats` (ids of temporary chats).
    """
    rng = random.Random(seed)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys=ON")
    create_legacy_schema(conn)
    base_ts = 1_700_000_000.0

    conn.executemany(
        "INSERT INTO users (id, email, role, is_active, created_at) VALUES (?,?,?,?,?)",
        [("u-admin", ADMIN_EMAIL, "admin", 1, base_ts), ("u-bob", "bob@test", "user", 1, base_ts + 1),
         ("u-eve", "eve@test", "user", 1, base_ts + 2)],
    )
    owners = ["u-admin", "u-bob", "u-eve"]

    for i in range(3):
        conn.execute("INSERT INTO workspaces (id, name, timestamp, user_id) VALUES (?,?,?,?)",
                     (f"ws_{i}", f"Workspace {i}", base_ts + i, owners[i]))

    for i in range(6):
        conn.execute(
            "INSERT INTO personas (id, name, content, is_default, timestamp, user_id) VALUES (?,?,?,?,?,?)",
            (f"persona-{i}", f"Persona {i}", f"You are persona {i}. " * 5, int(i == 0), base_ts + i,
             None if i == 5 else owners[i % 3]))

    for i in range(15):
        # Ownerless skills get unique names (the old schema forbids sharing); owned names may repeat across users.
        owner = None if i >= 12 else owners[i % 3]
        name = f"skill-{i}" if owner is None else f"skill-{i // 3}"
        conn.execute("INSERT INTO skills (id, name, description, instructions, timestamp, user_id) VALUES (?,?,?,?,?,?)",
                     (f"skill-id-{i}", name, f"About {name}", f"Do {name} well.\n" * 3, base_ts + i, owner))

    for i in range(25):
        conn.execute("INSERT INTO memories (id, content, tag, timestamp, user_id) VALUES (?,?,?,?,?)",
                     (f"mem-{i}", f"Remember fact {i}", rng.choice(["work", "home", "food"]), base_ts + i,
                      None if i % 8 == 7 else owners[i % 3]))

    conn.execute("INSERT INTO system_settings (key, value) VALUES ('theme', 'dark')")

    temporary = []
    per_chat = COUNTS["messages"] // COUNTS["chats"]
    extra = COUNTS["messages"] - per_chat * COUNTS["chats"]
    msg_total = 0
    for ci in range(COUNTS["chats"]):
        chat_id = f"chat-{ci:03d}"
        ts = base_ts + ci * 3600
        is_temp = 1 if ci in (5, 17) else 0
        if is_temp:
            temporary.append(chat_id)
        # chat 9 has no map, chat 10 an invalid one; chats 30-33 are ownerless (backfilled to the admin)
        owner = None if 30 <= ci <= 33 else owners[ci % 3]
        conn.execute(
            "INSERT INTO chats (id, title, timestamp, last_model, user_id, is_temporary, workspace_id, persona_id, "
            "history_compression) VALUES (?,?,?,?,?,?,?,?,?)",
            (chat_id, f"Chat {ci}", ts if ci != 11 else None, "qwen", owner, is_temp,
             f"ws_{ci % 3}" if ci % 4 == 0 else None, f"persona-{ci % 5}" if ci % 3 == 0 else None,
             None))
        n = per_chat + (extra if ci == 0 else 0)
        ids = []
        last_user = last_assistant = None
        user_id = None
        for mi in range(n):
            if mi % 4 == 0:
                role, user_id = "user", None
            elif mi % 4 == 1:
                role = "assistant"
            elif mi % 4 == 2:
                role = "tool"
            else:
                role = "assistant"
            content = f"Message {mi} of chat {ci}. " + "lorem ipsum " * rng.randint(1, 20)
            tool_calls = tool_call_id = name = None
            attachments = None
            if role == "assistant" and mi % 4 == 1:
                tool_calls = json.dumps([{"id": f"call-{ci}-{mi}", "type": "function",
                                          "function": {"name": "web_search", "arguments": "{\"q\": \"x\"}"}}])
            if role == "tool":
                tool_call_id, name = f"call-{ci}-{mi - 1}", "web_search"
            if role == "user" and mi % 8 == 0:
                attachments = json.dumps([{"file_id": f"file-{ci}-{mi}", "name": "notes.txt", "size": 12,
                                           "mime_type": "text/plain"}])
            if ci == 3 and mi == 1:
                content = LONG_CONTENT
            if ci == 4 and mi == 0:
                content = UNICODE_CONTENT
            cur = conn.execute(
                "INSERT INTO messages (chat_id, role, content, timestamp, model, tool_calls, tool_call_id, name, "
                "parent_id, parent_type, reasoning_content, attachments, duration_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (chat_id, role, content, None if (ci == 12 and mi < 3) else ts + mi, "qwen" if role != "user" else None,
                 tool_calls, tool_call_id, name, user_id if role != "user" else None, "main",
                 "thinking..." if role == "assistant" and mi % 8 == 1 else None, attachments,
                 120 if role == "tool" else None))
            ids.append(cur.lastrowid)
            if role == "user":
                user_id = cur.lastrowid
                last_user = user_id
            elif role == "assistant":
                last_assistant = cur.lastrowid
        # edited chat: delete a middle message; truncated chat: drop the tail (hard deletes, as the app does)
        if ci == 20:
            conn.execute("DELETE FROM messages WHERE id = ?", (ids.pop(len(ids) // 2),))
        if ci == 21:
            for gone in ids[-5:]:
                conn.execute("DELETE FROM messages WHERE id = ?", (gone,))
            ids = ids[:-5]
        if ci == 9:
            order_map = None
        elif ci == 10:
            order_map = "not json {"
        else:
            order_map = json.dumps([{"type": "message", "id": i} for i in ids])
        conn.execute("UPDATE chats SET message_order_map=?, last_user_id=?, last_assistant_id=? WHERE id=?",
                     (order_map, last_user, last_assistant, chat_id))
        msg_total += len(ids)
        conn.execute("INSERT INTO sub_agent_messages (chat_id, parent_message_id, agent_name, sequence_order, role, content, "
                     "timestamp) VALUES (?,?,?,?,?,?,?)", (chat_id, str(ids[0]), "research_agent", 0, "assistant", "sub", ts))
        conn.execute("INSERT INTO collections (chat_id, parent_message_id, collection_type, items, timestamp) VALUES (?,?,?,?,?)",
                     (chat_id, str(ids[0]), "files", "[]", ts))
        conn.execute("INSERT INTO files (id, chat_id, original_filename, stored_filename, mime_type, file_size) "
                     "VALUES (?,?,?,?,?,?)", (f"file-{ci}-0", chat_id, "notes.txt", f"stored-{ci}.txt", "text/plain", 12))
    conn.commit()
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("users", "chats", "messages", "skills", "personas", "memories", "sub_agent_messages",
                        "collections", "files", "workspaces")}
    conn.close()
    return {"counts": counts, "temporary_chats": temporary, "messages_inserted": msg_total}
