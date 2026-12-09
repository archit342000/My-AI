import json
from unittest.mock import patch

import pytest

from backend.user_data import public


@pytest.fixture
def events():
    with patch("backend.user_data.public.log_event") as log:
        yield log


def row(**kw):
    base = {"uuid": "u1", "name": "Tools", "url": "https://h/sse", "command": None, "args": "[]", "enabled": 1}
    base.update(kw)
    return base


def test_a_clean_row_reads_as_stored(events):
    assert public.public_mcp(row(command="node", args='["a.js"]')) == {
        "uuid": "u1", "name": "Tools", "url": "https://h/sse", "command": "node", "args": ["a.js"], "enabled": True}
    events.assert_not_called()


def test_disabled_and_null_forms(events):
    out = public.public_mcp(row(url=None, command="node", args=None, enabled=0))
    assert out["args"] == [] and out["enabled"] is False and out["url"] is None


@pytest.mark.parametrize("args", ['["-y --token", "zq-SECRET-91"]', '["--password", "zq correct horse zq-SECRET-92"]', "[1]",
                                  '[{"token": "zq-SECRET-93"}]', '"--token zq-SECRET-94"', "{", "5", '{"a": 1}'])
def test_poisoned_args_read_as_empty(args, events):
    assert public.public_mcp(row(args=args))["args"] == []
    logged = json.dumps(events.call_args_list)
    assert "zq-SECRET" not in logged


def test_args_that_are_not_text_read_as_empty(events):
    assert public.public_mcp(row(args=5))["args"] == []


def test_a_credential_split_across_command_and_args_empties_both(events):
    out = public.public_mcp(row(command="npx srv --token", args='["zq-SECRET-95"]'))
    assert out["command"] is None and out["args"] == []
    assert "zq-SECRET" not in json.dumps(events.call_args_list)


def test_a_long_name_reads_empty_and_disabled(events):
    out = public.public_mcp(row(name="n" * 300))
    assert out["name"] == "" and out["enabled"] is False


@pytest.mark.parametrize("url", ["https://u:p@h/", "https://h/?key=x", "https://h/?a=1;token=x", "http://[::1", "ftp://h/", 5])
def test_poisoned_urls_read_as_null(url, events):
    assert public.public_mcp(row(url=url))["url"] is None


def test_a_number_as_command_reads_null(events):
    assert public.public_mcp(row(command=5))["command"] is None


def test_enabled_must_be_zero_or_one(events):
    assert public.public_mcp(row(enabled="1"))["enabled"] is False
    assert public.public_mcp(row(enabled=2))["enabled"] is False
    assert public.public_mcp(row(enabled=None))["enabled"] is False


def test_public_mcp_is_idempotent_and_never_raises(events):
    first = public.public_mcp(row(url="https://u:p@h/", args='["--token"]', name=""))
    again = public.public_mcp({**first, "args": json.dumps(first["args"]), "enabled": int(first["enabled"])})
    assert first == again
    assert public.public_mcp({}) == {"uuid": None, "name": "", "url": None, "command": None, "args": [], "enabled": False}


def test_blanking_is_logged_with_the_row_uuid_and_a_reason_only(events):
    public.public_mcp(row(url="https://h/?token=zq-SECRET-1"))
    events.assert_called_once_with("user_data_sanitized_error", {"table": "mcp_servers", "ref": "u1", "reason": "url"})


def test_clean_settings(events):
    assert public.public_setting("theme", '{"a": [1, null]}') == (True, {"a": [1, None]})
    assert public.public_setting("x", "null") == (True, None)
    events.assert_not_called()


@pytest.mark.parametrize("key,text", [
    ("password", '"x"'), ("theme", "{"), ("theme", None), ("theme", '{"a": {"password": "zq-SECRET-96"}}'),
    ("theme", '{"servers": [{"password": "zq-SECRET-96"}]}'), ("theme", json.dumps({"a": [[[[[[[[[1]]]]]]]]]})),
    ("theme", "[" * 5000 + "]" * 5000), ("Bad Key", "1"),
])
def test_poisoned_settings_read_as_blank(key, text, events):
    assert public.public_setting(key, text) == (False, None)
    logged = json.dumps(events.call_args_list)
    assert "zq-SECRET" not in logged and "Bad Key" not in logged


def test_a_blanked_setting_logs_no_key(events):
    public.public_setting("my.password", '"x"')
    events.assert_called_once_with("user_data_sanitized_error", {"table": "user_settings", "ref": None, "reason": "key"})
