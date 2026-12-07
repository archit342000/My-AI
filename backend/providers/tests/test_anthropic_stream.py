"""Anthropic event stream and message translation: recorded fixtures, usage, tool indexes, thinking blocks and stop reasons."""
import json
from pathlib import Path

import pytest

from backend.error_handling import ProviderError
from backend.providers.anthropic_stream import StreamTranslator, finish_reason, to_openai_usage, translate_message, unreadable_error

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic_stream"


def _data_lines(text):
    return [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]


def _run(text, name="Claude", model="claude-sonnet-5"):
    translator = StreamTranslator(name, model)
    lines = []
    try:
        for data in _data_lines(text):
            lines += translator.feed(data)
    except ProviderError as error:
        return translator, lines, error
    return translator, lines, None


def _deltas(lines):
    return [json.loads(line[6:])["choices"][0] for line in lines if line != "data: [DONE]"]


STREAM_CASES = sorted(p.name[: -len(".sse")] for p in FIXTURES.glob("*.sse"))


def test_the_fixture_directory_is_not_empty():
    assert len(STREAM_CASES) >= 15


@pytest.mark.parametrize("case", STREAM_CASES)
def test_each_recorded_stream_matches_its_expected_lines(case):
    expected = json.loads((FIXTURES / f"{case}.expected.json").read_text())
    translator, lines, error = _run((FIXTURES / f"{case}.sse").read_text())
    assert lines == expected["lines"]
    if "raises" in expected:
        if error is None:  # a stream that just ends: the target raises the interrupted error
            assert translator.message_stopped is False and "interrupted" in expected["raises"]["message"]
        else:
            assert {"message": error.message, "retryable": error.retryable, "detail": error.detail} == expected["raises"]
    else:
        assert error is None and translator.message_stopped is True
        assert translator.usage == expected["usage"]
        assert lines[-1] == "data: [DONE]"


@pytest.mark.parametrize("case", sorted(p.name[: -len(".message.json")] for p in FIXTURES.glob("*.message.json")))
def test_each_blocking_message_matches_its_expected_completion(case):
    body = json.loads((FIXTURES / f"{case}.message.json").read_text())
    expected = json.loads((FIXTURES / f"{case}.completion.json").read_text())
    try:
        assert translate_message(body, "Claude", "claude-sonnet-5") == expected
    except ProviderError as error:
        assert {"message": error.message, "retryable": error.retryable, "detail": error.detail} == expected["raises"]


def test_every_line_but_the_last_parses_as_a_chunk_and_usage_is_never_a_chunk():
    _, lines, _ = _run((FIXTURES / "usage_cache.sse").read_text())
    for line in lines[:-1]:
        assert "usage" not in json.loads(line[6:]) and json.loads(line[6:])["object"] == "chat.completion.chunk"
    assert lines[-1] == "data: [DONE]"


def test_text_and_reasoning_deltas_use_the_openai_keys():
    _, lines, _ = _run((FIXTURES / "thinking_text.sse").read_text())
    deltas = [c["delta"] for c in _deltas(lines)]
    assert [d["reasoning_content"] for d in deltas if "reasoning_content" in d] == ["Let me ", "think."]
    assert [d["content"] for d in deltas if "content" in d] == ["Answer."]


def test_the_signed_block_is_one_chunk_with_the_accumulated_thinking_and_signature():
    _, lines, _ = _run((FIXTURES / "thinking_text.sse").read_text())
    blocks = [c["delta"]["anthropic_thinking"] for c in _deltas(lines) if "anthropic_thinking" in c["delta"]]
    assert blocks == [[{"type": "thinking", "thinking": "Let me think.", "signature": "sigAAA=="}]]


