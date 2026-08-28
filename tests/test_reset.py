import unittest

from src.cleanup import (
    cleanup_finished_session,
    cleanup_running_session_for_replacement,
    reset_current_state,
)


class FakeResetStore:
    def __init__(self) -> None:
        self.session = {
            "session_id": "s1",
            "owner_open_id": "ou_test",
            "status": "finished",
        }
        self.marked = []
        self.session_status = None
        self.cancel_calls = 0
        self.clear_pending_calls = 0

    def cancel_world_drafts(self, owner_open_id):
        self.cancel_calls += 1
        return 1

    def clear_pending_interaction(self, app_id, owner_open_id):
        self.clear_pending_calls += 1

    def latest_running_session(self, owner_open_id):
        return self.session

    def session_by_id(self, session_id):
        return self.session if self.session and self.session["session_id"] == session_id else None

    def session_resources(self, session_id):
        return [
            {
                "id": 4,
                "resource_type": "chat_tab",
                "resource_id": "tab_1",
                "metadata": {"chat_id": "chat", "document_id": "doc"},
                "cleanup_status": "pending",
            },
            {
                "id": 1,
                "resource_type": "doc_permission",
                "resource_id": "doc:ou_test",
                "metadata": {"document_id": "doc", "open_id": "ou_test"},
                "cleanup_status": "pending",
            },
            {
                "id": 2,
                "resource_type": "docx",
                "resource_id": "doc",
                "metadata": {},
                "cleanup_status": "pending",
            },
            {
                "id": 3,
                "resource_type": "chat",
                "resource_id": "chat",
                "metadata": {},
                "cleanup_status": "pending",
            },
        ]

    def mark_resource_cleaned(self, resource_id, status):
        self.marked.append((resource_id, status))

    def mark_session_cleaned(self, session_id, status="cleaned"):
        self.session_status = status
        self.session = None


class FakeGateway:
    def __init__(self) -> None:
        self.calls = []

    def revoke_document_access(self, document_id, open_id):
        self.calls.append(("revoke", document_id, open_id))

    def delete_document(self, document_id):
        self.calls.append(("delete_doc", document_id))

    def delete_chat(self, chat_id):
        self.calls.append(("delete_chat", chat_id))

    def delete_chat_tabs(self, chat_id, tab_ids):
        self.calls.append(("delete_tabs", chat_id, tab_ids))


class ResetTests(unittest.TestCase):
    def test_reset_is_scoped_and_idempotent(self) -> None:
        store = FakeResetStore()
        gateway = FakeGateway()
        first = reset_current_state(
            type("Settings", (), {"app_id": "cli_test"})(),
            "ou_test",
            store=store,
            gateway=gateway,
        )
        second = reset_current_state(
            type("Settings", (), {"app_id": "cli_test"})(),
            "ou_test",
            store=store,
            gateway=gateway,
        )

        self.assertTrue(first.success)
        self.assertEqual(first.cleaned_resources, 4)
        self.assertEqual(first.dissolved_chats, 1)
        self.assertEqual(first.deleted_documents, 1)
        self.assertEqual(store.session_status, "reset")
        self.assertIsNone(second.session_id)
        self.assertEqual(
            gateway.calls,
            [
                ("delete_tabs", "chat", ["tab_1"]),
                ("revoke", "doc", "ou_test"),
                ("delete_doc", "doc"),
                ("delete_chat", "chat"),
            ],
        )

    def test_replacement_cleanup_preserves_ready_draft_and_pending_action(self):
        store = FakeResetStore()
        result = cleanup_running_session_for_replacement(
            type("Settings", (), {"app_id": "cli_test"})(),
            "ou_test",
            store=store,
            gateway=FakeGateway(),
        )

        self.assertTrue(result.success)
        self.assertEqual(result.cancelled_drafts, 0)
        self.assertEqual(store.cancel_calls, 0)
        self.assertEqual(store.clear_pending_calls, 0)
        self.assertEqual(store.session_status, "reset")

    def test_named_finished_cleanup_does_not_touch_current_draft_or_pending(self):
        store = FakeResetStore()

        result = cleanup_finished_session(
            type("Settings", (), {"app_id": "cli_test"})(),
            "ou_test",
            "s1",
            store=store,
            gateway=FakeGateway(),
        )

        self.assertTrue(result.success)
        self.assertEqual(result.session_id, "s1")
        self.assertEqual(store.cancel_calls, 0)
        self.assertEqual(store.clear_pending_calls, 0)
        self.assertEqual(store.session_status, "reset")


if __name__ == "__main__":
    unittest.main()
