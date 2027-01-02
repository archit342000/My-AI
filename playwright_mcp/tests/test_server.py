import os
import re as _re
import uuid
import pytest
import asyncio
import time
import json
import base64
import contextlib
import ipaddress
import socket
from unittest.mock import MagicMock, patch, AsyncMock
from playwright.async_api import async_playwright
from playwright_mcp import server
from playwright_mcp.server import (
    is_safe_web_url, 
    sanitize_output, 
    clean_html_to_markdown,
    _extract_pdf_content,
    _get_session,
    _cleanup_expired_sessions,
    _sessions,
    get_secret,
    check_internet_connectivity,
    visit_page,
    fetch_and_encode_image,
    AuthMiddleware
)

WAY_OUT_SWITCHES = [
    "--proxy-server=socks5://way-out.test:1080",
    "--proxy-bypass-list=<-loopback>",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE way-out.test",
    "--disable-quic",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
]


@contextlib.asynccontextmanager
async def pretend_way_out(monkeypatch, code=0, answer=None, pages=None):
    """A SOCKS5 server of our own. It answers the judge command with `code` (or with the raw bytes `answer`;
    b"" stays silent) and, for a connection, serves `pages[path]` itself, so nothing leaves this process.
    Yields what it saw: ("judge" or "connect", address type, name, port)."""
    seen = []

    async def serve(reader, writer):
        try:
            _, methods = await reader.readexactly(2)
            await reader.readexactly(methods)
            writer.write(b"\x05\x00")
            _, command, _, atyp = await reader.readexactly(4)
            if atyp == 3:
                name = (await reader.readexactly((await reader.readexactly(1))[0])).decode()
            else:
                family = socket.AF_INET if atyp == 1 else socket.AF_INET6
                name = socket.inet_ntop(family, await reader.readexactly(4 if atyp == 1 else 16))
            port = int.from_bytes(await reader.readexactly(2), "big")
            seen.append(("judge" if command == 0xF0 else "connect", atyp, name, port))
            if command == 0xF0:
                reply = bytes([5, code, 0, 1, 0, 0, 0, 0, 0, 0]) if answer is None else answer
                if not reply:
                    await reader.read()
                writer.write(reply)
            else:
                writer.write(b"\x05\x00\x00\x01\0\0\0\0\0\0")
                request = await reader.readuntil(b"\r\n\r\n")
                status, headers, body = (pages or {})[request.split()[1].decode()]
                head = "".join(f"{k}: {v}\r\n" for k, v in headers.items())
                writer.write(f"HTTP/1.1 {status} X\r\n{head}Content-Length: {len(body)}\r\n"
                             "Connection: close\r\n\r\n".encode() + body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    monkeypatch.setenv("WAY_OUT", f"127.0.0.1:{server.sockets[0].getsockname()[1]}")
    try:
        yield seen
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize("value", [None, "", "way-out", ":1080", "way-out:", "way-out:0", "way-out:65536",
                                   "way-out:x", "a b:1080", "x , MAP * 1.2.3.4:1080", "[::1]:1080"])
def test_way_out_unset_or_unreadable(monkeypatch, value):
    monkeypatch.delenv("WAY_OUT", raising=False)
    if value is not None:
        monkeypatch.setenv("WAY_OUT", value)
    assert server._way_out() is None
    with pytest.raises(RuntimeError, match="WAY_OUT"):
        server._way_out_args()


def test_way_out_switches(monkeypatch):
    monkeypatch.setenv("WAY_OUT", "way-out.test:1080")
    assert server._way_out() == ("way-out.test", 1080)
    assert server._way_out_args() == WAY_OUT_SWITCHES


@pytest.mark.anyio
@pytest.mark.parametrize("url,name,port", [
    ("http://example.org/path?q=1", "example.org", 80),
    ("https://example.org", "example.org", 443),
    ("http://example.org:443/", "example.org", 443),
    ("https://user@Example.ORG:80/x", "example.org", 80),
    ("http://[::1]/", "::1", 80),
    ("https://b\u00fccher.example/", "xn--bcher-kva.example", 443),
])
async def test_the_way_out_judges_the_address(monkeypatch, url, name, port):
    async with pretend_way_out(monkeypatch) as seen:
        assert await is_safe_web_url(url) is True
    assert seen == [("judge", 3, name, port)]


@pytest.mark.anyio
@pytest.mark.parametrize("options", [{"code": 2}, {"code": 4}, {"code": 1}, {"answer": b"\x04\x00"},
                                     {"answer": b"\x05"}])
async def test_anything_but_allowed_is_refused(monkeypatch, options):
    async with pretend_way_out(monkeypatch, **options) as seen:
        assert await is_safe_web_url("http://example.org") is False
    assert len(seen) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("url", ["ftp://example.com", "file:///etc/passwd", "http://", "http://example.org:8080/",
                                 "https://example.org:22/", "http://example.org:0/", "http://example.org:99999/",
                                 "http://example.org:x/", "http://127.0.0.1\\@example.org/"])
async def test_other_schemes_and_ports_are_refused_without_asking(monkeypatch, url):
    async with pretend_way_out(monkeypatch) as seen:
        assert await is_safe_web_url(url) is False
    assert seen == []


@pytest.mark.anyio
async def test_no_way_out_means_refused(monkeypatch):
    monkeypatch.delenv("WAY_OUT", raising=False)
    assert await is_safe_web_url("https://example.org") is False
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        monkeypatch.setenv("WAY_OUT", f"127.0.0.1:{s.getsockname()[1]}")  # bound, not listening
        assert await is_safe_web_url("https://example.org") is False


@pytest.mark.anyio
async def test_a_silent_way_out_refuses_and_stalls_nobody_else(monkeypatch):
    monkeypatch.setattr(server, "TIMEOUT_JUDGE", 0.5)
    async with pretend_way_out(monkeypatch, answer=b""):
        judging = asyncio.ensure_future(is_safe_web_url("https://example.org"))
        ticks = 0
        while not judging.done() and ticks < 100:
            await asyncio.sleep(0.05)
            ticks += 1
        finished = judging.done()
        judging.cancel()
    assert finished and judging.result() is False
    assert ticks > 3


@pytest.mark.anyio
async def test_every_chromium_launch_goes_through_the_way_out(fake_playwright, monkeypatch, tmp_path):
    monkeypatch.setenv("WAY_OUT", "way-out.test:1080")
    fake_playwright.chromium.launch = AsyncMock(side_effect=RuntimeError("stop at launch"))
    monkeypatch.setattr(server, "_portal_process", None)
    monkeypatch.setattr(server, "_portal_user_data_dir", str(tmp_path / "portal"))
    with patch("playwright_mcp.server.subprocess.Popen") as popen:
        await server.fetch_with_playwright("https://example.org")
        await server.browser_start_session("s1", "profile-a")
        await server.portal_init(MagicMock())
    for args in (fake_playwright.chromium.launch.call_args.kwargs["args"],
                 fake_playwright.chromium.launch_persistent_context.call_args.kwargs["args"],
                 popen.call_args.args[0]):
        assert [a for a in args if a in WAY_OUT_SWITCHES] == WAY_OUT_SWITCHES
    assert "proxy" not in fake_playwright.chromium.launch.call_args.kwargs
    assert "proxy" not in fake_playwright.chromium.launch_persistent_context.call_args.kwargs
    assert popen.call_args.args[0][-1] == "https://www.google.com"


@pytest.mark.anyio
async def test_no_chromium_starts_without_a_way_out(fake_playwright, monkeypatch, tmp_path):
    monkeypatch.delenv("WAY_OUT", raising=False)
    fake_playwright.chromium.launch = AsyncMock()
    monkeypatch.setattr(server, "_portal_process", None)
    monkeypatch.setattr(server, "_portal_user_data_dir", str(tmp_path / "portal"))
    with patch("playwright_mcp.server.subprocess.Popen") as popen:
        assert "WAY_OUT" in await server.fetch_with_playwright("https://example.org")
        assert "WAY_OUT" in json.loads(await server.browser_start_session("s1", "profile-a"))["error"]
        assert (await server.portal_init(MagicMock())).status_code == 500
    fake_playwright.chromium.launch.assert_not_called()
    fake_playwright.chromium.launch_persistent_context.assert_not_called()
    popen.assert_not_called()


def _fake_context(**get):
    context = MagicMock()
    context.get = AsyncMock(**get)
    context.dispose = AsyncMock()
    playwright = MagicMock()
    playwright.request.new_context = AsyncMock(return_value=context)
    return playwright, context


@pytest.mark.anyio
async def test_check_internet_connectivity(monkeypatch):
    monkeypatch.setenv("WAY_OUT", "way-out.test:1080")
    playwright, context = _fake_context(return_value=MagicMock(status=301))
    with patch.object(server, "_get_playwright", AsyncMock(return_value=playwright)):
        assert await check_internet_connectivity() is True
        context.get.side_effect = Exception("offline")
        assert await check_internet_connectivity() is False
    assert playwright.request.new_context.call_args.kwargs == {"proxy": {"server": "socks5://way-out.test:1080"}}
    context.get.assert_called_with("https://one.one.one.one", max_redirects=0, timeout=3000)
    assert context.dispose.await_count == 2


@pytest.mark.anyio
async def test_connectivity_is_false_without_a_way_out(monkeypatch):
    monkeypatch.delenv("WAY_OUT", raising=False)
    playwright, _ = _fake_context()
    with patch.object(server, "_get_playwright", AsyncMock(return_value=playwright)):
        assert await check_internet_connectivity() is False
    playwright.request.new_context.assert_not_called()


@pytest.mark.anyio
async def test_the_image_fetch_retries_a_thrown_error_only(monkeypatch):
    monkeypatch.setenv("WAY_OUT", "way-out.test:1080")
    good = MagicMock(ok=True, status=200, headers={"content-type": "image/png; x=1"})
    good.body = AsyncMock(return_value=b"fake image")
    playwright, context = _fake_context(side_effect=[Exception("reset"), good])
    with patch.object(server, "_get_playwright", AsyncMock(return_value=playwright)), \
         patch.object(server, "is_safe_web_url", AsyncMock(return_value=True)):
        res = json.loads(await fetch_and_encode_image("https://example.com/img.png"))
        assert res == {"image": "data:image/png;base64," + base64.b64encode(b"fake image").decode()}
        assert context.get.await_count == 2
        context.get.assert_called_with("https://example.com/img.png", max_redirects=3, timeout=10000)
        assert playwright.request.new_context.call_args.kwargs["proxy"] == {"server": "socks5://way-out.test:1080"}

        context.get = AsyncMock(return_value=MagicMock(ok=False, status=503))
        res = json.loads(await fetch_and_encode_image("https://example.com/img.png"))
        assert "503" in res["error"] and context.get.await_count == 1

        context.get = AsyncMock(side_effect=Exception("Fetch failed"))
        res = json.loads(await fetch_and_encode_image("https://example.com/img.png"))
        assert res == {"error": "Fetch failed"} and context.get.await_count == 3
    assert context.dispose.await_count == 3


@pytest.fixture
async def real_playwright(monkeypatch):
    """The real Playwright request client (no browser, no internet), stopped again afterwards."""
    async with async_playwright() as playwright:
        monkeypatch.setattr(server, "_get_playwright", AsyncMock(return_value=playwright))
        yield playwright


@pytest.mark.anyio
async def test_the_image_fetch_sends_names_and_every_redirect_through_the_way_out(monkeypatch, real_playwright):
    pages = {"/img": (302, {"Location": "http://127.0.0.1/next"}, b""),
             "/next": (200, {"Content-Type": "image/png"}, b"png")}
    async with pretend_way_out(monkeypatch, pages=pages) as seen:
        res = json.loads(await fetch_and_encode_image("http://images.invalid/img"))
    assert res == {"image": "data:image/png;base64," + base64.b64encode(b"png").decode()}
    assert seen == [("judge", 3, "images.invalid", 80), ("connect", 3, "images.invalid", 80),
                    ("connect", 1, "127.0.0.1", 80)]


@pytest.mark.anyio
async def test_the_image_fetch_follows_at_most_three_redirects(monkeypatch, real_playwright):
    pages = {"/loop": (302, {"Location": "/loop"}, b"")}
    async with pretend_way_out(monkeypatch, pages=pages) as seen:
        res = json.loads(await fetch_and_encode_image("http://images.invalid/loop"))
    assert "redirect" in res["error"].lower()
    connects = [entry for entry in seen if entry[0] == "connect"]
    assert len(connects) == 4 * server.RESEARCH_IMAGE_FETCH_RETRIES


@pytest.mark.anyio
async def test_the_connectivity_check_connects_through_the_way_out(monkeypatch, real_playwright):
    # The pretend way out has no TLS to offer, so the answer is False; what counts is where the connection went.
    async with pretend_way_out(monkeypatch) as seen:
        assert await check_internet_connectivity() is False
    [(_, _, host, port)] = [entry for entry in seen if entry[0] == "connect"]
    with pytest.raises(ValueError):  # not an address written as a number
        ipaddress.ip_address(host)
    assert (host, port) == ("one.one.one.one", 443)


@pytest.mark.anyio
async def test_getting_playwright_installs_nothing(monkeypatch):
    manager = MagicMock()
    manager.start = AsyncMock(return_value="instance")
    monkeypatch.setattr(server, "_playwright_instance", None)
    monkeypatch.setattr(server, "_playwright_manager", None)
    monkeypatch.setattr(server, "async_playwright", lambda: manager)
    with patch("subprocess.run") as run:
        assert await server._get_playwright() == "instance"
    run.assert_not_called()


@pytest.mark.parametrize("input_text,expected", [
    ("Hello world", "Hello world"),
    ("<p>Hello</p>", "Hello"),
    ("javascript:alert(1)", "alert(1)"),
    ("data:text/html,<html>", "text/html,"),
    ("eval('evil')", "'evil')"),
    ("window.location = '/'", "location = '/'"),
    ("document.cookie", ""),
])
def test_sanitize_output(input_text, expected):
    assert sanitize_output(input_text) == expected

def test_clean_html_to_markdown():
    html = """
    <html>
        <body>
            <nav>Menu</nav>
            <main>
                <h1>Title</h1>
                <p>Content with <a href="http://link.com">link</a>.</p>
            </main>
            <footer>Footer</footer>
        </body>
    </html>
    """
    md = clean_html_to_markdown(html, "http://example.com", detail_level="standard")
    assert "# Title" in md
    assert "[link](http://link.com)" in md
    assert "Menu" in md
    assert "Footer" in md
    
    md_basic = clean_html_to_markdown(html, "http://example.com", detail_level="basic")
    assert "Menu" not in md_basic
    assert "Footer" not in md_basic
    assert "[link]" not in md_basic

def test_clean_html_base64_stripping():
    html = '<p><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="></p>'
    md = clean_html_to_markdown(html, "http://example.com")
    assert "[Base64 Image Omitted]" in md

@pytest.mark.asyncio
async def test_session_management():
    _sessions.clear()
    with pytest.raises(ValueError, match="Session not found"):
        await _get_session("non-existent")
    
    mock_context = MagicMock()
    _sessions["test-session"] = {
        "context": mock_context,
        "last_used": time.time()
    }
    session = await _get_session("test-session")
    assert session["context"] == mock_context
    
    _sessions["expired"] = {
        "context": MagicMock(),
        "last_used": time.time() - 600
    }
    await _cleanup_expired_sessions()
    assert "expired" not in _sessions
    assert "test-session" in _sessions

@pytest.mark.asyncio
async def test_extract_pdf_content():
    with patch("pypdf.PdfReader") as mock_reader:
        mock_page = MagicMock()
        mock_page.extract_text.return_value = "PDF Content"
        mock_reader.return_value.pages = [mock_page]
        res = await _extract_pdf_content(b"fake pdf")
        assert res == "PDF Content"

def test_get_secret():
    with patch("builtins.open", side_effect=IOError):
        with patch.dict("os.environ", {"TEST_SECRET": "val"}):
            assert get_secret("TEST_SECRET") == "val"

@pytest.mark.anyio
async def test_visit_page_orchestration(monkeypatch):
    # We mock fetch_with_playwright to avoid launching a browser.
    with patch("playwright_mcp.server.check_internet_connectivity", return_value=True):
        with patch("playwright_mcp.server.fetch_with_playwright", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = "Extracted Text"

            async with pretend_way_out(monkeypatch):
                assert await visit_page("https://google.com") == "Extracted Text"

                with patch("playwright_mcp.server.check_internet_connectivity", return_value=False):
                    assert "connectivity failure" in (await visit_page("https://google.com")).lower()

            async with pretend_way_out(monkeypatch, code=2):
                assert "forbidden" in (await visit_page("http://127.0.0.1")).lower()
                assert "Unsafe URL" in await fetch_and_encode_image("http://127.0.0.1/x.png")
                assert "Forbidden" in await server.browser_navigate("s1", "http://127.0.0.1")
    mock_fetch.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_session_crashed_cleanup():
    _sessions.clear()
    
    # Mock page that is closed
    mock_page = MagicMock()
    mock_page.is_closed.return_value = True
    mock_context = AsyncMock()
    
    _sessions["crashed-session"] = {
        "context": mock_context,
        "page": mock_page,
        "last_used": time.time()
    }
    
    with pytest.raises(ValueError, match="Session is no longer active"):
        await _get_session("crashed-session")
        
    assert "crashed-session" not in _sessions
    mock_context.close.assert_called_once()

@pytest.mark.asyncio
async def test_shutdown_event_cleanup():
    import playwright_mcp.server as server
    
    # Setup mocks for active sessions and portal process and playwright instance
    mock_process = MagicMock()
    mock_process.poll.return_value = None  # process is running
    server._portal_process = mock_process
    
    mock_context = AsyncMock()
    mock_browser = AsyncMock()
    
    server._sessions = {
        "sess-1": {"context": mock_context},
        "sess-2": {"browser_cdp": mock_browser}
    }
    
    mock_manager = AsyncMock()
    server._playwright_manager = mock_manager
    server._playwright_instance = MagicMock()
    
    # Call shutdown
    await server.shutdown_event()
    
    # Verify portal terminated/killed
    mock_process.terminate.assert_called_once()
    
    # Verify sessions closed
    mock_context.close.assert_called_once()
    mock_browser.close.assert_called_once()
    assert len(server._sessions) == 0
    
    # Verify playwright manager stopped
    mock_manager.stop.assert_called_once()
    assert server._playwright_instance is None
    assert server._playwright_manager is None


# ---- AuthMiddleware ------------------------------------------------------------------------------------------
# These tests use anyio so they run without the pytest-asyncio plugin, which the older tests in this module need.

def _scope(path, *keys):
    return {"type": "http", "path": path, "headers": [(b"x-mcp-api-key", k) for k in keys]}


async def _through_middleware(scope, configured_key):
    """Returns (inner_app_called, status of the first response message or None)."""
    inner = AsyncMock()
    send = AsyncMock()
    with patch("playwright_mcp.server.MCP_API_KEY", configured_key):
        await AuthMiddleware(inner)(scope, None, send)
    status = send.call_args_list[0].args[0]["status"] if send.call_args_list else None
    return inner.called, status


@pytest.mark.anyio
async def test_portal_routes_need_the_key():
    assert await _through_middleware(_scope("/portal/init"), "secret") == (False, 401)
    assert await _through_middleware(_scope("/portal/init", b"wrong"), "secret") == (False, 401)
    assert await _through_middleware(_scope("/portal/vnc", b"secret"), "secret") == (True, None)
    assert await _through_middleware(_scope("/portal/init", b"secret"), "secret") == (True, None)


@pytest.mark.anyio
async def test_mcp_routes_still_need_the_key():
    assert await _through_middleware(_scope("/sse"), "secret") == (False, 401)
    assert await _through_middleware(_scope("/messages/abc", b"wrong"), "secret") == (False, 401)
    assert await _through_middleware(_scope("/messages/abc", b"secret"), "secret") == (True, None)


@pytest.mark.anyio
async def test_protected_routes_fail_closed_without_a_configured_key():
    for key in ("", None):
        for path in ("/portal/init", "/sse", "/messages/x"):
            assert await _through_middleware(_scope(path), key) == (False, 401), (key, path)
            assert await _through_middleware(_scope(path, b""), key) == (False, 401), (key, path)
            assert await _through_middleware(_scope(path, b"anything"), key) == (False, 401), (key, path)


@pytest.mark.anyio
async def test_bad_keys_are_rejected_without_raising():
    for sent in ("sécret".encode("utf-8"), b"\xff\xfe", b"secre", b"secret-and-more"):
        assert await _through_middleware(_scope("/portal/init", sent), "secret") == (False, 401), sent
    assert await _through_middleware(_scope("/portal/init", b"secret", b"secret"), "secret") == (False, 401)   # repeated header


@pytest.mark.anyio
async def test_other_paths_and_scopes_pass_through_without_a_key():
    assert await _through_middleware(_scope("/other"), "") == (True, None)
    assert await _through_middleware({"type": "lifespan"}, "") == (True, None)


@pytest.mark.anyio
async def test_the_key_is_never_logged(caplog):
    import logging
    with caplog.at_level(logging.WARNING):
        await _through_middleware(_scope("/portal/init", b"super-secret-guess"), "super-secret-value")
    assert "super-secret" not in caplog.text and "Unauthorized access attempt" in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("path", ["/portal/init/", "/portal//init", "/portal/", "/messages/", "/sse"])
async def test_path_variants_under_a_protected_prefix_need_the_key(path):
    assert await _through_middleware(_scope(path), "secret") == (False, 401), path


@pytest.mark.anyio
@pytest.mark.parametrize("path", ["/portal", "/PORTAL/init", "/portal%2Finit", "/sse/", "/messages"])
async def test_paths_outside_the_prefixes_are_not_routes_of_the_app_so_they_are_not_guarded_here(path):
    # They match no route (404, or Starlette's slash redirect which re-enters the middleware), so there is
    # nothing behind them to protect; this pins that the guard is the prefix rule and nothing broader.
    assert await _through_middleware(_scope(path), "secret") == (True, None), path


def test_the_real_app_rejects_portal_init_without_a_key():
    from starlette.testclient import TestClient
    from playwright_mcp.server import app
    with patch("playwright_mcp.server.MCP_API_KEY", "secret"):
        client = TestClient(app)
        assert client.post("/portal/init").status_code == 401
        assert client.post("/portal/init", headers={"X-MCP-API-KEY": "wrong"}).status_code == 401
        assert client.get("/sse").status_code == 401


# --- per-user browser profiles ----------------------------------------------------------------

from playwright_mcp import server as pw_server


@pytest.fixture
def fake_playwright(tmp_path, monkeypatch):
    """A mocked Playwright object; sessions and the portal state are reset around each test."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WAY_OUT", "way-out.test:1080")
    context = MagicMock()
    context.pages = []
    context.new_page = AsyncMock(return_value=MagicMock())
    context.add_init_script = AsyncMock()
    playwright = MagicMock()
    playwright.chromium.launch_persistent_context = AsyncMock(return_value=context)
    browser = MagicMock()
    browser.contexts = [context]
    playwright.chromium.connect_over_cdp = AsyncMock(return_value=browser)
    pw_server._sessions.clear()
    with patch.object(pw_server, "_get_playwright", AsyncMock(return_value=playwright)), \
         patch.object(pw_server, "stealth_async", AsyncMock()):
        yield playwright
    pw_server._sessions.clear()


@pytest.mark.anyio
async def test_two_profiles_use_two_different_user_data_dirs(fake_playwright, tmp_path):
    await pw_server.browser_start_session("s1", "profile-a")
    await pw_server.browser_start_session("s2", "profile-b")
    dirs = [c.kwargs["user_data_dir"] for c in fake_playwright.chromium.launch_persistent_context.call_args_list]
    assert dirs == [os.path.join(str(tmp_path), "playwright_data", "profiles", "profile-a"),
                    os.path.join(str(tmp_path), "playwright_data", "profiles", "profile-b")]
    assert all(os.path.isdir(d) for d in dirs)
    assert not os.path.exists(os.path.join(str(tmp_path), "playwright_data", "default_profile"))  # the shared profile is retired


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["", "../etc", "a/b", "A_Upper", "x" * 65, "with space", "dot.dot", "a\\b"])
async def test_an_invalid_profile_id_is_an_error_and_nothing_is_launched(fake_playwright, bad):
    result = json.loads(await pw_server.browser_start_session("s1", bad))
    assert "error" in result
    fake_playwright.chromium.launch_persistent_context.assert_not_called()
    fake_playwright.chromium.connect_over_cdp.assert_not_called()
    assert "s1" not in pw_server._sessions


@pytest.mark.anyio
@pytest.mark.parametrize("good", ["a", uuid.uuid4().hex, "user_1-b", "x" * 64])
async def test_valid_profile_ids_are_accepted(fake_playwright, good):
    assert json.loads(await pw_server.browser_start_session("s1", good))["status"] == "created"


@pytest.mark.anyio
async def test_a_session_never_attaches_over_cdp_unless_attach_portal_is_set(fake_playwright):
    running = MagicMock()
    running.poll.return_value = None  # the portal Chromium is running
    with patch.object(pw_server, "_portal_process", running):
        user = json.loads(await pw_server.browser_start_session("s-user", "user-1"))
        admin = json.loads(await pw_server.browser_start_session("s-admin", "admin-1", attach_portal=True))
    assert user["status"] == "created"  # its own profile, even though the portal is running
    assert admin["status"] == "connected_cdp"
    fake_playwright.chromium.connect_over_cdp.assert_awaited_once()
    fake_playwright.chromium.launch_persistent_context.assert_awaited_once()


@pytest.mark.anyio
async def test_attach_portal_without_a_running_portal_falls_back_to_the_profile(fake_playwright):
    result = json.loads(await pw_server.browser_start_session("s1", "admin-1", attach_portal=True))
    assert result["status"] == "created"
    fake_playwright.chromium.connect_over_cdp.assert_not_called()


def test_profile_id_pattern_is_the_documented_one():
    assert _re.fullmatch(pw_server.PROFILE_ID_PATTERN, "abc_123-x") and not _re.fullmatch(pw_server.PROFILE_ID_PATTERN, "ABC")


def test_entrypoint_clears_locks_in_every_profile_and_no_longer_lists_default_profile():
    text = open(os.path.join(os.path.dirname(__file__), "..", "entrypoint.sh")).read()
    assert "/app/playwright_data/portal_profile" in text and "/app/playwright_data/profiles/*" in text
    assert "default_profile" not in text
    assert "SingletonLock" in text and "SingletonCookie" in text and "SingletonSocket" in text

