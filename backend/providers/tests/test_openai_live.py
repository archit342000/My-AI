"""
Live smoke test against a real OpenAI-compatible API. Skipped unless `OPENAI_API_KEY` is set (no key in CI).

An opt-in exception to the no-network rule in `docs/standards/testing.md`: one plain streamed turn with usage, through
`OpenAITarget`. The model comes from `OPENAI_SMOKE_MODEL` (default `gpt-4o-mini`) and the address from `OPENAI_SMOKE_BASE_URL`
(default `https://api.openai.com`). The key is never printed.
"""
import json

import httpx
import pytest

from backend.config import get_secret
from backend.providers import openai_compat
from backend.providers.routing import OpenAITarget

KEY = get_secret("OPENAI_API_KEY")
MODEL = get_secret("OPENAI_SMOKE_MODEL", "gpt-4o-mini")
BASE_URL = get_secret("OPENAI_SMOKE_BASE_URL", "https://api.openai.com")

pytestmark = pytest.mark.skipif(not KEY, reason="OPENAI_API_KEY is not set")


@pytest.mark.anyio
async def test_a_plain_streamed_turn_returns_text_and_usage():
    target = OpenAITarget(provider_name="OpenAI", url=openai_compat.build_url(BASE_URL), upstream_model=MODEL, base_url=BASE_URL,
                          headers=openai_compat.build_headers(KEY), _key=KEY)
    body = target.prepare({"model": MODEL, "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                           "stream": True, "max_tokens": 20})
    text = ""
    async with httpx.AsyncClient(timeout=60) as client:
        async with client.stream("POST", target.url, headers=target.headers, json=body) as response:
            assert response.status_code == 200, f"status {response.status_code}"
            async for line in target.lines(response):
                if line.startswith("data: {"):
                    for choice in json.loads(line[6:]).get("choices") or []:
                        text += (choice.get("delta") or {}).get("content") or ""
    assert text.strip()
    assert target.usage and target.usage["prompt_tokens"] > 0 and target.usage["completion_tokens"] > 0
