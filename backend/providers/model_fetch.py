"""
Pure parsing of provider model lists and the merge rules of a model refresh (no I/O, no database).

`parse_openai_models` and `parse_anthropic_page` read the already decoded JSON of `GET /models` (OpenAI-compatible) and
`GET /v1/models` (Anthropic) into `FetchedModel`s. A context window counts only when the provider reports a strict positive
integer (`context_window`, `context_length` or `max_model_len` for OpenAI-compatible servers, `max_input_tokens` for
Anthropic); anything else means "not reported" and the window stays unknown. Capabilities hold only the flags the provider
reported (a partial map).

`plan_refresh` decides what a refresh writes, so a refresh never destroys an admin's work: new ids are added, a stored
context window is filled only when it is null, existing capabilities and `enabled` are never touched and nothing is removed.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

MODEL_ID_MAX_LENGTH = 200
MAX_CONTEXT_WINDOW = 2**63 - 1  # the SQLite integer maximum
OPENAI_WINDOW_FIELDS = ("context_window", "context_length", "max_model_len")
DEFAULT_CAPABILITIES = {"tools": True, "vision": False, "thinking": False}  # for a flag the provider did not report
UNREADABLE = "unreadable"


@dataclass(frozen=True)
class FetchedModel:
    """One model the provider listed: `capabilities` holds only the reported flags, `context_window` None when not reported."""

    model_id: str
    context_window: Optional[int] = None
    capabilities: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedPage:
    """The models of one list response, the number of entries dropped (no usable id) and the paging fields."""

    models: List[FetchedModel]
    dropped: int = 0
    has_more: bool = False
    last_id: Optional[str] = None


@dataclass
class RefreshPlan:
    """What a refresh writes: rows to add, windows to fill, ids the provider no longer lists, counts."""

    to_add: List[dict] = field(default_factory=list)  # {model_id, context_window, capabilities, enabled}
    to_set_window: List[tuple] = field(default_factory=list)  # (model_id, window)
    missing: List[str] = field(default_factory=list)
    unchanged: int = 0
    skipped: int = 0


class _Envelope(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: list[Any]
    has_more: Any = None
    last_id: Any = None


def valid_model_id(value: Any) -> Optional[str]:
    """The stripped id when it is a non-empty string within the length limit without control characters, else None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > MODEL_ID_MAX_LENGTH or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    return value


def _window(value: Any) -> Optional[int]:
    """A reported window: a strict positive integer within the SQLite range (booleans, floats, strings and zero are not)."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_CONTEXT_WINDOW:
        return None
    return value


def _flag(source: Any, *path: str) -> Optional[bool]:
    """The boolean at `path` in nested dicts, None when absent, reshaped or not a boolean."""
    for key in path:
        if not isinstance(source, dict):
            return None
        source = source.get(key)
    return source if isinstance(source, bool) else None


def _envelope(body: Any) -> _Envelope:
    try:
        return _Envelope.model_validate(body)
    except ValidationError:
        raise ValueError(UNREADABLE) from None  # fixed text: a validation error would quote the input


def parse_openai_models(body: Any) -> ParsedPage:
    """Parse an OpenAI-compatible list `{"data": [{"id", ...}]}`; raises `ValueError("unreadable")` for any other shape."""
    models, dropped = [], 0
    for entry in _envelope(body).data:
        model_id = valid_model_id(entry.get("id")) if isinstance(entry, dict) else None
        if model_id is None:
            dropped += 1
            continue
        window = next((w for w in (_window(entry.get(name)) for name in OPENAI_WINDOW_FIELDS) if w is not None), None)
        models.append(FetchedModel(model_id, window))
    return ParsedPage(models, dropped)


def parse_anthropic_page(body: Any) -> ParsedPage:
    """Parse one page of the Anthropic Models API; raises `ValueError("unreadable")` for any other shape."""
    envelope = _envelope(body)
    models, dropped = [], 0
    for entry in envelope.data:
        model_id = valid_model_id(entry.get("id")) if isinstance(entry, dict) else None
        if model_id is None:
            dropped += 1
            continue
        caps = entry.get("capabilities")
        reported = {"vision": _flag(caps, "image_input", "supported"), "thinking": _flag(caps, "thinking", "supported")}
        models.append(FetchedModel(model_id, _window(entry.get("max_input_tokens")),
                                   {name: value for name, value in reported.items() if value is not None}))
    has_more = envelope.has_more is True
    last_id = envelope.last_id if isinstance(envelope.last_id, str) and envelope.last_id else None
    return ParsedPage(models, dropped, has_more, last_id)


def plan_refresh(existing_rows: List[dict], fetched: List[FetchedModel], enable_new: bool,
                 conflicts: Callable[[str], bool]) -> RefreshPlan:
    """
    The merge of a fetched list into a provider's stored rows.

    `existing_rows` are the provider's model dicts (`model_id`, `context_window`), `conflicts(id)` says whether a new id
    would share a routing id with another provider's model. Invalid ids and routing collisions are skipped and counted; a duplicate id is ignored (the first one wins, not counted).
    """
    stored = {row["model_id"]: row for row in existing_rows}
    plan, seen = RefreshPlan(), set()
    for model in fetched:
        model_id = valid_model_id(model.model_id)
        if model_id is None:
            plan.skipped += 1
            continue
        if model_id in seen:
            continue
        seen.add(model_id)
        row = stored.get(model_id)
        if row is None:
            if conflicts(model_id):
                plan.skipped += 1
                continue
            plan.to_add.append({"model_id": model_id, "context_window": model.context_window, "enabled": enable_new,
                                "capabilities": {**DEFAULT_CAPABILITIES, **model.capabilities}})
        elif row.get("context_window") is None and model.context_window is not None:
            plan.to_set_window.append((model_id, model.context_window))
        else:
            plan.unchanged += 1
    plan.missing = sorted(model_id for model_id in stored if model_id not in seen)
    return plan
