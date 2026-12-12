"""
Email sign-in enrolment (`docs/sync-device.md`, "Email sign-in enrolment"): the one-time nonce, the Origin rule and the pages.

A signed-in user opens `/device-signin?name=...` in the phone's WebView; the page, which shows only the My AI mark and
name and "Signing you in...", enrols the phone at once through `POST /api/devices/enroll` and navigates to
`/device-signin/done#<payload>`, which the app intercepts. An enrol error in `SHOWN_ENROL_ERRORS` first opens the error
page `/device-signin/error?code=<code>`, which hands the code to the app the same way. The pages are fixed templates under
a CSP that allows only the one hashed inline style and the one hashed inline script. Nothing here logs a nonce or a payload.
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
ERROR_PATH = "/device-signin/error"
ENROLL_PATH = "/api/devices/enroll"
# Codes the server sends and the page passes on after `#error=` (`docs/sync-device.md`). The page itself adds `network` (the
# request failed) and `server_error` (anything else).
ERROR_CODES = ("invalid_request", "signin_not_configured", "rate_limited", "invalid_nonce", "bad_origin", "forbidden",
               "device_not_added")
ERROR_MESSAGES = {
    "invalid_request": "The device name is missing or too long.",
    "signin_not_configured": "Sign-in is not set up on this server. Ask its owner.",
    "rate_limited": "Too many tries. Wait a minute and try again.",
    "device_not_added": "This phone could not be added just now. Try again in a minute.",
}
# Enrol errors the person sees on the error page (`ERROR_PATH`) before the code goes to the app; every other enrol error
# goes straight to the done page. The error route answers 503 for these (each is a temporary failure).
SHOWN_ENROL_ERRORS = ("device_not_added",)
INVALID_NONCE_MESSAGE = "This sign-in is no longer valid. Open the sign-in page again."
BAD_ORIGIN_MESSAGE = "Cross-origin request refused"
INVALID_REQUEST_MESSAGE = "A nonce is required"


class NonceStore:
    """
    One-time nonces for the sign-in page, in memory (one app process; a restart only means the user reopens the page).

    A nonce is bound to the user and to the device name of the sign-in request. `consume` removes it before checking
    anything, so it works once whatever the outcome, and two concurrent posts have one winner. The lifetime and the cap
    on unused nonces come from `config` at call time; `clock` is injectable so tests need no sleeps.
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


# The one inline script, shared by the sign-in page and the error pages. Only the first outcome ever navigates. The
# fragment is built here, in the browser, so the payload never reaches a server except in the same-origin POST answer.
SCRIPT = """(function () {
  var DONE = '%(done)s#';
  var SHOW = '%(error_page)s?code=';
  var KNOWN = %(known)s;
  var SHOWN = %(shown)s;
  var settled = false;
  function navigate(url) {
    if (settled) { return; }
    settled = true;
    location.replace(url);
  }
  function go(fragment) { navigate(DONE + fragment); }
  var failure = document.body.getAttribute('data-error');
  if (failure) { go('error=' + failure); return; }
  var controller = new AbortController();
  var timer = setTimeout(function () { controller.abort(); }, 20000);
  fetch('%(enroll)s', {
    signal: controller.signal,
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ nonce: document.body.getAttribute('data-nonce') })
  }).then(function (response) {
    return response.json().then(function (body) { return { status: response.status, body: body }; },
                                function () { return { status: response.status, body: null }; });
  }).then(function (result) {
    var body = result.body;
    if (result.status === 201 && body && typeof body.fragment === 'string') { go(body.fragment); return; }
    var code = body && body.code;
    if (SHOWN.indexOf(code) >= 0) { navigate(SHOW + code); return; }
    if (KNOWN.indexOf(code) < 0) { code = result.status === 403 ? 'forbidden' : 'server_error'; }
    go('error=' + code);
  }).catch(function () { go('error=network'); }).then(function () { clearTimeout(timer); });
})();
""" % {"done": DONE_PATH, "error_page": ERROR_PATH, "enroll": ENROLL_PATH,
       "known": "[" + ", ".join(f"'{c}'" for c in ERROR_CODES) + "]",
       "shown": "[" + ", ".join(f"'{c}'" for c in SHOWN_ENROL_ERRORS) + "]"}

