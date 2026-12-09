"""
Email sign-in enrolment (`docs/sync-device.md`, "Email sign-in enrolment"): the one-time nonce, the Origin rule and the pages.

A signed-in user opens `/device-signin?name=...` in the phone's WebView, confirms, and the page enrols the phone through
`POST /api/devices/enroll` and navigates to `/device-signin/done#<payload>`, which the app intercepts. The pages are fixed
templates under a CSP that allows only the one hashed inline script. Nothing here logs a nonce or a payload.
"""
import base64
import hashlib
import secrets
import threading
import time
from collections import OrderedDict
from html import escape
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit

from backend import config

DONE_PATH = "/device-signin/done"
ENROLL_PATH = "/api/devices/enroll"
CANCEL_HREF = DONE_PATH + "#cancelled"
# Codes the server sends and the page passes on after `#error=` (`docs/sync-device.md`). The page itself adds `network` (the
# request failed) and `server_error` (anything else).
ERROR_CODES = ("invalid_request", "pairing_not_configured", "rate_limited", "invalid_nonce", "bad_origin", "forbidden")
ERROR_MESSAGES = {
    "invalid_request": "The device name is missing or not valid (1 to 80 characters).",
    "pairing_not_configured": "Device sign-in is not configured on this server. Ask the owner to check its settings.",
    "rate_limited": "Too many attempts; try again shortly.",
}
INVALID_NONCE_MESSAGE = "This confirmation is no longer valid. Open the sign-in page again."
BAD_ORIGIN_MESSAGE = "Cross-origin request refused"
INVALID_REQUEST_MESSAGE = "A nonce is required"


class NonceStore:
    """
    One-time nonces for the confirm page, in memory (one app process; a restart only means the user reopens the page).

    A nonce is bound to the user and to the device name shown. `consume` removes it before checking anything, so it works
    once whatever the outcome, and two concurrent posts have one winner. The lifetime and the cap on unused nonces come
    from `config` at call time; `clock` is injectable so tests need no sleeps.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: "OrderedDict[str, Tuple[str, str, float]]" = OrderedDict()

    def issue(self, user_id: str, name: str) -> str:
        """A fresh nonce for `user_id` and `name`. Expired nonces are purged; past the cap the oldest is dropped."""
        nonce = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            for key in [k for k, (_, _, expires) in self._pending.items() if expires <= now]:
                del self._pending[key]
            while len(self._pending) >= max(1, config.DEVICE_SIGNIN_MAX_PENDING):
                self._pending.popitem(last=False)
            self._pending[nonce] = (user_id, name, now + config.DEVICE_SIGNIN_NONCE_TTL_SECONDS)
        return nonce

    def consume(self, nonce: str, user_id: str) -> Optional[str]:
        """The device name the nonce was issued for, or None when it is unknown, used, expired or another user's."""
        with self._lock:
            record = self._pending.pop(nonce, None)
        if record is None:
            return None
        owner, name, expires = record
        if owner != user_id or expires <= self._clock():
            return None
        return name

    def reset(self) -> None:
        """Forget every nonce (tests)."""
        with self._lock:
            self._pending.clear()


nonces = NonceStore()

_DEFAULT_PORTS: Dict[str, int] = {"http": 80, "https": 443}


def normalise_origin(value: Optional[str]) -> Optional[str]:
    """
    `scheme://host[:port]` in lower case with a default port dropped and no path, or None for anything that is not an origin.

    Used on both sides of the Origin check, so `HTTPS://My-AI.example.com:443/` equals `https://my-ai.example.com`.
    """
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}" if port in (None, _DEFAULT_PORTS[scheme]) else f"{scheme}://{host}:{port}"


