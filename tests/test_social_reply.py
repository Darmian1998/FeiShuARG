import json
import unittest
from types import SimpleNamespace

from src.application.social_reply import (
    SocialReplyResult,
    SocialReplyService,
    render_social_fallback,
)


class FakeStructuredModel:
    def __init__(self, text):
        self.text = text
        self.calls = 0
        self.messages = None

    def invoke(self, messages):
        self.calls += 1
        self.messages = messages
        return {
            "parsed": SocialReplyResult(text=self.text),
            "parsing_error": None,
            "raw": SimpleNamespace(
                usage_metadata={
                    "input_tokens": 20,
                    "output_tokens": 8,
                    "total_tokens": 28,
                }
            ),
        }


class UsageLimitedStructuredModel:
    def invoke(self, messages):
        raise RuntimeError("code=SetLimitExceeded")


class SocialReplyTests(unittest.TestCase):
    def test_model_receives_only_minimal_social_envelope(self):
        model = FakeStructuredModel("听起来今天挺累的。先歇一会儿也好。")
        service = SocialReplyService(
            SimpleNamespace(social_reply_mode="model"),
            structured_model=model,
        )

        reply = service.reply(
            user_message="今天工作好累",
            phase="creation:creative",
        )

        payload = json.loads(model.messages[1].content)
        self.assertEqual(
            set(payload), {"surface", "message", "may_gently_return"}
        )
        self.assertEqual(payload["surface"], "creation")
        self.assertEqual(reply.text, "听起来今天挺累的。先歇一会儿也好。")
        self.assertFalse(reply.fallback_used)
        self.assertEqual(reply.usage.total_tokens, 28)

    def test_question_or_advice_falls_back_instead_of_opening_general_chat(self):
        model = FakeStructuredModel("你应该早点睡，要不要告诉我发生了什么？")
        service = SocialReplyService(
            SimpleNamespace(social_reply_mode="model"),
            structured_model=model,
        )

        reply = service.reply(user_message="今天好累", phase="playing")

        self.assertTrue(reply.fallback_used)
        self.assertEqual(reply.text, "听起来今天不太轻松。先缓一缓也好。")
        self.assertEqual(reply.usage.total_tokens, 28)

    def test_shadow_mode_validates_model_text_but_returns_fallback(self):
        model = FakeStructuredModel("听起来有点累。先歇一会儿也好。")
        service = SocialReplyService(
            SimpleNamespace(social_reply_mode="shadow"),
            structured_model=model,
        )

        reply = service.reply(user_message="今天好累", phase="playing")

        self.assertTrue(reply.fallback_used)
        self.assertEqual(reply.text, "听起来今天不太轻松。先缓一缓也好。")
        self.assertEqual(reply.generated_text, "听起来有点累。先歇一会儿也好。")
        self.assertEqual(reply.usage.total_tokens, 28)

    def test_template_mode_does_not_call_model(self):
        model = FakeStructuredModel("不应调用")
        service = SocialReplyService(
            SimpleNamespace(social_reply_mode="template"),
            structured_model=model,
        )

        reply = service.reply(user_message="谢谢", phase="lobby")

        self.assertEqual(reply.text, "不客气。")
        self.assertEqual(model.calls, 0)
        self.assertEqual(reply.usage.total_tokens, 0)

    def test_fallback_copy_avoids_backend_state_language(self):
        text = render_social_fallback("creation:creative", "今天有点烦")
        self.assertNotIn("草稿", text)
        self.assertNotIn("当前阶段", text)

    def test_usage_limit_uses_natural_deterministic_reply(self):
        service = SocialReplyService(
            SimpleNamespace(social_reply_mode="model"),
            structured_model=UsageLimitedStructuredModel(),
        )

        reply = service.reply(user_message="你好", phase="lobby")

        self.assertTrue(reply.fallback_used)
        self.assertTrue(reply.usage_limited)
        self.assertIn("即兴回应额度当前已经用完", reply.text)
        self.assertNotIn("SetLimitExceeded", reply.text)


if __name__ == "__main__":
    unittest.main()
