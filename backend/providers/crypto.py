"""
Encryption of model-provider API keys at rest.

This is the only module that turns a plaintext provider key into a stored token and back. The key is sealed with
AES-256-GCM under a key derived (HKDF-SHA256) from `config.PROVIDER_KEY_SECRET`, with the provider id as associated data,
so a token copied to another provider's row does not decrypt. The database wrapper stores and returns only the token.

Nothing here logs, and every error carries a fixed message with no cause chained (`raise ... from None`), so neither a
key nor the secret can reach a log line or an exception text.
"""
import base64
import binascii
import os
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend import config
from backend.database.db_wrapper import db
from backend.database.wrapper.provider_ops import KEY_TOKEN_PREFIX

# Fixed parts of the stored format (not tunables: changing one makes stored tokens unreadable).
HKDF_INFO = b"my-ai provider key v1"
NONCE_BYTES = 12
GCM_TAG_BYTES = 16

_SECRET_MESSAGE = "PROVIDER_KEY_SECRET is not set or too short"


class ProviderKeyError(Exception):
    """A provider key could not be stored, sealed or opened. The message is fixed and never holds a key or the secret."""


def _aesgcm() -> AESGCM:
    secret = config.PROVIDER_KEY_SECRET
    if not isinstance(secret, str) or len(secret) < config.PROVIDER_KEY_SECRET_MIN_LENGTH:
        raise ProviderKeyError(_SECRET_MESSAGE) from None
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=HKDF_INFO).derive(secret.encode("utf-8"))
    return AESGCM(key)


def _seal(provider_id: str, plaintext: str) -> str:
    nonce = os.urandom(NONCE_BYTES)
    data = _aesgcm().encrypt(nonce, plaintext.encode("utf-8"), provider_id.encode("utf-8"))
    return KEY_TOKEN_PREFIX + base64.urlsafe_b64encode(nonce + data).decode("ascii")


def _open(provider_id: str, token: str) -> str:
    aesgcm = _aesgcm()
    try:
        if not isinstance(token, str) or not token.startswith(KEY_TOKEN_PREFIX):
            raise ValueError
        raw = base64.urlsafe_b64decode(token[len(KEY_TOKEN_PREFIX):].encode("ascii"))
        if len(raw) < NONCE_BYTES + GCM_TAG_BYTES + 1:
            raise ValueError
        return aesgcm.decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], provider_id.encode("utf-8")).decode("utf-8")
    except (ValueError, InvalidTag, binascii.Error, UnicodeError):
        raise ProviderKeyError("cannot decrypt provider key") from None


def set_provider_key(provider_id: str, plaintext: str) -> bool:
    """
    Encrypt a provider's API key and store it.

    Args:
        provider_id: Id of the provider (bound into the token).
        plaintext: The API key: non-empty, no whitespace or control characters.

    Returns:
        False if there is no such provider, else True.

    Raises:
        ProviderKeyError: The key is invalid or `PROVIDER_KEY_SECRET` is missing or too short.
    """
    if (not isinstance(plaintext, str) or not plaintext
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in plaintext)):
        raise ProviderKeyError("invalid provider key") from None
    try:
        plaintext.encode("utf-8")  # a lone surrogate cannot be encoded; its error text would quote part of the key
    except UnicodeEncodeError:
        raise ProviderKeyError("invalid provider key") from None
    return db.set_provider_key_token(provider_id, _seal(provider_id, plaintext))


def clear_provider_key(provider_id: str) -> bool:
    """Remove a provider's stored key. Returns False if there is no such provider."""
    return db.set_provider_key_token(provider_id, None)


def get_provider_key(provider_id: str) -> Optional[str]:
    """
    Return a provider's plaintext key, for the engine that calls the provider. Never send it to a client.

    Returns:
        The key, or None if the provider has none.

    Raises:
        ProviderKeyError: The stored token cannot be decrypted or the secret is missing or too short.
    """
    token = db.get_provider_key_token(provider_id)
    return None if token is None else _open(provider_id, token)


def check_provider_secret() -> None:
    """
    Startup check: every stored provider key must decrypt with the configured secret.

    With no stored key this returns without needing the secret.

    Raises:
        RuntimeError: Keys are stored but the secret is missing or too short, or some cannot be decrypted (wrong or
            changed secret). The message names the providers, never a token.
    """
    stored = db.get_provider_key_tokens()
    if not stored:
        return
    names = ", ".join(entry["name"] for entry in stored)
    try:
        _aesgcm()
    except ProviderKeyError:
        raise RuntimeError(f"{_SECRET_MESSAGE}; provider keys are stored for: {names}") from None
    failed = []
    for entry in stored:
        try:
            _open(entry["id"], entry["token"])
        except ProviderKeyError:
            failed.append(entry["name"])
    if failed:
        raise RuntimeError(
            f"cannot decrypt the stored keys of provider(s): {', '.join(failed)} (wrong or changed PROVIDER_KEY_SECRET)")
