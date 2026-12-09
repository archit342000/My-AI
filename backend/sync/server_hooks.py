"""The two places sync push reaches into the rest of the server: deleting a chat the way the web does, and asking whether a turn runs."""
from backend.task_manager import task_manager


def delete_chat_fully(chat_id: str) -> bool:
    """
    Delete a chat through the full web path (stops its turn, removes files, RAG and task state, tombstones the rows).

    Returns:
        False when the chat's turn did not stop in time and the chat is intact.
    """
    # Imported here: backend.chat.router imports backend.sync (via files.blob_link), so a module-level import is a cycle.
    from backend.chat.router import _delete_chat_fully

    return bool(_delete_chat_fully(chat_id))


def turn_running(chat_id: str) -> bool:
    """Whether a turn runs on the chat or a send has claimed its turn (keyed by the chat's REST id, which is not always its uuid)."""
    return task_manager.is_turn_busy(chat_id)
