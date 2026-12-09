"""
A threaded fake Anthropic Messages server for tests. No network beyond 127.0.0.1.

Queue replies with `enqueue` (the last one repeats). A `Reply` is an error or JSON body (`json` and `status`), or a stream:
`sse` is the wire text (the `.sse` fixture files) or a list of events (dicts, sent as `event:` plus `data:` frames); `cut`
ends the stream after that many events without `message_stop`. With nothing queued it streams a short text answer or returns
a plain Message. Every request is recorded in `requests` (path, lowercased headers, JSON body).
"""
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, List, Optional, Union

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic_stream"


def fixture(name: str) -> str:
    """The wire text of a recorded stream fixture."""
    return (FIXTURES / f"{name}.sse").read_text()


@dataclass
class Reply:
    status: int = 200
    json: Any = None
    sse: Union[None, str, list] = None
    cut: Optional[int] = None  # stop after this many events of a list or of the frames of a text stream


def _frames(sse: Union[str, list]) -> List[bytes]:
    if isinstance(sse, str):
        return [f"{frame}\n\n".encode() for frame in sse.strip().split("\n\n")]
    return [f"event: {e.get('type', 'x')}\ndata: {json.dumps(e)}\n\n".encode() for e in sse]


def default_message() -> dict:
    return {"id": "msg_default", "type": "message", "role": "assistant", "model": "claude-sonnet-5",
            "content": [{"type": "text", "text": "Hello"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 5, "output_tokens": 1}}


class FakeAnthropic:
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
                if reply is None:
                    reply = Reply(sse=fixture("text_only")) if body.get("stream") else Reply(json=default_message())
                self.send_response(reply.status)
                if reply.sse is not None and reply.status == 200:
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    frames = _frames(reply.sse)
                    for frame in (frames if reply.cut is None else frames[: reply.cut]):
                        self.wfile.write(frame)
                else:
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(reply.json if reply.json is not None else {}).encode())

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    def enqueue(self, *replies: Reply) -> None:
        with self._lock:
            self._replies.extend(replies)

    def start(self) -> "FakeAnthropic":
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
