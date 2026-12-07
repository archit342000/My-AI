# backend/inference
**Role:** Provides a unified interface for interacting with LLM APIs, handling chat completions, streaming responses, and embeddings while managing request serialization and model lifecycle.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `__init__.py` | Package entry point and export aggregator. | `InferenceEngine`, `ManualChunkEmitter` |
| `emitter.py` | Simulates SSE streaming for system-generated content. | `ManualChunkEmitter` |
| `engine.py` | Core singleton for LLM and embedding requests; chat and stream go through the routing target, embeddings stay on the proxy. | `InferenceEngine`, `AsyncMPSemaphore` |

## 🧩 Architectural Context
*   **Dependencies:**
    - `httpx`: Underlying engine for asynchronous HTTP communication.
    - `backend.config`: Configuration for server endpoints, API keys, and timeouts.
    - `backend.logging`: Auditing and performance tracking for all LLM calls.
    - `backend.models`: Interaction with the model lifecycle management system.
*   **Flow:**
    1. **Dispatch:** Components (e.g., `ChatHandler`) call `InferenceEngine.stream()` or `chat()`.
    2. **Synchronization:** The engine acquires a cross-process semaphore to enforce parallelism limits.
    3. **Pre-flight:** It ensures the requested model is loaded on the target server.
    4. **Normalization:** Messages are normalized to standard formats. A stored assistant message may carry `anthropic_thinking` (signed thinking blocks): it is kept through normalization (`None` and empty mean absence; any other value on a non-assistant message, or a non-list, raises `ValueError`) so the Anthropic target can replay it. The LLM log gets a copy with signatures replaced by a length marker.
    5. **Routing:** `resolve_chat_target` (`backend/providers/routing.py`) turns the model into a target once per call. llama.cpp models, and any model the provider registry does not know, go to the proxy unchanged; a model of an `openai` or `anthropic` provider goes straight to that provider with the server-held key (Anthropic requests are translated and its events turned into OpenAI chunks inside the target, `backend/providers/anthropic_target.py`). The engine only calls the target's methods and never branches on a provider kind.
    6. **Execution:** Performs the HTTP request and processes the result. Provider failures become `ProviderError`s (fixed sentences naming the provider, never the key); a non-retryable one is raised at once, a retryable one follows the usual retry count (a failure while resolving the target, such as a DNS timeout in the address check, is raised on the first attempt and not retried).
    7. **Token Interception (App-Side Parsing):** The engine routes raw text through the `inference_proxy/parsers` module. Based on model signatures, it strips `<think>` or `<|channel>thought` tags dynamically, segregating them into the UI-compatible `reasoning_content` stream.
    8. **Logging:** Records the transaction, including payloads and timing metadata.

## 🛠️ Usage & Conventions
*   **Patterns:** 
    - **Compaction windows:** `compression.py` reads the context window from `get_model_metadata` (the provider registry); a model without a tokenizer (`approximate_tokens`) is counted with a high character-based estimate, and an unknown window skips compaction.
    - **Singleton:** The `InferenceEngine` maintains shared state and configuration for the entire application.
    - **SSE Emulation:** `ManualChunkEmitter` allows agents to inject status events and content into the UI stream without making an LLM call.
    *   **Multimodal Handling:** Specifically handles browser screenshots and image-based context injection for vision-capable models.
    *   **Performance:** Uses an `AsyncMPSemaphore` to share concurrency limits across multiple Gunicorn workers without blocking individual asyncio event loops.
    *   **Testing:**
        - **Local:** Unit tests in `tests/` ensure strict compliance with the 1:1 exhaustive testing rule. `engine.py` tests include a background threaded `http.server` acting as a mock `llama.cpp` server to simulate real API streaming, embedding behaviors, and inference errors natively.
        - **Run Command:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" ./venv/bin/python3 -m pytest backend/inference/tests/`
