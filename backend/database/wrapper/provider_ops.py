"""Database operations for model providers and their models (`providers`, `provider_models`)."""
import base64
import binascii
import json
import logging
import sqlite3
import time
import uuid
from typing import Any, Optional

from backend.database.db_layer import make_connection
from backend.logging import log_event

logger = logging.getLogger(__name__)

PROVIDER_KINDS = ("llamacpp", "openai", "anthropic")
KEY_TOKEN_PREFIX = "v1."
PROVIDER_NAME_MAX_LENGTH = 64
# Smallest decoded token body: 12-byte nonce, 16-byte GCM tag and at least one byte of key (see backend/providers/crypto.py).
_MIN_TOKEN_BYTES = 12 + 16 + 1

_UNSET = object()  # "leave this field alone" (None is a real value for context_window)

_PROVIDER_COLUMNS = "id, name, kind, base_url, enabled, key_encrypted IS NOT NULL, created_at, updated_at"
_MODEL_COLUMNS = "provider_id, model_id, context_window, capabilities, enabled, created_at, updated_at"


def _row_to_provider(row) -> dict:
    return {"id": row[0], "name": row[1], "kind": row[2], "base_url": row[3], "enabled": bool(row[4]),
            "has_key": bool(row[5]), "created_at": row[6], "updated_at": row[7]}


def _row_to_model(row) -> dict:
    return {"provider_id": row[0], "model_id": row[1], "context_window": row[2], "capabilities": json.loads(row[3]),
            "enabled": bool(row[4]), "created_at": row[5], "updated_at": row[6]}


def _valid_name(name) -> str:
    if not isinstance(name, str):
        raise ValueError("provider name must be a string")
    name = name.strip()
    if not 1 <= len(name) <= PROVIDER_NAME_MAX_LENGTH:
        raise ValueError(f"provider name must be 1-{PROVIDER_NAME_MAX_LENGTH} characters")
    if "/" in name or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("provider name must not contain '/' or control characters")
    return name


def _valid_kind(kind) -> str:
    if kind not in PROVIDER_KINDS:
        raise ValueError(f"provider kind must be one of {', '.join(PROVIDER_KINDS)}")
    return kind


def _valid_base_url(base_url) -> str:
    # Only a scheme check: the SSRF check belongs to the code that fetches the URL.
    if not isinstance(base_url, str) or not base_url.strip().lower().startswith(("http://", "https://")):
        raise ValueError("provider base_url must start with http:// or https://")
    return base_url.strip()


def _valid_token(token) -> str:
    """A stored key must be a `v1.` token whose body is base64url of at least nonce + tag + 1 bytes, never plaintext."""
    if isinstance(token, str) and token.startswith(KEY_TOKEN_PREFIX):
        try:
            raw = base64.b64decode(token[len(KEY_TOKEN_PREFIX):].encode("ascii"), altchars=b"-_", validate=True)
        except (binascii.Error, UnicodeEncodeError):
            raw = b""
        if len(raw) >= _MIN_TOKEN_BYTES:
            return token
    raise ValueError("provider key must be an encrypted token")


def _valid_model_id(model_id) -> str:
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("model_id must be a non-empty string")
    return model_id.strip()


def _valid_context_window(value) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("context_window must be a positive integer or None")
    return value


def _valid_capabilities(value) -> str:
    if value is None:
        value = {}
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, bool) for k, v in value.items()):
        raise ValueError("capabilities must be a dict of string to bool")
    return json.dumps(value, sort_keys=True)


