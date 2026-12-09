"""
A threaded fake provider model-list server for tests (`GET` only, `127.0.0.1` only).

Queue replies with `enqueue` (the last one repeats); with none queued it answers `200 {"data": []}`. Every request is
recorded in `requests` (method, path, query as a dict of lists, lowercased headers). A `Reply` can carry a status, a JSON
body, raw bytes, extra headers (for a redirect) or a `block` event: the handler then waits for the test to set it (never a sleep).
"""
import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit


@dataclass
class Reply:
    status: int = 200
    json: Any = None
    raw: Optional[bytes] = None
    headers: Dict[str, str] = field(default_factory=dict)
    block: Optional[threading.Event] = None


class FakeModelsServer:
    def __init__(self):
        self.requests: List[dict] = []
        self._replies: List[Reply] = []
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                parts = urlsplit(self.path)
                with fake._lock:
                    fake.requests.append({"method": "GET", "path": parts.path, "query": parse_qs(parts.query),
                                          "headers": {k.lower(): v for k, v in self.headers.items()}})
                    reply = fake._replies.pop(0) if len(fake._replies) > 1 else (fake._replies[0] if fake._replies else Reply(json={"data": []}))
                if reply.block is not None:
                    reply.block.wait(10)
                body = reply.raw if reply.raw is not None else json.dumps(reply.json if reply.json is not None else {}).encode()
                try:
                    self.send_response(reply.status)
                    for name, value in reply.headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):  # the client gave up (a deadline test)
                    pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    @property
    def base_url(self) -> str:
        """An OpenAI-compatible base address (includes the version path)."""
        return self.root + "/v1"

    def enqueue(self, *replies: Reply) -> None:
        with self._lock:
            self._replies.extend(replies)

    def start(self) -> "FakeModelsServer":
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
