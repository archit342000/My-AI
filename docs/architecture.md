# Architecture

My-AI is a Flask application that orchestrates a local llama.cpp inference server or registered OpenAI-compatible and Anthropic providers,
a vector store, and isolated MCP tool containers behind a React chat UI (see `docs/frontend.md`).

## Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 19, TypeScript, Vite (`frontend/`); legacy vanilla UI kept at `/legacy/` for one release |
| Backend | Python 3.12, Flask |
| Inference | External llama.cpp server (OpenAI-compatible), reached through `inference_proxy`; models of registered OpenAI-compatible providers are called directly (`backend/providers/routing.py`) |
| Vector DB | ChromaDB |
| Storage | SQLite |

## Project boundaries

Inference is external. The llama.cpp server lives in a separate repository; hosted providers are third parties.

1. This codebase contains no logic for starting, managing, or deploying the inference server.
2. The app only consumes inference APIs: the llama.cpp server via URLs and keys in `secrets/`, and registered model providers via addresses and keys stored encrypted in the database.
3. Adding inference orchestration (Docker services, model loaders, and so on) here violates the architecture.

## Request flow

A browser request goes through Cloudflare Access (login, then a signed token), the tunnel and the shared `edge` network to
`app`. `authenticate_request` verifies the token and loads the user, a route's owner check (`backend/auth/ownership.py`) then
decides whether that user may touch the chat, file or workspace, and only then does the route or a background turn run (as that
user). `app` is the only service on `edge`; see "Deployment" in `docs/standards/security.md`. A signed-in phone takes a second path (next section).

## Sync hub and device auth

My-AI is the hub for the Android client: the server owns the data, the phone keeps a copy and syncs it (`docs/sync.md` is the protocol; `docs/sync-device.md` the device contract).

- **Data flow:** a phone pulls a user's changes (`GET /api/sync/pull`) and pushes what it did offline (`POST /api/sync/push`, divergent chat history becomes a fork). Attachments move as content-addressed blobs (`/api/sync/blobs/<sha256>`). Chats, messages, skills, personas, memories, settings and MCP definitions sync. MCP credentials, provider keys and instance settings never do. Tables: `docs/data.md`.
- **Turns:** a phone can start a turn on the server (`POST /v1/chat/completions`). It runs in the existing worker and finishes if the phone disconnects; the phone reads the result through pull.
- **Who the caller is:** both paths end at `authenticate_request` and a user.

| | Browser | Signed-in phone |
|---|---|---|
| Access | login, JWT with `email` | the phone's own service token (made at sign-in), JWT without `email`; its claim must match the device row |
| App identity | the user of that email | `Authorization: Bearer mai_dev_...` of a device row |
| Role | the account's | always `user` |
| Enrol by email sign-in, list, sign out a device | yes | no (`403`); it may sign itself out (`POST /api/devices/me/signout`) |

Setup of the per-phone service tokens: `docs/cloudflare-access.md`; release steps: `docs/deploy-sync.md`.

## Tool isolation (MCP)

External tools run in separate containers and are reached through the Model Context
Protocol: `tavily_mcp` (search), `playwright_mcp` (browsing/scraping) and
`code_runner_mcp` (the relay to the sandboxed code runner, `code_runner_runtime`, whose package installs go through the allowlisted proxy `pkg-proxy`). The browser goes out through a forwarder that refuses addresses at home. The Flask app is the orchestrator.

## Component map

| Path | Responsibility |
|------|----------------|
| `app.py` | Flask entry point, routes, WebSocket proxying |
| `backend/chat/` | Turn orchestration, prompt assembly, tool handling |
| `backend/tools/` | Tool catalog and agent implementations |
| `backend/database/` | SQLite access layer and caching (`db`) |
| `backend/file_system/` | Virtualized per-chat file system with versioning |
| `backend/files/` | Uploaded-file processing and extraction |
| `backend/inference/` | LLM and embedding API client; routes a chat model to llama.cpp or a provider |
| `backend/models/` | Model lifecycle and configuration; the `/api/models` list |
| `backend/providers/` | Provider registry: key encryption, the model-list contract, the admin `/api/providers` API (with the provider test and model refresh), chat routing, the OpenAI-compatible client and the Anthropic client (request translation, streaming, errors) |
| `backend/rag/` | Retrieval and vector store coordination |
| `backend/task_manager/` | Background task execution |
| `backend/user_data/` | A user's own settings and MCP server definitions (`/api/user`, never credentials; stored metadata, no server turn uses them) (`docs/user-data.md`); the pushed-content rules of skills, personas and memories (`content_validators.py`, `docs/sync-content.md`) |
| `backend/sync/` | Device sync routes (`/api/sync`): pull of a user's changes and push of a device's outbox with forks (`docs/sync.md`) |
| `backend/auth/` | Identity providers (Cloudflare Access JWT), current user, user CLI |
| `backend/logging/` | Structured event auditing |
| `backend/config.py` | The only place configuration is read (env and secrets) |
| `inference_proxy/` | Proxy in front of llama.cpp |
| `frontend/` | React SPA (`src/`), built to `frontend/dist/` |
| `static/` | Legacy vanilla UI, served at `/legacy/` (removed in a later release) |

Each component directory has a short `README.md` with its purpose and local constraints.

## Startup and resilience

- On startup the app reads `backend/config.py` and initializes shared singletons
  (`db`, task manager, RAG managers), and starts the worker that retries Access token deletions of signed-out phones
  (`backend/auth/access_token_cleanup.py`: now, then every `ACCESS_TOKEN_DELETE_RETRY_SECONDS`; one owner per token through a lease in the database).
- External calls (LLM, search, browsing) go through `backend/error_handling.py`
  (retry, jitter, circuit breaker).
- Secrets are read with `get_secret`, which works with Docker Secrets and environment variables. Provider API keys are stored encrypted in the database and read only by `backend/providers/crypto.py`.
