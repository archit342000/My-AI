from backend.database.tests.legacy_schema import LEGACY_SCHEMA


def test_captured_schema_is_the_previous_one():
    by_name = {name: sql for _kind, name, sql in LEGACY_SCHEMA}
    assert "UNIQUE(user_id, name)" in by_name["skills"]
    assert {"trg_skills_unowned_name", "trg_skills_unowned_name_update", "idx_messages_chat_id"} <= set(by_name)
    assert not any("uuid" in sql for sql in by_name.values())
    assert {kind for kind, _n, _s in LEGACY_SCHEMA} == {"table", "index", "trigger"}
