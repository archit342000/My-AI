"""The fake model-list server: queued replies, recording, blocking replies."""
import threading

import httpx

from backend.providers.tests.fake_models_server import FakeModelsServer, Reply


def test_default_and_queued_replies_are_served_and_recorded():
    with FakeModelsServer() as fake:
        assert httpx.get(fake.base_url + "/models").json() == {"data": []}
        fake.enqueue(Reply(json={"data": [{"id": "a"}]}), Reply(status=401, json={"error": {}}))
        assert httpx.get(fake.root + "/v1/models?limit=1", headers={"X-Api-Key": "k"}).json() == {"data": [{"id": "a"}]}
        assert httpx.get(fake.base_url + "/models").status_code == 401
        assert httpx.get(fake.base_url + "/models").status_code == 401  # the last reply repeats
        assert [r["path"] for r in fake.requests] == ["/v1/models"] * 4
        assert fake.requests[1]["query"] == {"limit": ["1"]} and fake.requests[1]["headers"]["x-api-key"] == "k"


def test_raw_body_and_headers_and_a_released_blocking_reply():
    release = threading.Event()
    with FakeModelsServer() as fake:
        release.set()
        fake.enqueue(Reply(status=302, headers={"Location": "/elsewhere"}, raw=b""), Reply(raw=b"not json", block=release))
        assert httpx.get(fake.base_url + "/models").status_code == 302
        assert httpx.get(fake.base_url + "/models").text == "not json"