def test_a_redacted_block_is_emitted_with_its_data_at_its_stop():
    _, lines, _ = _run((FIXTURES / "redacted_thinking.sse").read_text())
    blocks = [c["delta"]["anthropic_thinking"] for c in _deltas(lines) if "anthropic_thinking" in c["delta"]]
    assert blocks == [[{"type": "redacted_thinking", "data": "ENCRYPTED=="}]]


def test_omitted_thinking_keeps_the_signature_with_empty_text():
    _, lines, _ = _run((FIXTURES / "thinking_omitted.sse").read_text())
    blocks = [c["delta"]["anthropic_thinking"] for c in _deltas(lines) if "anthropic_thinking" in c["delta"]]
    assert blocks == [[{"type": "thinking", "thinking": "", "signature": "sigOMIT=="}]]


def test_parallel_tools_use_their_own_counter_not_the_anthropic_block_index():
    _, lines, _ = _run((FIXTURES / "parallel_tool_use.sse").read_text())
    calls = [tc for c in _deltas(lines) for tc in c["delta"].get("tool_calls", [])]
    assert [(tc["index"], tc.get("id"), tc["function"].get("name")) for tc in calls if "id" in tc] == [(0, "toolu_A", "get_weather"), (1, "toolu_B", "get_time")]
    assert "".join(tc["function"]["arguments"] for tc in calls if tc["index"] == 1) == '{"tz":"UTC"}'


def test_a_tool_start_chunk_has_an_empty_arguments_string_and_function_type():
    _, lines, _ = _run((FIXTURES / "tool_use.sse").read_text())
    start = _deltas(lines)[0]["delta"]["tool_calls"][0]
    assert start == {"index": 0, "id": "toolu_01", "type": "function", "function": {"name": "get_weather", "arguments": ""}}


def test_a_tool_without_input_gets_an_empty_object_as_arguments():
    _, lines, _ = _run((FIXTURES / "tool_use_no_args.sse").read_text())
    args = [tc["function"]["arguments"] for c in _deltas(lines) for tc in c["delta"].get("tool_calls", [])]
    assert args == ["", "{}"]


def test_the_finish_chunk_comes_last_before_done_and_only_after_the_stop_reason_is_checked():
    _, lines, _ = _run((FIXTURES / "tool_use.sse").read_text())
    assert _deltas(lines)[-1] == {"index": 0, "delta": {}, "finish_reason": "tool_calls"}
    _, lines, error = _run((FIXTURES / "refusal.sse").read_text())
    assert lines == [] and error is not None  # no finish_reason chunk was emitted for a refused turn


def test_usage_merges_events_and_a_later_event_without_a_field_keeps_it():
    translator = StreamTranslator("Claude", "m")
    translator.feed(json.dumps({"type": "message_start", "message": {"usage": {"input_tokens": 7, "cache_read_input_tokens": 3}}}))
    translator.feed(json.dumps({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}}))
    translator.feed(json.dumps({"type": "message_delta", "delta": {}, "usage": {"output_tokens": 9}}))
    assert translator.usage == {"prompt_tokens": 10, "completion_tokens": 9, "total_tokens": 19, "prompt_n": 10, "predicted_n": 9,
                                "cache_read_input_tokens": 3}