# Token values of the design hand-off (`tokens.css` of the design repo `console-at-rest`), written into the one style:
# day, then night by `prefers-color-scheme`. The CSP allows this one style block only, so there is no `style`
# attribute, no `url(...)` and no font or picture file anywhere.
STYLE = (
    "body{margin:0;padding:24px;min-height:100vh;box-sizing:border-box;display:flex;align-items:center;"
    "justify-content:center;"
    "font:400 15px/1.6 system-ui,sans-serif;color:#171A21;background:#F4F2EE}"
    "main{max-width:20rem;display:flex;flex-direction:column;align-items:center;gap:16px;text-align:center}"
    "h1{margin:0;font:600 18px/1.3 system-ui,sans-serif}p{margin:0}.mut{color:#4A4F5A}"
    ".brand,.work{display:flex;align-items:center;justify-content:center}"
    ".brand{gap:8px;font:600 18px/1.3 system-ui,sans-serif}"
    ".work{gap:12px}.mark{fill:#2F8AE5;flex:none}.draw{color:#08539E}"
    ".dots{display:inline-flex;align-items:center;gap:5px}"
    ".dots i{width:6px;height:6px;border-radius:50%;background:#2F8AE5;animation:dotBounce 1.4s ease-in-out infinite}"
    ".dots i:nth-child(2){animation-delay:.2s}.dots i:nth-child(3){animation-delay:.4s}"
    "@keyframes dotBounce{0%,80%,100%{opacity:.3;transform:scale(.8)}40%{opacity:1;transform:scale(1.3)}}"
    "@media(prefers-reduced-motion:reduce){.dots i{animation:none}}"
    "@media(prefers-color-scheme:dark){body{color:#F4F5F7;background:#070708}.mut{color:#A9ADB6}.mark{fill:#5FA8EE}"
    ".draw{color:#8FC2F4}.dots i{background:#5FA8EE}}"
)

# The small My AI mark (`icons/myai/mark-small.svg` in the design repo `console-at-rest`, 21 circles on a 24 box) and
# the "something broke" drawing (`DottedDrawing`, name `broke`, 21 circles on a 48 box). Geometry is in attributes;
# colours come from `STYLE` through the classes.
_MARK_CIRCLES = (  # (cx, cy, r) of the 21 circles, as in `mark-small.svg`
    ("7.5", "3", "1.5"), ("12", "3", "1.5"), ("16.5", "3", "1.5"),
    ("3", "7.5", "1.5"), ("21", "7.5", "1.5"), ("3", "12", "1.5"),
    ("21", "12", "1.5"), ("3", "16.5", "1.5"), ("21", "16.5", "1.5"),
    ("7.5", "21", "1.5"), ("12", "21", "1.5"), ("16.5", "21", "1.5"),
    ("7.5", "7.5", "1.7"), ("12", "7.5", "1.7"), ("16.5", "7.5", "1.7"),
    ("7.5", "12", "1.7"), ("16.5", "12", "1.7"), ("7.5", "16.5", "1.7"),
    ("12", "16.5", "1.7"), ("16.5", "16.5", "1.7"), ("12", "12", "1.7"),
)
MARK_SVG = (
    '<svg class="mark" width="26" height="26" viewBox="0 0 24 24" aria-hidden="true">'
    + "".join(f'<circle cx="{x}" cy="{y}" r="{r}"/>' for x, y, r in _MARK_CIRCLES)
    + "</svg>"
)
_BROKE_CIRCLES = (  # (cx, cy, r) on a 48 box, as `drawing('broke')` in the design repo's `design-review/kit.mjs`
    tuple((str(6 + i * 6), "42", "2") for i in range(7))  # the base
    + tuple(dot for i in range(5) for dot in ((str(9 + i * 3), str(36 - i * 6), "2"), (str(39 - i * 3), str(36 - i * 6), "2")))
    + (("24", "6", "2"), ("24", "22", "2.2"), ("24", "28", "2.2"), ("24", "36", "2.2"))  # the apex and the "!"
)
BROKE_SVG = (
    '<svg class="draw" width="52" height="52" viewBox="0 0 48 48" fill="currentColor" aria-hidden="true">'
    + "".join(f'<circle cx="{x}" cy="{y}" r="{r}"/>' for x, y, r in _BROKE_CIRCLES)
    + "</svg>"
)
BRAND = f'<div class="brand">{MARK_SVG}<span>My AI</span></div>'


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


def render_signin(nonce: str) -> str:
    """The sign-in page: the brand, "Signing you in..." and the nonce its script posts."""
    content = (
        f"<main>{BRAND}"
        '<div class="work"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>'
        "<span>Signing you in\u2026</span></div>"
        "<noscript><p>This page needs JavaScript.</p></noscript></main>"
    )
    return _document(f" data-nonce=\"{escape(nonce)}\"", content, script=True)


def render_error(code: str) -> str:
    """An error page: the message, and the script that hands `#error=<code>` to the app at once."""
    message = ERROR_MESSAGES.get(code, "Something went wrong. Close this page and try again.")
    content = (
        f"<main>{BROKE_SVG}<h1>Sign-in did not work</h1><p class=\"mut\">{escape(message)}</p>"
        "<p class=\"mut\">You can close this page.</p></main>"
    )
    return _document(f" data-error=\"{escape(code)}\"", content, script=True)


def render_done() -> str:
    """The page the app intercepts: the brand and one line, no script, never reads the fragment."""
    return _document("", f"<main>{BRAND}<p>You can return to the app.</p></main>", script=False)
