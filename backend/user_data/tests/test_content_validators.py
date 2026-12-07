import os
import subprocess
import sys
from unittest.mock import patch

import pytest

from backend.user_data import content_validators as cv
from backend.user_data.validators import UserDataError


def reason(fn, *args):
    with pytest.raises(UserDataError) as e:
        fn(*args)
    return e.value.reason


@pytest.mark.parametrize("raw,expected", [("  a b ", "a-b"), ("a/b", "ab"), ("plain", "plain"), ("x  y", "x--y"), (" /", ""), ("", ""),
                                          (" a b/c d ", "a-bc-d")])
def test_normalize_skill_name_is_the_webs_stored_form(raw, expected):
    assert cv.normalize_skill_name(raw) == expected


def test_skill_name_must_already_be_normalised():
    assert cv.validate_skill_field("name", "code-review") == "code-review"
    assert reason(cv.validate_skill_field, "name", "my skill") == "invalid"
    assert reason(cv.validate_skill_field, "name", "a/b") == "invalid"
    assert reason(cv.validate_skill_field, "name", " padded") == "invalid"
    assert reason(cv.validate_skill_field, "name", "") == "invalid"
    assert reason(cv.validate_skill_field, "name", "/") == "invalid"


def test_skill_text_fields():
    assert cv.validate_skill_field("description", "d") == "d"
    assert reason(cv.validate_skill_field, "description", "  ") == "invalid"
    assert cv.validate_skill_field("instructions", "") == ""
    assert reason(cv.validate_skill_field, "bundle", "x") == "unknown_field"


def test_name_limit_counts_characters_and_text_limit_counts_bytes():
    with patch("backend.config.USER_CONTENT_NAME_MAX_CHARS", 5), patch("backend.config.USER_CONTENT_TEXT_MAX_BYTES", 4):
        assert cv.validate_persona_field("name", "é" * 5) == "é" * 5
        assert reason(cv.validate_persona_field, "name", "é" * 6) == "too_large"
        assert reason(cv.validate_memory_field, "tag", "abcdef") == "too_large"
        assert cv.validate_memory_field("content", "abcd") == "abcd"
        assert reason(cv.validate_memory_field, "content", "ab€") == "too_large"  # 5 bytes, 3 characters
        assert reason(cv.validate_skill_field, "instructions", "abcde") == "too_large"


def test_a_lone_surrogate_is_invalid():
    assert reason(cv.validate_memory_field, "content", "\ud800") == "invalid"
    assert reason(cv.validate_persona_field, "name", "\ud800") == "invalid"


@pytest.mark.parametrize("value", [1, None, ["a"], {}, 1.5, True])
def test_wrong_types_are_invalid(value):
    assert reason(cv.validate_persona_field, "content", value) == "invalid"
    assert reason(cv.validate_memory_field, "tag", value) == "invalid"
    assert reason(cv.validate_skill_field, "description", value) == "invalid"


def test_persona_flags():
    for name in cv.PERSONA_FLAGS:
        assert [cv.validate_persona_field(name, v) for v in (True, 1, False, 0)] == [1, 1, 0, 0]
        for bad in (2, "1", None, 1.0, -1, "true"):
            assert reason(cv.validate_persona_field, name, bad) == "invalid"
    assert reason(cv.validate_persona_field, "unknown", 1) == "unknown_field"
    assert reason(cv.validate_persona_field, "content", " ") == "invalid"


def test_memory_fields():
    assert cv.validate_memory_field("tag", "food") == "food"
    assert reason(cv.validate_memory_field, "tag", " ") == "invalid"
    assert reason(cv.validate_memory_field, "content", "") == "invalid"
    assert reason(cv.validate_memory_field, "x", "y") == "unknown_field"


def test_field_lists_match_the_required_sets():
    assert set(cv.SKILL_REQUIRED) <= set(cv.SKILL_FIELDS)
    assert set(cv.PERSONA_REQUIRED) <= set(cv.PERSONA_FIELDS)
    assert set(cv.MEMORY_REQUIRED) <= set(cv.MEMORY_FIELDS)


def test_the_module_imports_without_the_database():
    code = ("import sys; import backend.user_data.content_validators; assert 'backend.database' not in sys.modules; "
            "import backend.database")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "."})
    assert out.returncode == 0, out.stderr


def test_importing_config_does_not_load_the_models_package_or_the_database_until_the_embedding_model_is_read():
    code = ("import sys; from backend import config; "
            "assert 'backend.models' not in sys.modules and 'backend.database' not in sys.modules; "
            "assert isinstance(config.EMBEDDING_MODEL, str) and config.EMBEDDING_MODEL; "
            "assert 'EMBEDDING_MODEL' in vars(config)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "."})
    assert out.returncode == 0, out.stderr