def test_to_openai_usage_sums_cache_fields_into_the_prompt_and_handles_empty():
    assert to_openai_usage({"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 4, "output_tokens": 5}) == {
        "prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12, "prompt_n": 7, "predicted_n": 5,
        "cache_read_input_tokens": 4, "cache_creation_input_tokens": 2}
    assert to_openai_usage({})["total_tokens"] == 0


def test_unknown_events_blocks_and_deltas_are_ignored():
    translator, lines, error = _run((FIXTURES / "unknown_events.sse").read_text())
    assert error is None and [c["delta"].get("content") for c in _deltas(lines) if "content" in c["delta"]] == ["Hi"]


@pytest.mark.parametrize("reason,expected", [("end_turn", "stop"), ("stop_sequence", "stop"), ("tool_use", "tool_calls"), ("max_tokens", "length")])
def test_finish_reason_table(reason, expected):
    assert finish_reason("Claude", reason, False) == expected


@pytest.mark.parametrize("reason", ["refusal", "model_context_window_exceeded", "pause_turn", "something_new", None])
def test_finish_reason_raises_for_everything_else_without_retry(reason):
    with pytest.raises(ProviderError) as info:
        finish_reason("Claude", reason, False)
    assert info.value.retryable is False and info.value.message.startswith("Claude")


def test_max_tokens_after_a_tool_started_raises_and_without_a_tool_means_length():
    with pytest.raises(ProviderError, match="cut off before the tool call finished"):
        finish_reason("Claude", "max_tokens", True)
    assert finish_reason("Claude", "max_tokens", False) == "length"


def test_the_stop_reason_value_goes_to_the_detail_only():
    with pytest.raises(ProviderError) as info:
        finish_reason("Claude", "pause_turn", False)
    assert "pause_turn" not in info.value.message and info.value.detail == "stop_reason=pause_turn"


def test_an_error_event_raises_the_mapped_error_with_no_status():
    event = {"type": "error", "error": {"type": "overloaded_error", "message": "SECRET upstream text"}}
    with pytest.raises(ProviderError) as info:
        StreamTranslator("Claude", "m").feed(json.dumps(event))
    assert info.value.retryable is True and "SECRET" not in info.value.message + info.value.detail


@pytest.mark.parametrize("data", ["{not json", json.dumps([1]), json.dumps({"type": "content_block_delta", "index": "x"})])
def test_an_unreadable_event_raises_the_retryable_error_with_only_a_class_name(data):
    with pytest.raises(ProviderError) as info:
        StreamTranslator("Claude", "m").feed(data)
    assert info.value.message == "Claude sent a response that could not be read." and info.value.retryable is True
    assert "not json" not in info.value.detail


def test_unreadable_error_without_a_cause():
    assert unreadable_error("Claude").detail == "unreadable"


def test_the_input_events_are_not_modified():
    event = {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}
    copy = json.loads(json.dumps(event))
    StreamTranslator("Claude", "m").feed(json.dumps(event))
    assert event == copy


def test_the_message_id_and_model_appear_in_every_chunk():
    _, lines, _ = _run((FIXTURES / "text_only.sse").read_text(), model="claude-x")
    for c in lines[:-1]:
        data = json.loads(c[6:])
        assert data["id"] == "msg_01" and data["model"] == "claude-x"


def test_a_message_body_with_text_thinking_and_a_tool_call():
    body = json.loads((FIXTURES / "thinking_tool_use.message.json").read_text())
    message = translate_message(body, "Claude", "m")["choices"][0]["message"]
    assert message["content"] == "Calling." and message["reasoning_content"] == "hmm"
    assert message["tool_calls"][0]["function"] == {"name": "get_weather", "arguments": '{"city": "Oslo"}'}
    assert message["anthropic_thinking"] == [{"type": "thinking", "thinking": "hmm", "signature": "sigB=="}]


def test_a_blocking_body_without_tools_or_thinking_omits_those_keys():
    body = json.loads((FIXTURES / "text.message.json").read_text())
    message = translate_message(body, "Claude", "m")["choices"][0]["message"]
    assert set(message) == {"role", "content"}


def test_a_blocking_error_body_raises_and_a_malformed_body_is_unreadable():
    with pytest.raises(ProviderError, match="unavailable right now"):
        translate_message({"type": "error", "error": {"type": "api_error"}}, "Claude", "m")
    with pytest.raises(ProviderError, match="could not be read"):
        translate_message({"content": "not a list"}, "Claude", "m")


def test_the_blocking_body_is_not_modified():
    body = json.loads((FIXTURES / "thinking_tool_use.message.json").read_text())
    copy = json.loads(json.dumps(body))
    translate_message(body, "Claude", "m")
    assert body == copy

