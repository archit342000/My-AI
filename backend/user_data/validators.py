"""
Field rules for per-user settings and MCP server definitions (`docs/user-data.md`): pure functions that do no database access.

REST routes, the wrapper mixins and the push appliers all call these, so a value is valid everywhere or rejected everywhere. Every
failure is a `UserDataError` whose `reason` is one of the constants below; callers map it to their own fixed message or code and never
show the exception text. This package's `__init__` stays empty: the database mixins import this module, so an import of the router
here would make a cycle.
"""
import json
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from backend import config
from backend.user_data import credentials

CREDENTIAL = "credential"      # a credential field, name, URL part or token
INVALID = "invalid"            # wrong type, shape or format
UNKNOWN = "unknown_field"      # a field this entity does not have
TOO_LARGE = "too_large"        # over a length, count or size limit
LIMIT = "limit"                # the per-user count cap

MAX_NAME = 100
MAX_URL = 2048
MAX_COMMAND = 1024
MAX_ARGS = 50
MAX_ARG = 1024
MAX_DEPTH = 8
_KEY = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
MCP_FIELDS = ("name", "url", "command", "args", "enabled")


class UserDataError(ValueError):
    """A value that breaks a rule; `reason` is one of the module constants."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def validate_setting_key(key: Any) -> str:
    """The key itself if it matches `[a-z][a-z0-9_.-]{0,63}` and is not a credential name."""
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise UserDataError(INVALID)
    if credentials.is_credential_name(key):
        raise UserDataError(CREDENTIAL)
    return key


def _walk(value: Any) -> None:
    """Check depth (at most `MAX_DEPTH` containers), string keys and credential-named keys, iteratively and without serialising."""
    stack = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            if depth + 1 > MAX_DEPTH:
                raise UserDataError(INVALID)
            for k, v in node.items():
                if not isinstance(k, str):
                    raise UserDataError(INVALID)
                if credentials.is_credential_name(k):
                    raise UserDataError(CREDENTIAL)
                stack.append((v, depth + 1))
        elif isinstance(node, list):
            if depth + 1 > MAX_DEPTH:
                raise UserDataError(INVALID)
            stack.extend((v, depth + 1) for v in node)


def validate_setting_value(value: Any) -> str:
    """
    The JSON text of a setting value (keys sorted, so equal values have equal text).

    Raises:
        UserDataError: nested deeper than 8 or a non-string key (`invalid`), a credential-named key anywhere inside, lists
            included (`credential`), not JSON (`invalid`), or serialised over `USER_SETTING_VALUE_MAX_BYTES` (`too_large`).
    """
    _walk(value)
    try:
        text = json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True)
        size = len(text.encode("utf-8"))
    except (ValueError, TypeError, UnicodeEncodeError):  # NaN, an object that is not JSON, a lone surrogate
        raise UserDataError(INVALID) from None
    if size > config.USER_SETTING_VALUE_MAX_BYTES:
        raise UserDataError(TOO_LARGE)
    return text


def check_encodable(text: str) -> None:
    """A string SQLite can bind: a lone surrogate (JSON `\\ud800`) does not encode and would otherwise fail the write, and a whole push."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise UserDataError(INVALID) from None


def _text(value: Any, limit: int, nullable: bool) -> Optional[str]:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise UserDataError(INVALID)
    value = value.strip()
    check_encodable(value)
    if len(value) > limit:
        raise UserDataError(TOO_LARGE)
    return value or None if nullable else value


def _url(value: Any) -> Optional[str]:
    url = _text(value, MAX_URL, True)
    if url is None:
        return None
    try:
        parts = urlsplit(url)
        credentialed = credentials.url_has_credentials(url)
    except ValueError:
        raise UserDataError(INVALID) from None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise UserDataError(INVALID)
    if credentialed:
        raise UserDataError(CREDENTIAL)
    return url


def validate_mcp_field(name: str, value: Any) -> Any:
    """
    The database value of one MCP definition field: `name` a trimmed string of 1-100 characters, `url` null or an http(s) URL of at
    most 2048 characters without user-info or a credential-named parameter, `command` null or at most 1024 characters with no
    credential token, `args` the JSON text of a list of at most 50 strings of at most 1024 characters with no credential token,
    `enabled` 0 or 1 from a bool.

    Raises:
        UserDataError: `credential` for a credential-named field or a credential in a value, `unknown_field`, `invalid`, `too_large`.
    """
    if name not in MCP_FIELDS:
        raise UserDataError(CREDENTIAL if credentials.is_credential_name(name, strict=True) else UNKNOWN)
    if name == "name":
        text = _text(value, MAX_NAME, False)
        if not text:
            raise UserDataError(INVALID)
        return text
    if name == "url":
        return _url(value)
    if name == "command":
        command = _text(value, MAX_COMMAND, True)
        if command is not None and credentials.scan_tokens(command, []):
            raise UserDataError(CREDENTIAL)
        return command
    if name == "enabled":
        if not isinstance(value, bool):
            raise UserDataError(INVALID)
        return int(value)
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        raise UserDataError(INVALID)
    for arg in value:
        check_encodable(arg)
    if len(value) > MAX_ARGS or any(len(a) > MAX_ARG for a in value):
        raise UserDataError(TOO_LARGE)
    if credentials.args_have_credentials(value):
        raise UserDataError(CREDENTIAL)
    return json.dumps(value, ensure_ascii=False)


def stored_args(row: Dict[str, Any]) -> List[str]:
    """
    The `args` of a stored or merged row as a list of strings (the column is JSON text; empty or null is `[]`).

    Raises:
        UserDataError: text that does not parse, or is not a list of strings, so a row damaged outside this code is refused (one item,
            one request) instead of failing a whole push; readers catch it and blank.
    """
    raw = row.get("args")
    if raw in (None, ""):
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise UserDataError(INVALID) from None
    if not isinstance(parsed, list) or not all(isinstance(a, str) for a in parsed):
        raise UserDataError(INVALID)
    return parsed


def validate_mcp_row(row: Dict[str, Any], check_stream: bool) -> None:
    """
    The cross-field rules of a resulting row (database values): a non-empty `name`, at least one of `url` and `command`, and when
    `check_stream` the token-stream rule over `command` followed by `args` together (a credential split across the two fields).
    `check_stream` is False for a PATCH that writes neither, so a stored row that predates the rules still takes unrelated edits.
    """
    if not row.get("name"):
        raise UserDataError(INVALID)
    if not row.get("url") and not row.get("command"):
        raise UserDataError(INVALID)
    if check_stream and credentials.scan_tokens(row.get("command"), stored_args(row)):
        raise UserDataError(CREDENTIAL)
