"""
Last-writer-wins merge of device-sent fields (`docs/sync.md`, "Last-writer-wins"): pure functions that do no database access.

A field is sent as `{v, at}` (the device's clock, epoch milliseconds). The server keeps the time it accepted each field in the
row's `field_ts` JSON and takes a new value only when the clamped `at` is strictly greater, so a tie keeps the server value.
"""
from typing import Any, Dict, Mapping, Tuple


def merge_fields(stored_ts: Mapping[str, int], incoming: Mapping[str, Tuple[Any, int]], now_ms: int,
                 skew_ms: int) -> Dict[str, Tuple[Any, int]]:
    """
    Pick the incoming fields that beat the stored per-field times.

    Args:
        stored_ts: Column name to the accepted time (a column without a stamp counts as 0).
        incoming: Column name to `(value, at)`.
        now_ms: Server time; `at` is clamped to `now_ms + skew_ms`, so a device clock in the future cannot freeze a field.
        skew_ms: How far ahead of server time a device's `at` is believed.

    Returns:
        Column name to `(value, clamped at)` for each accepted field. The clamped time is what the caller stores.
    """
    ceiling = now_ms + skew_ms
    accepted: Dict[str, Tuple[Any, int]] = {}
    for column, (value, at) in incoming.items():
        clamped = min(at, ceiling)
        if clamped > int(stored_ts.get(column) or 0):
            accepted[column] = (value, clamped)
    return accepted