class ProviderOpsMixin:
    """
    Mixin for the `providers` and `provider_models` tables (admin-global: no `user_id`).

    The API key is never handled in plaintext here: the wrapper stores and returns only the `v1.` token made by
    `backend/providers/crypto.py`, rejects anything else, and never puts it in a returned provider or model dict, a
    `log_event` payload or an exception text. Provider dicts carry `has_key` instead. Only the two internal getters
    `get_provider_key_token` and `get_provider_key_tokens` return tokens, for `crypto.py`.
    Invalid input raises `ValueError` with a fixed message.
    """

    def create_provider(self, name: str, kind: str, base_url: str, enabled: bool = True,
                        key_token: Optional[str] = None) -> Optional[dict]:
        """Create a provider and return its public dict. A duplicate name (any case) raises ValueError."""
        name, kind, base_url = _valid_name(name), _valid_kind(kind), _valid_base_url(base_url)
        token = None if key_token is None else _valid_token(key_token)
        provider_id, now = uuid.uuid4().hex, time.time()
        try:
            with make_connection() as conn:
                conn.execute(
                    "INSERT INTO providers (id, name, kind, base_url, key_encrypted, enabled, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (provider_id, name, kind, base_url, token, 1 if enabled else 0, now, now))
                conn.commit()
        except sqlite3.IntegrityError:
            raise ValueError("provider name already in use") from None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.create_provider error: {type(e).__name__}")
            raise
        log_event("provider_created", {"provider_id": provider_id, "name": name, "kind": kind})
        return self.get_provider(provider_id)

    def get_provider(self, provider_id: str) -> Optional[dict]:
        """Return the provider with this id or None."""
        try:
            with make_connection() as conn:
                row = conn.execute(f"SELECT {_PROVIDER_COLUMNS} FROM providers WHERE id = ?", (provider_id,)).fetchone()
                return _row_to_provider(row) if row else None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.get_provider error: {type(e).__name__}")
            raise

    def get_provider_by_name(self, name: str) -> Optional[dict]:
        """Return the provider with this name (case-insensitive) or None."""
        try:
            with make_connection() as conn:
                if not isinstance(name, str):
                    return None
                row = conn.execute(f"SELECT {_PROVIDER_COLUMNS} FROM providers WHERE name = ? COLLATE NOCASE",
                                   (name.strip(),)).fetchone()
                return _row_to_provider(row) if row else None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.get_provider_by_name error: {type(e).__name__}")
            raise

    def list_providers(self, enabled_only: bool = False) -> list:
        """Return providers ordered by name."""
        where = " WHERE enabled = 1" if enabled_only else ""
        try:
            with make_connection() as conn:
                rows = conn.execute(f"SELECT {_PROVIDER_COLUMNS} FROM providers{where} ORDER BY name COLLATE NOCASE").fetchall()
                return [_row_to_provider(r) for r in rows]
        except Exception as e:
            logger.error(f"ProviderOpsMixin.list_providers error: {type(e).__name__}")
            raise

    def update_provider(self, provider_id: str, name: Optional[str] = None, base_url: Optional[str] = None,
                        enabled: Optional[bool] = None) -> Optional[dict]:
        """Change the given fields (kind is fixed after creation). Returns the public dict, or None if no such provider."""
        sets, params, changed = [], [], []
        if name is not None:
            sets.append("name = ?"); params.append(_valid_name(name)); changed.append("name")
        if base_url is not None:
            sets.append("base_url = ?"); params.append(_valid_base_url(base_url)); changed.append("base_url")
        if enabled is not None:
            sets.append("enabled = ?"); params.append(1 if enabled else 0); changed.append("enabled")
        if not sets:
            return self.get_provider(provider_id)
        sets.append("updated_at = ?"); params.append(time.time())
        try:
            with make_connection() as conn:
                cur = conn.execute(f"UPDATE providers SET {', '.join(sets)} WHERE id = ?", (*params, provider_id))
                conn.commit()
                found = cur.rowcount > 0
        except sqlite3.IntegrityError:
            raise ValueError("provider name already in use") from None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.update_provider error: {type(e).__name__}")
            raise
        if not found:
            return None
        log_event("provider_updated", {"provider_id": provider_id, "changed": changed})
        return self.get_provider(provider_id)

    def set_provider_key_token(self, provider_id: str, token: Optional[str]) -> bool:
        """Store the encrypted key token (None clears it). Returns False if no such provider."""
        value = None if token is None else _valid_token(token)
        try:
            with make_connection() as conn:
                cur = conn.execute("UPDATE providers SET key_encrypted = ?, updated_at = ? WHERE id = ?",
                                   (value, time.time(), provider_id))
                conn.commit()
                found = cur.rowcount > 0
        except Exception as e:
            logger.error(f"ProviderOpsMixin.set_provider_key_token error: {type(e).__name__}")
            raise
        if found:
            log_event("provider_key_set" if value is not None else "provider_key_cleared", {"provider_id": provider_id})
        return found

    def get_provider_key_token(self, provider_id: str) -> Optional[str]:
        """Internal, for `backend/providers/crypto.py` only: the encrypted token, or None (no key or no provider)."""
        try:
            with make_connection() as conn:
                row = conn.execute("SELECT key_encrypted FROM providers WHERE id = ?", (provider_id,)).fetchone()
                return row[0] if row else None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.get_provider_key_token error: {type(e).__name__}")
            raise

    def get_provider_key_tokens(self) -> list:
        """Internal, for `backend/providers/crypto.py` only: `id`, `name` and `token` of every provider that has a key."""
        try:
            with make_connection() as conn:
                rows = conn.execute("SELECT id, name, key_encrypted FROM providers WHERE key_encrypted IS NOT NULL "
                                    "ORDER BY name COLLATE NOCASE").fetchall()
                return [{"id": r[0], "name": r[1], "token": r[2]} for r in rows]
        except Exception as e:
            logger.error(f"ProviderOpsMixin.get_provider_key_tokens error: {type(e).__name__}")
            raise

    def delete_provider(self, provider_id: str) -> bool:
        """Delete a provider; its models go with it (cascade). Returns False if no such provider."""
        try:
            with make_connection() as conn:
                cur = conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
                conn.commit()
                found = cur.rowcount > 0
        except Exception as e:
            logger.error(f"ProviderOpsMixin.delete_provider error: {type(e).__name__}")
            raise
        if found:
            log_event("provider_deleted", {"provider_id": provider_id})
        return found

    def upsert_provider_model(self, provider_id: str, model_id: str, context_window: Optional[int] = None,
                              capabilities: Optional[dict] = None, enabled: bool = True) -> dict:
        """Create or replace a model of a provider and return it. An unknown provider raises ValueError."""
        model_id = _valid_model_id(model_id)
        window, caps, now = _valid_context_window(context_window), _valid_capabilities(capabilities), time.time()
        try:
            with make_connection() as conn:
                conn.execute(
                    "INSERT INTO provider_models (provider_id, model_id, context_window, capabilities, enabled, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(provider_id, model_id) DO UPDATE SET context_window = excluded.context_window, "
                    "capabilities = excluded.capabilities, enabled = excluded.enabled, updated_at = excluded.updated_at",
                    (provider_id, model_id, window, caps, 1 if enabled else 0, now, now))
                conn.commit()
        except sqlite3.IntegrityError:
            raise ValueError("unknown provider") from None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.upsert_provider_model error: {type(e).__name__}")
            raise
        return self._get_provider_model(provider_id, model_id)

    def _get_provider_model(self, provider_id: str, model_id: str) -> Optional[dict]:
        with make_connection() as conn:
            row = conn.execute(f"SELECT {_MODEL_COLUMNS} FROM provider_models WHERE provider_id = ? AND model_id = ?",
                               (provider_id, model_id)).fetchone()
            return _row_to_model(row) if row else None

    def list_provider_models(self, provider_id: Optional[str] = None, enabled_only: bool = False) -> list:
        """Return models (of one provider, or all) ordered by provider then model id."""
        where, params = [], []
        if provider_id is not None:
            where.append("provider_id = ?"); params.append(provider_id)
        if enabled_only:
            where.append("enabled = 1")
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        try:
            with make_connection() as conn:
                rows = conn.execute(f"SELECT {_MODEL_COLUMNS} FROM provider_models{clause} ORDER BY provider_id, model_id",
                                    params).fetchall()
                return [_row_to_model(r) for r in rows]
        except Exception as e:
            logger.error(f"ProviderOpsMixin.list_provider_models error: {type(e).__name__}")
            raise

    def update_provider_model(self, provider_id: str, model_id: str, context_window: Any = _UNSET,
                              capabilities: Any = _UNSET, enabled: Any = _UNSET) -> Optional[dict]:
        """Change the given fields (omitted = leave; `context_window=None` makes it unknown). None if no such model."""
        sets, params = [], []
        if context_window is not _UNSET:
            sets.append("context_window = ?"); params.append(_valid_context_window(context_window))
        if capabilities is not _UNSET:
            sets.append("capabilities = ?"); params.append(_valid_capabilities(capabilities))
        if enabled is not _UNSET:
            sets.append("enabled = ?"); params.append(1 if enabled else 0)
        if not sets:
            return self._get_provider_model(provider_id, model_id)
        sets.append("updated_at = ?"); params.append(time.time())
        try:
            with make_connection() as conn:
                cur = conn.execute(f"UPDATE provider_models SET {', '.join(sets)} WHERE provider_id = ? AND model_id = ?",
                                   (*params, provider_id, model_id))
                conn.commit()
                if cur.rowcount == 0:
                    return None
        except Exception as e:
            logger.error(f"ProviderOpsMixin.update_provider_model error: {type(e).__name__}")
            raise
        return self._get_provider_model(provider_id, model_id)

    def apply_provider_model_refresh(self, provider_id: str, adds: list, window_sets: list) -> tuple:
        """
        Apply a model refresh in one `BEGIN IMMEDIATE` transaction and return `(added ids, updated ids)`.

        `adds` are dicts with `model_id`, `context_window`, `capabilities` and `enabled`; each is inserted with
        `ON CONFLICT DO NOTHING`, so a row that exists already (an admin's, or a concurrent refresh's) is never overwritten.
        `window_sets` are `(model_id, window)` pairs applied only where the stored window is still null. The returned lists
        hold only rows that really changed. A bad value raises `ValueError` and nothing is written; an unknown provider
        raises `ValueError("unknown provider")`.
        """
        now = time.time()
        added, updated = [], []
        conn = make_connection()
        try:
            c = conn.cursor()
            c.execute("BEGIN IMMEDIATE")
            try:
                for row in adds:
                    model_id = _valid_model_id(row["model_id"])
                    cur = c.execute(
                        "INSERT INTO provider_models (provider_id, model_id, context_window, capabilities, enabled, "
                        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(provider_id, model_id) DO NOTHING",
                        (provider_id, model_id, _valid_context_window(row.get("context_window")),
                         _valid_capabilities(row.get("capabilities")), 1 if row.get("enabled") else 0, now, now))
                    if cur.rowcount > 0:
                        added.append(model_id)
                for model_id, window in window_sets:
                    if _valid_context_window(window) is None:
                        raise ValueError("context_window must be a positive integer")
                    cur = c.execute("UPDATE provider_models SET context_window = ?, updated_at = ? "
                                    "WHERE provider_id = ? AND model_id = ? AND context_window IS NULL",
                                    (window, now, provider_id, _valid_model_id(model_id)))
                    if cur.rowcount > 0:
                        updated.append(model_id)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        except sqlite3.IntegrityError:
            raise ValueError("unknown provider") from None
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"ProviderOpsMixin.apply_provider_model_refresh error: {type(e).__name__}")
            raise
        finally:
            conn.close()
        return added, updated

    def delete_provider_model(self, provider_id: str, model_id: str) -> bool:
        """Delete one model of a provider. Returns False if there is none."""
        try:
            with make_connection() as conn:
                cur = conn.execute("DELETE FROM provider_models WHERE provider_id = ? AND model_id = ?",
                                   (provider_id, model_id))
                conn.commit()
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"ProviderOpsMixin.delete_provider_model error: {type(e).__name__}")
            raise
