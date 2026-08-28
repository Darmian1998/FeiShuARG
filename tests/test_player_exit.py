import unittest

from src.application.player_exit import exit_current_game, render_player_exit_reply


class FakeExitStore:
    def __init__(self, session=True) -> None:
        self.session = (
            {
                "session_id": "s1",
                "title": "回声号",
                "owner_open_id": "ou_test",
                "role_id": "navigator",
            }
            if session
            else None
        )
        self.finished = []
        self.cleaned = []

    def begin_player_exit(self, open_id):
        return self.session

    def session_resources(self, session_id):
        return [
            {
                "id": 1,
                "resource_type": "doc_permission",
                "resource_id": "doc:ou_test",
                "metadata": {"document_id": "doc", "open_id": "ou_test"},
                "cleanup_status": "pending",
            },
            {
                "id": 2,
                "resource_type": "chat",
                "resource_id": "chat",
                "metadata": {},
                "cleanup_status": "pending",
            },
        ]

    def mark_resource_cleaned(self, resource_id, status):
        self.cleaned.append((resource_id, status))

    def finish_player_exit(self, session_id, open_id):
        self.finished.append((session_id, open_id))


class FakeExitGateway:
    def __init__(self) -> None:
        self.calls = []

    def revoke_document_access(self, document_id, open_id):
        self.calls.append(("revoke", document_id, open_id))

    def remove_chat_members(self, chat_id, open_ids):
        self.calls.append(("remove", chat_id, open_ids))


class FailingExitGateway(FakeExitGateway):
    def remove_chat_members(self, chat_id, open_ids):
        raise RuntimeError("temporary failure")


class PlayerExitTests(unittest.TestCase):
    def test_exit_hands_role_to_agent_and_removes_access(self) -> None:
        store = FakeExitStore()
        gateway = FakeExitGateway()
        result = exit_current_game(
            object(), "ou_test", store=store, gateway=gateway
        )

        self.assertTrue(result.exited)
        self.assertEqual(result.pending_cleanup, [])
        self.assertEqual(store.finished, [("s1", "ou_test")])
        self.assertEqual(store.cleaned, [(1, "cleaned")])
        self.assertEqual(
            gateway.calls,
            [
                ("revoke", "doc", "ou_test"),
                ("remove", "chat", ["ou_test"]),
            ],
        )

    def test_exit_without_running_game_is_safe(self) -> None:
        result = exit_current_game(
            object(),
            "ou_test",
            store=FakeExitStore(session=False),
            gateway=FakeExitGateway(),
        )
        self.assertFalse(result.exited)

    def test_exit_reply_does_not_require_another_fixed_command(self) -> None:
        result = exit_current_game(
            object(),
            "ou_test",
            store=FakeExitStore(),
            gateway=FakeExitGateway(),
        )
        text = render_player_exit_reply(result)
        self.assertIn("已经退出", text)
        self.assertNotIn("回复", text)
        self.assertNotIn("退出当前游戏", text)

    def test_partial_cleanup_keeps_exit_retryable(self) -> None:
        store = FakeExitStore()
        result = exit_current_game(
            object(), "ou_test", store=store, gateway=FailingExitGateway()
        )
        self.assertTrue(result.exited)
        self.assertTrue(result.pending_cleanup)
        self.assertEqual(store.finished, [])
