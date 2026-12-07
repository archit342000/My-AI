import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from backend.mcp_client import MCPClient

@pytest.fixture
def mock_sse():
    with patch('backend.mcp_client.sse_client') as mock:
        # mock is an async context manager
        mock.return_value.__aenter__.return_value = (AsyncMock(), AsyncMock())
        yield mock

@pytest.fixture
def mock_session():
    with patch('backend.mcp_client.ClientSession') as mock:
        mock_inst = mock.return_value
        mock_inst.__aenter__.return_value = mock_inst
        mock_inst.initialize = AsyncMock()
        mock_inst.list_tools = AsyncMock()
        mock_inst.call_tool = AsyncMock()
        yield mock_inst

@pytest.mark.anyio
async def test_mcp_client_connect(mock_sse, mock_session):
    client = MCPClient(server_url="http://mock-server")
    with patch('backend.mcp_client.get_secret', return_value="test-key"):
        await client.connect()
        assert client.session is not None
        mock_session.initialize.assert_called_once()

@pytest.mark.anyio
async def test_mcp_client_execute_tool_success(mock_sse, mock_session):
    client = MCPClient(server_url="http://mock-server")
    mock_session.call_tool.return_value = "tool-result"
    
    with patch('backend.mcp_client.get_secret', return_value="test-key"):
        res = await client.execute_tool("my_tool", {"arg": 1})
        assert res == "tool-result"
        mock_session.call_tool.assert_called_with("my_tool", {"arg": 1})

@pytest.mark.anyio
async def test_mcp_client_execute_tool_retry(mock_sse, mock_session):
    client = MCPClient(server_url="http://mock-server")
    # Fail first, then succeed
    mock_session.call_tool.side_effect = [Exception("fail"), "success"]
    
    with patch('backend.mcp_client.get_secret', return_value="test-key"):
        res = await client.execute_tool("my_tool", {})
        assert res == "success"
        assert mock_session.call_tool.call_count == 2

@pytest.mark.anyio
async def test_mcp_client_connect_retry_cleanup(mock_sse, mock_session):
    client = MCPClient(server_url="http://mock-server")
    # Force sse_client context manager entry to fail first, then succeed
    mock_sse.side_effect = [Exception("network down"), mock_sse.return_value]
    
    with patch('backend.mcp_client.get_secret', return_value="test-key"), \
         patch.object(client, '_close_and_reset_state', wraps=client._close_and_reset_state) as mock_cleanup:
        await client.connect()
        assert client.session is not None
        mock_cleanup.assert_called()


def test_portal_vnc_auth_header_is_a_basic_credential_with_the_key():
    import base64
    from backend.mcp_client import portal_vnc_auth_header
    with patch("backend.mcp_client.get_secret", return_value="s3cret"):
        header = portal_vnc_auth_header()
    assert header == {"Authorization": "Basic " + base64.b64encode(b"portal:s3cret").decode()}


def test_portal_vnc_auth_header_is_empty_without_a_key():
    from backend.mcp_client import portal_vnc_auth_header
    for key in ("", None):
        with patch("backend.mcp_client.get_secret", return_value=key):
            assert portal_vnc_auth_header() == {}


# --- per-user MCP definitions (stored metadata only) ---

def test_get_user_mcp_definitions_returns_only_the_callers_clean_live_definitions_and_opens_no_client():
    import json
    from backend import mcp_client
    from backend.database.wrapper.tests.sync_helpers import migrated_db
    with migrated_db() as wrapper, patch("backend.mcp_client.db", wrapper), patch("backend.mcp_client.MCPClient") as client_class:
        mine = wrapper.create_mcp_server("user-a", {"name": "Mine", "url": "https://h/sse", "args": ["-y"]})
        gone = wrapper.create_mcp_server("user-a", {"name": "Gone", "url": "https://h/gone"})
        wrapper.create_mcp_server("user-b", {"name": "Theirs", "url": "https://h/theirs"})
        wrapper.delete_mcp_server("user-a", gone["uuid"])
        from backend.database.db_layer import make_connection
        conn = make_connection()
        conn.execute("UPDATE mcp_servers SET command = 'npx --token', args = ? WHERE uuid = ?", (json.dumps(["zq-SECRET"]), mine["uuid"]))
        conn.commit()
        conn.close()
        assert mcp_client.get_user_mcp_definitions("user-a") == [
            {"uuid": mine["uuid"], "name": "Mine", "url": "https://h/sse", "command": None, "args": [], "enabled": True}]
        client_class.assert_not_called()


def test_nothing_but_the_routes_and_mcp_client_reads_user_definitions():
    """The getters return stored, unsanitised text; only the routes, `mcp_client` and the mixins' own tests may call them."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    allowed = {"backend/user_data/router.py", "backend/mcp_client.py", "backend/database/wrapper/mcp_server_ops.py",
               "backend/database/wrapper/user_settings_ops.py", "backend/database/db_wrapper.py"}
    pattern = re.compile(r"\b(list_mcp_servers|get_mcp_server|get_user_settings)\b")
    offenders = []
    for path in [root / "app.py", *(root / "backend").rglob("*.py")]:
        rel = path.relative_to(root).as_posix()
        if "/tests/" in rel or rel in allowed or rel.endswith("conftest.py"):
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            offenders.append(rel)
    assert offenders == []
