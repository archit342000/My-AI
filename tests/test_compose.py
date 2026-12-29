"""Guards docker/docker-compose.yml, read as text."""
import re
from pathlib import Path

COMPOSE = Path(__file__).resolve().parents[1] / "docker" / "docker-compose.yml"


def _service_block(name):
    """The lines of one service: from its two-space key to the next key at that depth or above."""
    found = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^ {{0,2}}[\w-]+:|\Z)", COMPOSE.read_text(encoding="utf-8"),
                      re.MULTILINE | re.DOTALL)
    return found.group(1) if found else None


def test_inference_proxy_is_not_published():
    """The proxy has no login, so only containers on secure-internal may reach it."""
    block = _service_block("inference-proxy")
    assert block is not None
    assert not re.search(r"^\s*ports:", block, re.MULTILINE)
    assert re.search(r"^\s*- secure-internal\s*$", block, re.MULTILINE)
