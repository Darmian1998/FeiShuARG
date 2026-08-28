import unittest
from types import SimpleNamespace

from src.application.lifecycle import (
    build_lifecycle_decision_context,
    execute_lifecycle_request,
    render_lifecycle_progress,
    render_lifecycle_result,
)
from src.application.player_exit import PlayerExitResult
from src.cleanup import ResetResult
from src.commands import LifecycleRequest


class FakeLifecycleStore:
    def __init__(
        self,
        *,
        role="user",
        running=True,
        owner_open_id="ou_owner",
        draft=False,
    ) -> None:
        self.role = role
        self.scene = (
            {
                "session_id": "s1",
                "owner_open_id": owner_open_id,
                "title": "测试世界",
            }
            if running
            else None
        )
        self.owned = (
            {"session_id": "s1", "owner_open_id": "ou_test"}
            if running and owner_open_id == "ou_test"
            else None
        )
        self.draft = (
            {
                "draft_id": "d1",
                "status": "collecting",
                "turn_count": 2,
                "brief_json": {
                    "theme": "保留的世界",
                    "_creation_convergence": {"missing_count": 1},
                    "_low_progress_count": 1,
                },
                "conversation_json": [
                    {"role": "user", "content": "第一轮"},
                    {"role": "assistant", "content": "第二轮"},
                ],
                "last_question": "还要补什么？",
            }
            if draft
            else None
        )
        self.memory_clears = []
        self.cancel_calls = 0
        self.pending_clears = 0

    def private_scene_context(self, open_id):
        return self.scene

    def latest_running_session(self, open_id):
        return self.owned

    def system_role(self, app_id, open_id):
        return self.role

    def active_world_draft(self, open_id):
        return self.draft

    def cancel_world_drafts(self, open_id):
        self.cancel_calls += 1
        self.draft = None
        return 1

    def clear_pending_interaction(self, app_id, open_id):
        self.pending_clears += 1

    def clear_dialog_memory(self, app_id, open_id, scope_key=None):
        self.memory_clears.append((app_id, open_id, scope_key))
        return 2

    def update_world_draft(
        self,
        draft_id,
        *,
        status,
        turn_count,
        brief,
        conversation,
        last_question,
    ):
        self.draft.update(
            status=status,
            turn_count=turn_count,
            brief_json=brief,
            conversation_json=conversation,
            last_question=last_question,
        )

    def lifecycle_session_context(self, open_id):
        if self.scene is None:
            return None
        return {
            **self.scene,
            "participant_status": "active",
            "session_status": "running",
        }


class LifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = SimpleNamespace(app_id="cli_test")
        self.gateway = object()

    def test_non_admin_cannot_reset_running_game(self) -> None:
        store = FakeLifecycleStore(role="user", running=True)
        reset_calls = []

        outcome = execute_lifecycle_request(
            self.settings,
            store,
            self.gateway,
            "ou_test",
            LifecycleRequest(reset_state=True),
            reset_fn=lambda *args, **kwargs: reset_calls.append(args),
        )

        self.assertEqual(reset_calls, [])
        self.assertFalse(outcome.reset_performed)
        self.assertIn("系统管理员", outcome.text)

    def test_compound_request_receipt_lists_every_recognized_action(self) -> None:
        request = LifecycleRequest(exit_game=True, reset_state=True)
        progress = render_lifecycle_progress(request)
        result = render_lifecycle_result(
            request,
            SimpleNamespace(text="已经收好了。"),
        )

        self.assertIn("离开这一局", progress)
        self.assertIn("临时群和线索", progress)
        self.assertIn("退出当前游戏或创建流程", result)
        self.assertIn("重置并清理游戏状态", result)
        self.assertNotIn("已识别操作", progress)
        self.assertNotIn("正在按顺序处理", progress)
        self.assertIn("处理好了", result)
        self.assertIn("已经收好了", result)

    def test_mini_context_contains_safe_state_and_previous_system_result(self) -> None:
        store = FakeLifecycleStore(
            role="admin",
            running=True,
            owner_open_id="ou_test",
        )
        context = build_lifecycle_decision_context(
            self.settings,
            store,
            "ou_test",
            [
                {"role": "user", "content": "先退出"},
                {
                    "role": "assistant",
                    "content": "你已经退出，整局仍在运行。",
                    "intent": "exit_game",
                },
            ],
        )

        self.assertTrue(context["has_running_session"])
        self.assertTrue(context["is_session_organizer"])
        self.assertEqual(context["requester_system_role"], "admin")
        self.assertEqual(context["participant_status"], "active")
        self.assertEqual(context["previous_system_user_message"], "先退出")
        self.assertIn("整局仍在运行", context["previous_system_result"])
        self.assertNotIn("session_id", context)
        self.assertNotIn("game_plan", context)

    def test_non_admin_compound_request_exits_but_does_not_reset(self) -> None:
        store = FakeLifecycleStore(role="user", running=True)
        reset_calls = []
        exit_calls = []

        def exit_fn(settings, open_id, **kwargs):
            exit_calls.append(open_id)
            return PlayerExitResult(
                exited=True,
                session_id="s1",
                title="测试世界",
                role_id="role1",
            )

        outcome = execute_lifecycle_request(
            self.settings,
            store,
            self.gateway,
            "ou_test",
            LifecycleRequest(exit_game=True, reset_state=True),
            reset_fn=lambda *args, **kwargs: reset_calls.append(args),
            exit_fn=exit_fn,
        )

        self.assertEqual(reset_calls, [])
        self.assertEqual(exit_calls, ["ou_test"])
        self.assertTrue(outcome.exited)
        self.assertIn("已经退出", outcome.text)
        self.assertIn("没有修改本局状态", outcome.text)

    def test_admin_can_reset_current_running_session_owner(self) -> None:
        store = FakeLifecycleStore(
            role="admin",
            running=True,
            owner_open_id="ou_host",
        )
        reset_owners = []

        def reset_fn(settings, owner_open_id, **kwargs):
            reset_owners.append(owner_open_id)
            return ResetResult(
                session_id="s1",
                cancelled_drafts=0,
                cleaned_resources=4,
                dissolved_chats=1,
                deleted_documents=2,
            )

        outcome = execute_lifecycle_request(
            self.settings,
            store,
            self.gateway,
            "ou_admin",
            LifecycleRequest(reset_state=True),
            reset_fn=reset_fn,
        )

        self.assertEqual(reset_owners, ["ou_host"])
        self.assertTrue(outcome.reset_performed)
        self.assertIn("旧游戏群已解散", outcome.text)
        self.assertIn("2 份临时文档已删除", outcome.text)
        self.assertIn("可能仍在消息列表保留只读历史", outcome.text)

    def test_exit_and_reset_conversation_combines_both_personal_actions(self) -> None:
        store = FakeLifecycleStore(role="user", running=True)

        outcome = execute_lifecycle_request(
            self.settings,
            store,
            self.gateway,
            "ou_test",
            LifecycleRequest(exit_game=True, reset_conversation=True),
            exit_fn=lambda *args, **kwargs: PlayerExitResult(
                exited=True,
                session_id="s1",
                title="测试世界",
                role_id="role1",
            ),
        )

        self.assertTrue(outcome.exited)
        self.assertEqual(outcome.conversation_rows_cleared, 2)
        self.assertEqual(
            store.memory_clears,
            [("cli_test", "ou_test", None)],
        )
        self.assertIn("不会再参考你先前的聊天内容", outcome.text)
        self.assertIn("飞书里已经发送的消息仍然保留", outcome.text)

    def test_reset_conversation_forgets_creation_chat_but_keeps_world_state(self) -> None:
        store = FakeLifecycleStore(running=False, draft=True)

        outcome = execute_lifecycle_request(
            self.settings,
            store,
            self.gateway,
            "ou_test",
            LifecycleRequest(reset_conversation=True),
        )

        self.assertEqual(outcome.conversation_rows_cleared, 4)
        self.assertEqual(store.draft["conversation_json"], [])
        self.assertEqual(store.draft["turn_count"], 0)
        self.assertIsNone(store.draft["last_question"])
        self.assertEqual(store.draft["brief_json"]["theme"], "保留的世界")
        self.assertNotIn("_creation_convergence", store.draft["brief_json"])


if __name__ == "__main__":
    unittest.main()
