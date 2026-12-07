"""Tests for `backend/sync/server_hooks.py`: the two thin bridges to the chat router and the task manager."""
from unittest.mock import patch

from backend.sync import server_hooks


def test_delete_chat_fully_calls_the_web_delete_path_and_returns_its_result():
    with patch("backend.sync.server_hooks._delete_chat_fully", return_value=True) as delete:
        assert server_hooks.delete_chat_fully("c1") is True
    delete.assert_called_once_with("c1")
    with patch("backend.sync.server_hooks._delete_chat_fully", return_value=False):
        assert server_hooks.delete_chat_fully("c1") is False


def test_turn_running_asks_the_task_manager_about_the_rest_id():
    with patch.object(server_hooks.task_manager, "is_turn_busy", return_value=True) as busy:
        assert server_hooks.turn_running("legacy-1") is True
    busy.assert_called_once_with("legacy-1")
    with patch.object(server_hooks.task_manager, "is_turn_busy", return_value=False):
        assert server_hooks.turn_running("c1") is False
