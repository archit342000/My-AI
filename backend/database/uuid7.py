"""UUIDv7 helpers: the sync identity of a row (see `docs/sync.md`, Identity)."""
import os
import re
import time
import uuid
from typing import Optional

_UUID7_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def new_uuid7(ts_seconds: Optional[float] = None) -> str:
    """
    Make a lowercase hyphenated RFC 9562 UUIDv7.

    Args:
        ts_seconds: Unix time in seconds (millisecond precision is used); defaults to now.

    Returns:
        The UUID string: 48-bit millisecond timestamp, version 7, 74 random bits, variant 10.
    """
    ms = int((time.time() if ts_seconds is None else ts_seconds) * 1000)
    ms = max(0, min(ms, (1 << 48) - 1))
    rand = int.from_bytes(os.urandom(10), "big")
    rand_a = (rand >> 62) & 0xFFF   # 12 bits
    rand_b = rand & ((1 << 62) - 1)  # 62 bits
    value = (ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return str(uuid.UUID(int=value))


def is_uuid7(value: object) -> bool:
    """Return True when `value` is a lowercase hyphenated UUIDv7 string (version nibble 7, variant 8-b)."""
    return isinstance(value, str) and _UUID7_RE.fullmatch(value) is not None

