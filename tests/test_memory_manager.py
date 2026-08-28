import unittest

from src.application.memory import MemoryManager


class MemoryManagerTests(unittest.TestCase):
    def test_short_messages_are_not_limited_to_fixed_turn_count(self):
        messages = [
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"短句{index}"}
            for index in range(14)
        ]
        selected = MemoryManager.select_messages(
            messages,
            query="继续",
            token_budget=300,
        )
        self.assertGreater(len(selected), 8)

    def test_relevant_old_memory_can_beat_irrelevant_recent_memory(self):
        messages = [
            {"role": "user", "content": "未来警告来自十分钟后的我"},
            {"role": "assistant", "content": "已经记下这个设定"},
        ] + [
            {"role": "user", "content": f"无关闲聊内容{index}"}
            for index in range(20)
        ]
        selected = MemoryManager.select_messages(
            messages,
            query="未来警告是谁发来的",
            token_budget=120,
        )
        self.assertTrue(
            any("十分钟后的我" in item["content"] for item in selected)
        )

    def test_confirmed_intent_is_preserved_by_importance(self):
        messages = [
            {"role": "user", "content": "介绍一下玩法"},
            {
                "role": "assistant",
                "content": "已经介绍模板玩法",
                "intent": "game_modes",
            },
        ] + [
            {"role": "user", "content": "普通消息" * 10}
            for _ in range(12)
        ]
        selected = MemoryManager.select_messages(
            messages,
            query="那具体呢",
            token_budget=150,
        )
        self.assertTrue(any(item.get("intent") == "game_modes" for item in selected))

    def test_context_respects_token_budget(self):
        messages = [
            {"role": "user", "content": "很长的内容" * 50}
            for _ in range(5)
        ]
        selected = MemoryManager.select_messages(
            messages,
            query="内容",
            token_budget=250,
        )
        self.assertLessEqual(
            sum(MemoryManager.estimate_tokens(item) for item in selected),
            250,
        )

    def test_routing_projection_keeps_intent_but_removes_private_content(self):
        projected = MemoryManager.project_for_routing(
            [
                {"role": "user", "content": "C01 说明我是未来的人"},
                {
                    "role": "assistant",
                    "content": "你的秘密身份来自未来",
                    "intent": "scene",
                },
            ]
        )

        self.assertEqual(projected[0]["intent"], "scene")
        self.assertNotIn("C01", str(projected))
        self.assertNotIn("未来", str(projected))


if __name__ == "__main__":
    unittest.main()
