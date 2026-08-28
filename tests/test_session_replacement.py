import unittest

from src.application.session_replacement import (
    REPLACE_RUNNING_SESSION_INTERACTION,
    build_replacement_pending,
    load_replacement_pending,
    parse_replacement_confirmation,
    render_replacement_question,
)


class SessionReplacementTests(unittest.TestCase):
    def test_natural_confirmation_and_rejection_are_deterministic(self):
        for message in (
            "可以",
            "好的",
            "就这么办",
            "先清掉再开",
            "结束上一局再开始",
            "结束吧",
            "结束上一局吧",
            "结束这个游戏吧",
            "把状态重置一下，结束这个游戏",
            "关掉吧",
            "清掉吧",
            "上一局不要了",
            "那就把旧的收好，接着开这个",
            "再试一次",
        ):
            with self.subTest(message=message):
                self.assertEqual(
                    parse_replacement_confirmation(message), "confirm"
                )

        for message in ("不用", "先留着", "算了", "继续上一局"):
            with self.subTest(message=message):
                self.assertEqual(
                    parse_replacement_confirmation(message), "reject"
                )

    def test_questions_never_confirm_destructive_cleanup(self):
        for message in (
            "会删除什么？",
            "上一局还能恢复吗",
            "会有什么影响",
        ):
            with self.subTest(message=message):
                self.assertEqual(
                    parse_replacement_confirmation(message), "question"
                )

    def test_pending_slots_come_from_server_payload(self):
        payload = build_replacement_pending(
            ready_draft_id="draft1",
            ready_title="新世界",
            running_session_id="session1",
            running_title="上一局",
        )
        pending = load_replacement_pending(
            {
                "interaction_type": REPLACE_RUNNING_SESSION_INTERACTION,
                "payload_json": payload,
            }
        )

        self.assertEqual(pending.ready_draft_id, "draft1")
        self.assertEqual(pending.running_session_id, "session1")
        context = pending.decision_context()
        self.assertEqual(
            context["confirm_effect"],
            "结束并清理上一局，然后开始新世界",
        )
        self.assertIn("上一局", context["previous_question"])
        text = render_replacement_question(pending)
        self.assertIn("上一局", text)
        self.assertIn("新世界", text)
        self.assertNotIn("重置状态", text)

    def test_old_pending_payload_gets_safe_context_defaults(self):
        payload = build_replacement_pending(
            ready_draft_id="draft1",
            ready_title="新世界",
            running_session_id="session1",
            running_title="上一局",
        )
        payload.pop("previous_question")
        payload.pop("confirm_effect")
        payload.pop("reject_effect")

        pending = load_replacement_pending(
            {
                "interaction_type": REPLACE_RUNNING_SESSION_INTERACTION,
                "payload_json": payload,
            }
        )

        self.assertIn("上一局", pending.previous_question)
        self.assertIn("开始新世界", pending.confirm_effect)


if __name__ == "__main__":
    unittest.main()
