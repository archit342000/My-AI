"""Builders for push bodies shared by the sync push tests."""
from backend.database.uuid7 import new_uuid7


def msg(uuid=None, role="user", content="hi", created_at=1_765_000_000_000, **extra):
    """A pushed message object (a fresh uuid unless given)."""
    return {"uuid": uuid or new_uuid7(), "role": role, "content": content, "created_at": created_at, **extra}


def block(chat_uuid=None, messages=(), base=None, parent_uuid=None, tombstones=(), meta=None, **extra):
    """A chat block of a push."""
    out = {"uuid": chat_uuid or new_uuid7(), "base": base, "parent_uuid": parent_uuid, "messages": list(messages),
           "tombstones": list(tombstones), "meta": meta or {}}
    out.update(extra)
    return out


def push(*blocks, push_id=None, entities=None):
    """A push body of the given chat blocks."""
    body = {"push_id": push_id or new_uuid7(), "chats": list(blocks)}
    if entities is not None:
        body["entities"] = entities
    return body


def at(value, when):
    """A `meta` entry `{v, at}`."""
    return {"v": value, "at": when}
