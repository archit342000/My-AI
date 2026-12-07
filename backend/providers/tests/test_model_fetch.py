"""Parsing of provider model lists and the refresh merge rules (pure functions)."""
import pytest

from backend.providers.model_fetch import (FetchedModel, MODEL_ID_MAX_LENGTH, parse_anthropic_page, parse_openai_models,
                                           plan_refresh, valid_model_id)


def _row(model_id, window=None):
    return {"model_id": model_id, "context_window": window}


@pytest.mark.parametrize("field", ["context_window", "context_length", "max_model_len"])
def test_openai_window_fields_are_read(field):
    page = parse_openai_models({"data": [{"id": "m", field: 32000}]})
    assert page.models == [FetchedModel("m", 32000, {})] and page.dropped == 0 and page.has_more is False


def test_openai_first_qualifying_window_wins_and_bad_values_are_not_reported():
    assert parse_openai_models({"data": [{"id": "m", "context_window": "x", "context_length": 8, "max_model_len": 9}]}).models[0].context_window == 8
    assert parse_openai_models({"data": [{"id": "m", "context_window": 2**63 - 1}]}).models[0].context_window == 2**63 - 1
    for bad in ("128000", 0, -5, 1.5, True, 2**63, 10**20, None, [1]):
        assert parse_openai_models({"data": [{"id": "m", "context_window": bad}]}).models[0].context_window is None, bad
    assert parse_openai_models({"data": [{"id": "m"}]}).models[0].context_window is None


def test_openai_entries_without_a_usable_id_are_dropped_and_counted():
    body = {"data": [{"id": "ok"}, {}, {"id": 5}, {"id": "  "}, {"id": "x" * (MODEL_ID_MAX_LENGTH + 1)}, {"id": "a\nb"}, "text", {"id": " pad "}]}
    page = parse_openai_models(body)
    assert [m.model_id for m in page.models] == ["ok", "pad"] and page.dropped == 6


@pytest.mark.parametrize("body", [None, [], "x", {}, {"data": None}, {"data": {"id": "m"}}, {"other": []}])
def test_a_body_that_is_not_an_object_with_a_data_list_is_unreadable(body):
    for parser in (parse_openai_models, parse_anthropic_page):
        with pytest.raises(ValueError) as exc:
            parser(body)
        assert str(exc.value) == "unreadable" and exc.value.__cause__ is None


def test_anthropic_page_reads_window_capabilities_and_paging():
    page = parse_anthropic_page({"data": [
        {"id": "claude-a", "max_input_tokens": 200000, "capabilities": {"image_input": {"supported": True}, "thinking": {"supported": False}}},
        {"id": "claude-b", "max_input_tokens": 0, "capabilities": "reshaped"},
        {"id": "claude-c", "capabilities": {"image_input": {"supported": "yes"}, "thinking": {"supported": True}}},
        {"display_name": "no id"}], "has_more": True, "last_id": "claude-c"})
    assert page.models == [FetchedModel("claude-a", 200000, {"vision": True, "thinking": False}), FetchedModel("claude-b", None, {}),
                           FetchedModel("claude-c", None, {"thinking": True})]
    assert page.dropped == 1 and page.has_more is True and page.last_id == "claude-c"


def test_anthropic_has_more_needs_a_real_true_and_last_id_a_string():
    assert parse_anthropic_page({"data": [], "has_more": "true", "last_id": 5}).has_more is False
    assert parse_anthropic_page({"data": [], "has_more": True, "last_id": ""}).last_id is None


def test_valid_model_id_strips_and_limits():
    assert valid_model_id(" a/b ") == "a/b" and valid_model_id("x" * MODEL_ID_MAX_LENGTH) is not None
    assert valid_model_id("x" * (MODEL_ID_MAX_LENGTH + 1)) is None and valid_model_id(None) is None


def _never(_):
    return False


def test_new_ids_get_reported_values_and_flag_defaults():
    plan = plan_refresh([], [FetchedModel("a", 1000, {"vision": True}), FetchedModel("b")], False, _never)
    assert plan.to_add == [
        {"model_id": "a", "context_window": 1000, "enabled": False, "capabilities": {"tools": True, "vision": True, "thinking": False}},
        {"model_id": "b", "context_window": None, "enabled": False, "capabilities": {"tools": True, "vision": False, "thinking": False}}]
    assert plan_refresh([], [FetchedModel("a")], True, _never).to_add[0]["enabled"] is True


def test_a_null_window_is_filled_but_a_hand_set_one_never_changes():
    rows = [_row("null"), _row("set", 4096)]
    fetched = [FetchedModel("null", 8000), FetchedModel("set", 99999, {"vision": True})]
    plan = plan_refresh(rows, fetched, True, _never)
    assert plan.to_set_window == [("null", 8000)] and plan.to_add == [] and plan.unchanged == 1


def test_an_existing_row_with_no_reported_window_stays_unchanged_and_nothing_else_is_planned():
    plan = plan_refresh([_row("a")], [FetchedModel("a", None, {"thinking": True})], True, _never)
    assert (plan.to_add, plan.to_set_window, plan.unchanged) == ([], [], 1)


def test_ids_the_provider_no_longer_lists_are_reported_not_removed():
    plan = plan_refresh([_row("kept"), _row("hand-added")], [FetchedModel("kept")], False, _never)
    assert plan.missing == ["hand-added"] and plan.unchanged == 1


def test_conflicting_invalid_and_duplicate_ids_are_skipped_once():
    fetched = [FetchedModel("clash"), FetchedModel("dup"), FetchedModel("dup", 5), FetchedModel(""), FetchedModel("fine")]
    plan = plan_refresh([], fetched, False, lambda model_id: model_id == "clash")
    assert [r["model_id"] for r in plan.to_add] == ["dup", "fine"] and plan.skipped == 2
    assert plan.to_add[0]["context_window"] is None  # the first duplicate wins


def test_planning_the_result_again_changes_nothing():
    fetched = [FetchedModel("a", 10), FetchedModel("b"), FetchedModel("c", 30)]
    first = plan_refresh([_row("c")], fetched, False, _never)
    rows = [_row("c", 30)] + [_row(r["model_id"], r["context_window"]) for r in first.to_add]
    second = plan_refresh(rows, fetched, False, _never)
    assert second.to_add == [] and second.to_set_window == [] and second.unchanged == 3
