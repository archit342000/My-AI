"""The fake OpenAI server used by the engine and pipeline tests."""
import json
import urllib.error
import urllib.request

from backend.providers.tests.fake_openai import FakeOpenAI, Reply


def _post(fake, body, key="k"):
    request = urllib.request.Request(fake.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_defaults_records_requests_and_serves_both_shapes():
    with FakeOpenAI() as fake:
        status, text = _post(fake, {"stream": False})
        assert status == 200 and json.loads(text)["choices"][0]["message"]["content"] == "Hello"
        status, text = _post(fake, {"stream": True})
        assert text.count("data: ") == 5 and text.rstrip().endswith("data: [DONE]")
        assert [r["path"] for r in fake.requests] == ["/v1/chat/completions"] * 2
        assert fake.requests[0]["headers"]["authorization"] == "Bearer k" and fake.requests[1]["body"]["stream"] is True


def test_queued_replies_are_served_in_order_and_the_last_repeats():
    with FakeOpenAI() as fake:
        fake.enqueue(Reply(status=429, json={"error": {"code": "rate_limit_exceeded"}}), Reply(json={"ok": 1}))
        assert _post(fake, {})[0] == 429
        assert _post(fake, {})[0] == 200
        assert _post(fake, {})[0] == 200
