"""
Field rules for pushed skills, personas and memories (`docs/sync-content.md`): pure functions that do no database access.

The sync push appliers call these. Only `normalize_skill_name` is shared with the web routes (`backend/chat/router.py`); the routes keep
their own checks, so the size limits and the required fields here apply to pushed items only. Every failure is a `UserDataError` whose
`reason` is a constant of `validators`; callers map it to their own fixed code and never show the exception text. Nothing here imports
`backend.database`, so the database mixins can import it without a cycle.
"""
from typing import Any

from backend import config
from backend.user_data.validators import INVALID, TOO_LARGE, UNKNOWN, UserDataError, check_encodable

SKILL_FIELDS = ("name", "description", "instructions")
PERSONA_FIELDS = ("name", "content", "is_default", "research_mode", "file_system_mode", "browsing_mode", "git_mode", "code_execution_mode")
PERSONA_FLAGS = PERSONA_FIELDS[2:]
MEMORY_FIELDS = ("content", "tag")

# Column to the fields a created row must carry (the NOT NULL columns and the web routes' required fields).
SKILL_REQUIRED = ("name", "description")
PERSONA_REQUIRED = ("name", "content")
MEMORY_REQUIRED = ("content", "tag")


def normalize_skill_name(name: str) -> str:
    """The stored form of a skill name: surrounding space trimmed, spaces to `-`, `/` removed (the web routes' rule)."""
    return name.strip().replace(" ", "-").replace("/", "")


def _short(value: Any) -> str:
    """A non-empty string of at most `USER_CONTENT_NAME_MAX_CHARS` characters (a `name` or `tag`), stored as sent."""
    if not isinstance(value, str):
        raise UserDataError(INVALID)
    check_encodable(value)
    if not value.strip():
        raise UserDataError(INVALID)
    if len(value) > config.USER_CONTENT_NAME_MAX_CHARS:
        raise UserDataError(TOO_LARGE)
    return value


def _text(value: Any, required: bool) -> str:
    """A string of at most `USER_CONTENT_TEXT_MAX_BYTES` UTF-8 bytes; blank only when not `required`."""
    if not isinstance(value, str):
        raise UserDataError(INVALID)
    check_encodable(value)
    if required and not value.strip():
        raise UserDataError(INVALID)
    if len(value.encode("utf-8")) > config.USER_CONTENT_TEXT_MAX_BYTES:
        raise UserDataError(TOO_LARGE)
    return value


def _flag(value: Any) -> int:
    """0 or 1 from a bool, 0 or 1; anything else (2, "1", None) is invalid."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise UserDataError(INVALID)


def validate_skill_field(name: str, value: Any) -> str:
    """
    The database value of one skill field. `name` must already be in the form `normalize_skill_name` gives (a name it would change is
    refused, never rewritten, so a device and the server never hold different names); `description` is not blank; `instructions` may be empty.

    Raises:
        UserDataError: `unknown_field`, `invalid`, `too_large`.
    """
    if name == "name":
        text = _short(value)
        if normalize_skill_name(text) != text:
            raise UserDataError(INVALID)
        return text
    if name == "description":
        return _text(value, True)
    if name == "instructions":
        return _text(value, False)
    raise UserDataError(UNKNOWN)


def validate_persona_field(name: str, value: Any) -> Any:
    """The database value of one persona field: `name` and `content` not blank, the five flags 0 or 1 from a bool or 0/1."""
    if name == "name":
        return _short(value)
    if name == "content":
        return _text(value, True)
    if name in PERSONA_FLAGS:
        return _flag(value)
    raise UserDataError(UNKNOWN)


def validate_memory_field(name: str, value: Any) -> str:
    """The database value of one memory field: `content` not blank, `tag` a non-blank short string."""
    if name == "content":
        return _text(value, True)
    if name == "tag":
        return _short(value)
    raise UserDataError(UNKNOWN)

