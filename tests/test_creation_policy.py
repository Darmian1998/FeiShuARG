import unittest

from src.application.creation_policy import (
    MAX_FREE_DESCRIPTION_CHARS,
    creation_input_has_actionable_hook,
    creation_input_supports_model_proposal,
    quick_check_creation_input,
    estimate_text_tokens,
)


class CreationInputPolicyTests(unittest.TestCase):
    def test_rich_world_description_is_not_limited_to_one_sentence(self) -> None:
        text = (
            "城市漂浮在云层上，居民必须定期交出一段记忆才能保留居住资格。\n"
            "最近，被交出的记忆开始出现在陌生人的梦里。希望整体偏温柔科幻。"
        )

        self.assertEqual(quick_check_creation_input(text).outcome, "allow")

    def test_safety_exclusions_are_not_treated_as_unsafe_requests(self) -> None:
        result = quick_check_creation_input("不要出现血腥、色情内容和现实宗教冲突")

        self.assertEqual(result.outcome, "allow")

    def test_obvious_unsafe_request_is_blocked_without_semantic_model(self) -> None:
        result = quick_check_creation_input("设计一个以血腥虐杀为核心的世界")

        self.assertEqual(result.outcome, "blocked")
        self.assertEqual(result.category, "graphic_violence")

    def test_large_paragraph_is_bounded_without_one_sentence_rule(self) -> None:
        result = quick_check_creation_input("世界" * (MAX_FREE_DESCRIPTION_CHARS + 1))

        self.assertEqual(result.outcome, "too_long")

    def test_token_estimate_is_conservative_for_chinese_and_compact_for_ascii(self) -> None:
        self.assertGreaterEqual(estimate_text_tokens("天空为什么这么蓝"), 8)
        self.assertLess(estimate_text_tokens("a" * 100), 60)

    def test_theme_only_is_not_actionable_without_anomaly_or_delegation(self) -> None:
        self.assertFalse(creation_input_has_actionable_hook("我想玩魔兽世界"))
        self.assertFalse(creation_input_has_actionable_hook("赛博朋克世界"))
        self.assertTrue(
            creation_input_has_actionable_hook("魔兽世界里最近所有传送门都失控了")
        )
        self.assertTrue(creation_input_has_actionable_hook("魔兽世界，你帮我想一个异常"))

    def test_world_and_role_can_ground_a_model_proposed_incident(self) -> None:
        self.assertFalse(creation_input_supports_model_proposal("我想玩魔兽世界"))
        self.assertTrue(
            creation_input_supports_model_proposal(
                "我想玩单人的魔兽世界游戏，然后我出生在卡利姆多，是一个暗夜精灵"
            )
        )


if __name__ == "__main__":
    unittest.main()
