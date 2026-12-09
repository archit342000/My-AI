"""
Credential rules for per-user settings and MCP server definitions (`docs/user-data.md`): pure functions, no database, no I/O.

A definition never carries a credential (they live on the device), so a name, a URL part or a command token that looks like one is
refused on write and blanked on read. Detection is by name, not by value: a secret typed into a free-text value is not recognised.
"""
import re
from typing import Any, Iterable, List
from urllib.parse import parse_qsl, urlsplit

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_NON_ALNUM = re.compile(r"[^A-Za-z0-9]+")
# Whole name segments that mark a credential, and adjacent segment pairs; `max_tokens` and `author` are not credentials.
_SEGMENTS = frozenset({"token", "secret", "secrets", "password", "passwords", "passwd", "pwd", "authorization", "bearer",
                       "cookie", "cookies", "credential", "credentials", "apikey", "apikeys", "header", "headers", "env"})
_PAIRS = frozenset({("api", "key"), ("api", "keys"), ("private", "key"), ("access", "key"), ("auth", "token")})
# Where the name is a URL query parameter, a flag or a header name, a bare `key`, `auth` or `sig` is a credential in practice.
_STRICT_SEGMENTS = _SEGMENTS | {"key", "keys", "auth", "sig", "signature"}
_URL_IN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*=")
_QUOTES = "\"'`"


def _segments(name: str) -> List[str]:
    """Lower-case segments of a name, split on non-alphanumerics and camel-case boundaries (`apiKey` gives `api`, `key`)."""
    parts = []
    for piece in _NON_ALNUM.split(name):
        parts += [p.lower() for p in _CAMEL.split(piece) if p]
    return parts


# A name ending like this is a credential even when written as one word (`PGPASSWORD`, `ACCESSTOKEN`).
_ENDINGS = ("password", "passwords", "passwd", "secret", "secrets", "secretkey", "accesskey", "accesskeys", "secretkeys", "privatekey", "privatekeys", "passkey", "passkeys", "apikey", "apikeys", "token")
# In a flag or `NAME=value` of a command, `env` is not a credential (`NODE_ENV=production`); as a field or setting name it is. The shell variable `PWD=` (exactly) is exempt in `_token_hit`; `MYSQL_PWD=` and `--pwd` are credentials.
_NOT_IN_COMMANDS = frozenset({"env"})


def is_credential_name(name: Any, strict: bool = False, in_command: bool = False) -> bool:
    """
    Whether `name` (a field, setting key, object key, query parameter, flag or header name) names a credential.

    `strict` is for names that are URL query parameters, flags or header names, where a bare `key`, `auth`, `sig` or `signature`
    also counts; `in_command` is for a flag or `NAME=value` of a command, where `env` does not. Names that are not strings are not credentials (the caller rejects them as invalid).
    """
    if not isinstance(name, str):
        return False
    parts = _segments(name)
    words = _STRICT_SEGMENTS if strict else _SEGMENTS
    if in_command:
        words = words - _NOT_IN_COMMANDS
    if any(p in words for p in parts) or "".join(parts).endswith(_ENDINGS):
        return True
    return any((a, b) in _PAIRS for a, b in zip(parts, parts[1:]))


def _query_names(text: str) -> List[str]:
    """Parameter names of a query or fragment: `;` separates like `&`, names are percent-decoded."""
    return [name for name, _ in parse_qsl(text.replace(";", "&"), keep_blank_values=True)]


def url_has_credentials(url: str) -> bool:
    """
    Whether `url` holds user-info or a credential-named query or fragment parameter.

    A secret inside the path or a bare value with no name is not detectable (documented limit). Raises `ValueError` for text that
    does not parse as a URL (`http://[::1`).
    """
    parts = urlsplit(url)
    host_part = parts.netloc
    if "@" in host_part or parts.username is not None or parts.password is not None:
        return True
    return any(is_credential_name(n, strict=True) for n in _query_names(parts.query) + _query_names(parts.fragment))


def _url_hit(token: str) -> bool:
    """A URL inside the token (`https://u:p@h/`, `--sse-url=https://h/?api_key=x`, `PROXY=http://u:p@h`) with user-info or a credential parameter."""
    for url in _URL_IN_TOKEN.findall(token):
        try:
            if url_has_credentials(url):
                return True
        except ValueError:
            continue  # not a URL after all: the other rules decide
    return False


def _token_hit(token: str) -> bool:
    """One whitespace-separated token of a command or argument list: a credential flag, assignment, header or bearer value, or a credentialed URL."""
    low = token.lower()
    if low == "bearer" or low.startswith("authorization:") or _url_hit(token):
        return True
    if token.startswith("PWD="):  # the shell's working directory, not a password (`MYSQL_PWD=` still is one)
        return False
    if token.startswith("-"):
        return is_credential_name(token.lstrip("-").split("=", 1)[0], strict=True, in_command=True)
    if _ASSIGN.match(token):
        return is_credential_name(token.split("=", 1)[0], strict=True, in_command=True)
    if ":" in token:  # `X-Api-Key:` or `X-Api-Key:abc`
        return is_credential_name(token.split(":", 1)[0], strict=True)
    return False


def scan_tokens(command: Any, args: Iterable[Any]) -> bool:
    """
    The token-stream rule: whether the tokens of `command` followed by those of every arg hold a credential.

    Each element has its quote characters removed and is split on whitespace, so `"--token abc"` as one element is caught like
    two elements. A hit is a flag whose name is a credential (`--token`, `--api-key=abc`), a `NAME=value` whose name is one,
    a header-style `Name: value` whose name is one, `Authorization:` and `Bearer`. Elements that are not strings are skipped.
    """
    elements = ([command] if isinstance(command, str) else []) + [a for a in args if isinstance(a, str)]
    for element in elements:
        for token in element.translate({ord(q): None for q in _QUOTES}).split():
            if _token_hit(token):
                return True
    return False


def args_have_credentials(args: Iterable[Any]) -> bool:
    """The token-stream rule over `args` alone."""
    return scan_tokens(None, args)
