import subprocess
import sys
from unittest.mock import patch

import pytest

from backend.user_data import validators as v


def reason(fn, *args):
    with pytest.raises(v.UserDataError) as e:
        fn(*args)
    return e.value.reason


@pytest.mark.parametrize("key", ["theme", "a", "ui.color-scheme_2", "a" * 64])
def test_good_setting_keys(key):
    assert v.validate_setting_key(key) == key


@pytest.mark.parametrize("key,why", [("", "invalid"), ("Theme", "invalid"), ("1a", "invalid"), ("a" * 65, "invalid"),
                                     ("a b", "invalid"), (5, "invalid"), (None, "invalid"), ("password", "credential"),
                                     ("api_key", "credential"), ("my.token", "credential")])
def test_bad_setting_keys(key, why):
    assert reason(v.validate_setting_key, key) == why


def test_setting_value_is_canonical_json_text():
    assert v.validate_setting_value({"b": 1, "a": [True, None, "é"]}) == '{"a": [true, null, "é"], "b": 1}'
    assert v.validate_setting_value(None) == "null"


def test_setting_value_size_limit_is_in_utf8_bytes():
    with patch("backend.config.USER_SETTING_VALUE_MAX_BYTES", 10):
        assert v.validate_setting_value("a" * 8) == '"aaaaaaaa"'  # 10 bytes with the quotes
        assert reason(v.validate_setting_value, "a" * 9) == "too_large"
        assert reason(v.validate_setting_value, "é" * 5) == "too_large"  # 12 bytes


def _nest(depth, leaf=1):
    value = leaf
    for _ in range(depth):
        value = {"a": value}
    return value


def test_setting_value_depth_limit():
    assert v.validate_setting_value(_nest(8))
    assert reason(v.validate_setting_value, _nest(9)) == "invalid"
    assert reason(v.validate_setting_value, _nest(5000)) == "invalid"  # no recursion error
    lists = 1
    for _ in range(5000):
        lists = [lists]
    assert reason(v.validate_setting_value, lists) == "invalid"


@pytest.mark.parametrize("value", [{"a": {"password": 1}}, {"servers": [{"password": "x"}]}, [{"Authorization": "x"}], {"api_key": 1}])
def test_credential_keys_inside_a_value_are_refused(value):
    assert reason(v.validate_setting_value, value) == "credential"


def test_a_credential_word_in_a_string_value_is_accepted():
    assert v.validate_setting_value({"note": "my password is on the fridge"})


@pytest.mark.parametrize("value", [float("nan"), {1: "x"}, {"a": object()}, "\ud800"])
def test_values_that_are_not_json_are_invalid(value):
    assert reason(v.validate_setting_value, value) == "invalid"


def test_mcp_name():
    assert v.validate_mcp_field("name", "  Tools ") == "Tools"
    assert v.validate_mcp_field("name", "a" * 100)
    assert reason(v.validate_mcp_field, "name", "a" * 101) == "too_large"
    assert reason(v.validate_mcp_field, "name", "   ") == "invalid"
    assert reason(v.validate_mcp_field, "name", 5) == "invalid"


def test_mcp_url():
    assert v.validate_mcp_field("url", None) is None
    assert v.validate_mcp_field("url", "  ") is None
    assert v.validate_mcp_field("url", "https://h/sse?lang=en") == "https://h/sse?lang=en"
    assert v.validate_mcp_field("url", "HTTP://h/") == "HTTP://h/"
    for bad in ("ftp://h/", "javascript:alert(1)", "http://[::1", "https://", "h/sse", 5):
        assert reason(v.validate_mcp_field, "url", bad) == "invalid", bad
    for bad in ("https://u:p@h/", "https://h/?api_key=x", "https://h/?token=x", "https://h/?key=x", "https://h/?sig=x",
                "https://h/#access_token=x", "https://h/?a=1;token=x", "https://h/?%61pi_key=x", "https://h/?API_KEY=x"):
        assert reason(v.validate_mcp_field, "url", bad) == "credential", bad
    ok = "https://h/" + "a" * (2048 - len("https://h/"))
    assert v.validate_mcp_field("url", ok) == ok
    assert reason(v.validate_mcp_field, "url", ok + "a") == "too_large"


