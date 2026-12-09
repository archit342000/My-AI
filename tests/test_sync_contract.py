"""The sync contract docs stay consistent: valid examples, v7 uuids, known error codes and real columns."""
import json
import re
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.database.uuid7 import is_uuid7

ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "docs" / "sync.md"
ENTITIES = ROOT / "docs" / "sync-entities.md"
DEVICE = ROOT / "docs" / "sync-device.md"
DOCS = (SYNC, ENTITIES, DEVICE)

_FENCE = re.compile(r"```json\n(.*?)```", re.S)
_UUID_SHAPE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")


def _json_blocks():
    for path in DOCS:
        for block in _FENCE.findall(path.read_text(encoding="utf-8")):
            yield path.name, block


def test_every_json_example_is_valid_json():
    blocks = list(_json_blocks())
    assert len(blocks) >= 5
    for name, block in blocks:
        json.loads(block)  # raises with the offending text on a broken example


def test_every_uuid_in_the_docs_is_a_uuid7():
    found = 0
    for path in DOCS:
        for value in _UUID_SHAPE.findall(path.read_text(encoding="utf-8")):
            assert is_uuid7(value), f"{path.name}: {value}"
            found += 1
    assert found >= 8


def _walk(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def test_error_codes_in_examples_are_in_the_error_table():
    text = SYNC.read_text(encoding="utf-8")
    errors = text.split("## Errors", 1)[1].split("## Limits", 1)[0]
    known = set(re.findall(r"\| `([a-z_]+)` \|", errors)) | set(re.findall(r"`([a-z_]+)`", errors.split("Per-block", 1)[1]))
    assert {"cursor_invalid", "push_id_reuse", "duplicate_message", "payload_too_large", "rate_limited"} <= known
    for name, block in _json_blocks():
        for key, value in _walk(json.loads(block)):
            if key in ("code", "reason") and isinstance(value, str):
                assert value in known or value in ("name_conflict", "entity_deleted"), f"{name}: {value}"
    device_codes = set(re.findall(r"\| `([a-z_]+)` \|", DEVICE.read_text(encoding="utf-8")))
    assert "signin_not_configured" in device_codes and "pairing_not_configured" not in device_codes
    assert "myai://pair" not in DEVICE.read_text(encoding="utf-8")


def test_amended_contract_points_are_documented():
    text = SYNC.read_text(encoding="utf-8")
    for needle in ('"deleted": true', "Delete wins", "cursor_invalid", "<seq>.<check>", "nonce", "chat_deleted"):
        assert needle in text, needle
    entities = ENTITIES.read_text(encoding="utf-8")
    for needle in ("`status`", "`model_engine`", "`incomplete`", "`device`"):
        assert needle in entities, needle


def test_signin_payload_example_matches_the_documented_token_format():
    block = next(b for n, b in _json_blocks() if n == DEVICE.name)
    payload = json.loads(block)
    assert payload["v"] == 1 and set(payload) == {"v", "base_url", "access", "device", "name"}
    assert re.fullmatch(r"mai_dev_[A-Za-z0-9_-]{43}", payload["device"]["token"])
    assert is_uuid7(payload["device"]["id"])


@pytest.fixture
def migrated_columns(tmp_path):
    path = str(tmp_path / "contract.db")
    with patch("backend.database.init_db.DB_PATH", path), patch("backend.database.db_layer.DB_PATH", path):
        from backend.database.init_db import init_db
        init_db()
    conn = sqlite3.connect(path)
    try:
        yield lambda table: {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def test_every_field_row_names_a_real_column(migrated_columns):
    text = ENTITIES.read_text(encoding="utf-8")
    checked = 0
    for section in re.split(r"\n### ", text)[1:]:
        heading = re.match(r"[a-z_]+ \(table `([a-z_]+)`\)", section)
        if not heading:
            continue
        columns = migrated_columns(heading.group(1))
        assert columns
        for row in re.findall(r"^\| `([a-z_]+)` \| .*? \| `([a-z_]+)`[^|]* \| ([^|]+) \|$", section, re.M):
            wire, column, sync = row
            assert column in columns, f"{heading.group(1)}.{column} (wire {wire}) is not a column"
            assert sync.split()[0] in ("LWW", "server", "imm"), f"{wire}: {sync}"
            checked += 1
    assert checked >= 60
