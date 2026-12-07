"""The fake Anthropic server used by the engine and pipeline tests."""
import json
import urllib.error
import urllib.request

from backend.providers.tests.fake_anthropic import FakeAnthropic, Reply, fixture


def _post(fake, body):
    request = urllib.request.Request(fake.base_url + "/v1/messages", data=json.dumps(body).encode(),
                                     headers={"x-api-key": "k", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_defaults_record_requests_and_serve_both_shapes():
    with FakeAnthropic() as fake:
        status, text = _post(fake, {"stream": False})
        assert status == 200 and json.loads(text)["content"][0]["text"] == "Hello"
        status, text = _post(fake, {"stream": True})
        assert "event: message_stop" in text and "Hello" in text
        assert [r["path"] for r in fake.requests] == ["/v1/messages"] * 2
        assert fake.requests[0]["headers"]["x-api-key"] == "k" and fake.requests[1]["body"]["stream"] is True


def test_queued_replies_are_served_in_order_and_the_last_repeats():
    with FakeAnthropic() as fake:
        fake.enqueue(Reply(status=529, json={"type": "error", "error": {"type": "overloaded_error"}}), Reply(json={"ok": 1}))
        assert _post(fake, {})[0] == 529
        assert _post(fake, {})[0] == 200
        assert _post(fake, {})[0] == 200


def test_a_stream_can_be_given_as_events_and_cut_short():
    events = [{"type": "message_start", "message": {}}, {"type": "ping"}, {"type": "message_stop"}]
    with FakeAnthropic() as fake:
        fake.enqueue(Reply(sse=events, cut=2))
        _, text = _post(fake, {"stream": True})
        assert "message_start" in text and "ping" in text and "message_stop" not in text


def test_fixture_returns_the_wire_text():
    assert fixture("text_only").startswith("event: message_start")