# The one inline script, shared by the confirm page and the error pages. Only the first outcome ever navigates, and
# pressing Allow makes Cancel inert. The fragment is built here, in the browser, so the payload never reaches a server.
SCRIPT = """(function () {
  var DONE = '%(done)s#';
  var KNOWN = %(known)s;
  var settled = false;
  var pressed = false;
  function go(fragment) {
    if (settled) { return; }
    settled = true;
    location.replace(DONE + fragment);
  }
  var failure = document.body.getAttribute('data-error');
  if (failure) { go('error=' + failure); return; }
  var allow = document.getElementById('allow');
  var cancel = document.getElementById('cancel');
  allow.addEventListener('click', function () {
    if (pressed) { return; }
    pressed = true;
    allow.disabled = true;
    cancel.removeAttribute('href');
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, 20000);
    fetch('%(enroll)s', {
      signal: controller.signal,
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nonce: allow.getAttribute('data-nonce') })
    }).then(function (response) {
      return response.json().then(function (body) { return { status: response.status, body: body }; },
                                  function () { return { status: response.status, body: null }; });
    }).then(function (result) {
      var body = result.body;
      if (result.status === 201 && body && typeof body.fragment === 'string') { go(body.fragment); return; }
      var code = body && body.code;
      if (KNOWN.indexOf(code) < 0) { code = result.status === 403 ? 'forbidden' : 'server_error'; }
      go('error=' + code);
    }).catch(function () { go('error=network'); }).then(function () { clearTimeout(timer); });
  });
  cancel.addEventListener('click', function (event) {
    event.preventDefault();
    if (pressed) { return; }
    go('cancelled');
  });
})();
""" % {"done": DONE_PATH, "enroll": ENROLL_PATH, "known": "[" + ", ".join(f"'{c}'" for c in ERROR_CODES) + "]"}

STYLE = (
    "body{font:16px/1.5 system-ui,sans-serif;margin:0;padding:24px;max-width:28rem;margin-inline:auto;"
    "color:#1b1b1f;background:#fff}@media(prefers-color-scheme:dark){body{color:#e6e6ea;background:#121214}}"
    "h1{font-size:1.25rem}.row{display:flex;gap:16px;align-items:center;margin-top:24px}"
    "button{font:inherit;padding:10px 20px;border:0;border-radius:8px;background:#2f6fed;color:#fff}"
    "button:disabled{opacity:.5}a{color:inherit}"
)


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


SCRIPT_HASH = _hash(SCRIPT)
STYLE_HASH = _hash(STYLE)
PAGE_CSP = (f"default-src 'none'; script-src {SCRIPT_HASH}; style-src {STYLE_HASH}; connect-src 'self'; "
            "form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
DONE_CSP = f"default-src 'none'; style-src {STYLE_HASH}; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"


def page_headers(csp: str = PAGE_CSP) -> Dict[str, str]:
    """The security headers of every sign-in page: never cached, no referrer, no sniffing, no framing, the page CSP."""
    return {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": csp,
    }


def _document(body_attrs: str, content: str, script: bool) -> str:
    tail = f"<script>{SCRIPT}</script>" if script else ""
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>My-AI</title>"
            f"<style>{STYLE}</style></head><body{body_attrs}>{content}{tail}</body></html>")


def render_confirm(email: str, name: str, nonce: str) -> str:
    """The confirm page: who is signed in, the device name and Allow / Cancel. It holds the nonce and never a payload."""
    content = (
        "<h1>Allow this phone to sync with My-AI?</h1>"
        f"<p>Signed in as <strong>{escape(email)}</strong></p>"
        f"<p>Device name: <strong>{escape(name)}</strong></p>"
        f"<div class=\"row\"><button id=\"allow\" type=\"button\" data-nonce=\"{escape(nonce)}\">Allow</button>"
        f"<a id=\"cancel\" href=\"{CANCEL_HREF}\">Cancel</a></div>"
        "<noscript><p>This page needs JavaScript. Close it to cancel.</p></noscript>"
    )
    return _document("", content, script=True)


def render_error(code: str) -> str:
    """An error page: the message, and the script that hands `#error=<code>` to the app at once."""
    message = ERROR_MESSAGES.get(code, "Something went wrong.")
    content = f"<h1>My-AI</h1><p>{escape(message)}</p><noscript><p>You can close this page.</p></noscript>"
    return _document(f" data-error=\"{escape(code)}\"", content, script=True)


def render_done() -> str:
    """The page the app intercepts: plain text, no script, never reads the fragment."""
    return _document("", "<h1>My-AI</h1><p>You can return to the app.</p>", script=False)
