# playwright_mcp
**Role:** A FastMCP-based server providing browser automation tools using Playwright, including session management, stealth navigation, and image extraction.

## 📂 Subdirectories
| Folder | Responsibility |
| :--- | :--- |
| `tests/` | Unit and integration tests for MCP tools, security filters, and HTML processing. |

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `server.py` | Main FastMCP server implementation with browser tools. | `visit_page_tool`, `browser_start_session`, `mcp` |
| `entrypoint.sh` | Shell script to start the server (typically in a container). Starts x11vnc on localhost and, when `PLAYWRIGHT_MCP_API_KEY` is set, websockify for noVNC on port 6080 behind HTTP auth; without a key the portal VNC stays off. | - |
| `vnc_auth.py` | websockify auth plugin: HTTP Basic auth whose password is the MCP API key (constant-time compare, key re-read on every request, fails closed). The app's portal proxies add the credential server-side, so it never reaches the browser. Accepted residual risk: x11vnc itself (bound to localhost, no password) is reachable by processes inside the same container, including the Chromium that renders arbitrary pages; only the network path from other containers is closed. | `ApiKeyBasicAuth` |
| `requirements.txt` | Python dependencies for the server. | `playwright`, `FastMCP`, etc. |

## 🧩 Architectural Context
*   **Dependencies:** `playwright`, `playwright-stealth`, `selectolax`, `pypdf`.
*   **Flow:** The server listens for MCP requests (SSE) and executes browser commands. It maintains a global registry of browser sessions to allow persistent interactions.
*   **Security:** The browser goes out through a forwarder that refuses addresses at home, set as `WAY_OUT` (`host:port`, a SOCKS5 server). All three Chromium launches, the image fetch and the connectivity check use it, and `is_safe_web_url` asks it to judge an address (SOCKS5 command `0xF0`; `http` or `https` on port 80 or 443 only). Without a readable `WAY_OUT`, or without an answer, the request is refused. Redirects of the image fetch (at most 3) are judged per connection by the forwarder. The image fetch cannot load an `https` address written as a number (names work). Uses an `AuthMiddleware` to enforce `X-MCP-API-KEY` on `/sse`, `/messages/` and `/portal/*`; all of them are rejected with 401 when `PLAYWRIGHT_MCP_API_KEY` is not configured (fail closed). The app adds the key to its `/api/tools/portal/init` proxy call. The noVNC display on port 6080 is a separate listener that this check does not cover.
*   **Stealth:** Uses `playwright-stealth` and custom JS injection to scrub CDP leaks and spoof browser fingerprints.

## 🛠️ Usage & Conventions
*   **Session Management:** Sessions are stored in a global `_sessions` dict and automatically cleaned up after 5 minutes of inactivity.
*   **Detail Levels:** `visit_page_tool` supports `basic`, `standard`, and `deep` levels, adjusting noise reduction and scroll depth accordingly.
*   **Testing:** Run tests with `PYTHONPATH=. pytest playwright_mcp/tests/` in the service image (they need `playwright` and `playwright-stealth`, which the main venv does not have; see `docs/pitfalls.md`).

## 🛠️ Key Symbols/Exports
| Symbol | Purpose |
| :--- | :--- |
| `visit_page_tool` | One-shot page visit and markdown extraction. |
| `browser_start_session` | Initializes a persistent browser context for sequential actions. Takes a required `profile_id` (`[a-z0-9_-]{1,64}`, else `{"error": "Invalid profile_id"}`): the profile lives in `playwright_data/profiles/<profile_id>`, one per user. With `attach_portal=true` and a running portal browser it attaches to the portal over CDP instead (the app sets this only for the admin). The former shared `default_profile` is retired; its saved logins are not migrated. |
| `browser_click` / `browser_type` | Interaction tools for active sessions. |
| `browser_read_page` | Extracts markdown from the current state of a session. |
| `fetch_and_encode_image_tool` | Downloads an image and returns it as a base64 data URI. |
| `is_safe_web_url` | Async: whether the way out allows an address. |
