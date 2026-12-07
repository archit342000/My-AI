"""
A threaded fake OpenAI-compatible server for tests. No network beyond 127.0.0.1.

Queue replies with `enqueue` (the last one repeats); with none queued it answers a stream with "Hello" plus a usage-only
chunk, or a blocking request with a plain completion. Every request is recorded in `requests` (path, lowercased headers, JSON body).
"""
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, List, Optional


@dataclass
class Reply:
    status: int = 200
    json: Any = None          # body of a blocking reply or of an error
    sse: Optional[list] = None  # chunks (dicts) or raw strings of a streaming reply
    raw: Optional[bytes] = None


def default_stream() -> list:
    return [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hel"}}]},
        {"choices": [{"index": 0, "delta": {"content": "lo"}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
    ]


def default_json() -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}}


class FakeOpenAI:
    def __init__(self):
        self.requests: List[dict] = []
        self._replies: List[Reply] = []
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                with fake._lock:
                    fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                    reply = fake._replies.pop(0) if len(fake._replies) > 1 else (fake._replies[0] if fake._replies else None)
                streaming = bool(body.get("stream"))
                if reply is None:
                    reply = Reply(sse=default_stream()) if streaming else Reply(json=default_json())
                self.send_response(reply.status)
                if reply.raw is not None:
                    self.end_headers()
                    self.wfile.write(reply.raw)
                elif reply.sse is not None and reply.status == 200:
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in reply.sse:
                        text = chunk if isinstance(chunk, str) else json.dumps(chunk)
                        self.wfile.write(f"data: {text}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(reply.json if reply.json is not None else {}).encode())

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/v1"

    def enqueue(self, *replies: Reply) -> None:
        with self._lock:
            self._replies.extend(replies)

    def start(self) -> "FakeOpenAI":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