def test_mcp_command():
    assert v.validate_mcp_field("command", None) is None
    assert v.validate_mcp_field("command", "/usr/bin/node") == "/usr/bin/node"
    assert reason(v.validate_mcp_field, "command", "npx srv --api-key=abc") == "credential"
    assert reason(v.validate_mcp_field, "command", "npx srv --token x") == "credential"
    assert reason(v.validate_mcp_field, "command", 7) == "invalid"
    assert v.validate_mcp_field("command", "a" * 1024)
    assert reason(v.validate_mcp_field, "command", "a" * 1025) == "too_large"


def test_mcp_args():
    assert v.validate_mcp_field("args", []) == "[]"
    assert v.validate_mcp_field("args", ["-y", "@scope/pkg"]) == '["-y", "@scope/pkg"]'
    assert v.validate_mcp_field("args", ["a"] * 50)
    assert reason(v.validate_mcp_field, "args", ["a"] * 51) == "too_large"
    assert v.validate_mcp_field("args", ["a" * 1024])
    assert reason(v.validate_mcp_field, "args", ["a" * 1025]) == "too_large"
    assert reason(v.validate_mcp_field, "args", "x") == "invalid"
    assert reason(v.validate_mcp_field, "args", [1]) == "invalid"
    for bad in (["--api-key=abc"], ["--token abc"], ["-y --api-key=abc"], ['"--token"'], ["Authorization: Bearer x"], ["TOKEN=abc"]):
        assert reason(v.validate_mcp_field, "args", bad) == "credential", bad


def test_mcp_enabled_is_a_bool():
    assert v.validate_mcp_field("enabled", True) == 1 and v.validate_mcp_field("enabled", False) == 0
    assert reason(v.validate_mcp_field, "enabled", 1) == "invalid"
    assert reason(v.validate_mcp_field, "enabled", "true") == "invalid"


def test_unknown_and_credential_field_names_have_distinct_reasons():
    for name in ("env", "headers", "api_key", "token"):
        assert reason(v.validate_mcp_field, name, "x") == "credential", name
    for name in ("foo", "uuid", "rev"):
        assert reason(v.validate_mcp_field, name, "x") == "unknown_field", name


def test_mcp_row_rules():
    assert reason(v.validate_mcp_row, {"name": "", "url": "https://h/"}, False) == "invalid"
    assert reason(v.validate_mcp_row, {"name": "n", "url": None, "command": None}, False) == "invalid"
    v.validate_mcp_row({"name": "n", "url": "https://h/", "command": None}, True)
    v.validate_mcp_row({"name": "n", "url": None, "command": "node", "args": "[]"}, True)
    v.validate_mcp_row({"name": "n", "url": "https://h/", "command": "node"}, True)  # both allowed


def test_mcp_row_stream_rule_runs_only_when_asked_and_across_command_and_args():
    row = {"name": "n", "url": None, "command": "npx srv --token", "args": '["zq-SECRET-95"]'}
    assert reason(v.validate_mcp_row, row, True) == "credential"
    v.validate_mcp_row(row, False)  # a stored row that predates the rules still takes an unrelated edit


def test_stored_args():
    assert v.stored_args({}) == [] and v.stored_args({"args": ""}) == [] and v.stored_args({"args": '["a"]'}) == ["a"]
    with pytest.raises(v.UserDataError):
        v.stored_args({"args": "{"})


@pytest.mark.parametrize("first,second", [("backend.user_data.validators", "backend.database"), ("backend.sync.lww", "backend.database"),
                                          ("backend.user_data.public", "backend.database")])
def test_imports_have_no_cycle(first, second):
    code = f"import {first}; import {second}"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_strings_that_do_not_encode_are_invalid_on_every_text_field():
    for name, value in (("name", "\ud800"), ("url", "https://h/\ud800"), ("command", "x\udfff"), ("args", ["ok", "\ud800"])):
        assert reason(v.validate_mcp_field, name, value) == "invalid", name


def test_stored_args_that_are_damaged_raise_user_data_error():
    for raw in ("{", "5", '{"a": 1}', "[1]", '"--token x"', "[" * 5000):
        assert reason(v.stored_args, {"args": raw}) == "invalid", raw
