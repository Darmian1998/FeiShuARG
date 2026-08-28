import unittest

from src.message_boundary import (
    is_action_help_request,
    is_plausible_game_message,
    obvious_external_reply,
)


CONTEXT = {
    "session_title": "回声号",
    "current_scene": "bridge",
    "role": {
        "id": "navigator",
        "name": "导航员",
        "public_identity": "负责航线",
        "goal": "决定是否改道",
    },
    "known_clues": [{"id": "C01", "title": "未来日志"}],
    "allowed_actions": [{"action": "investigate", "target": "flight_log"}],
    "available_npcs": [{"id": "captain", "name": "林默舰长"}],
}


class MessageBoundaryTests(unittest.TestCase):
    def test_explicit_external_requests_are_caught_without_model(self):
        self.assertIsNotNone(obvious_external_reply("帮我写一段 Python 代码"))
        self.assertIsNotNone(obvious_external_reply("今天天气怎么样"))

    def test_world_setting_is_not_mistaken_for_external_request(self):
        self.assertIsNone(obvious_external_reply("创建一个股票崩盘后的世界"))

    def test_game_language_and_context_terms_pass_gate(self):
        self.assertTrue(is_plausible_game_message("我想看看四周", CONTEXT))
        self.assertTrue(is_plausible_game_message("C01 是什么意思", CONTEXT))
        self.assertTrue(is_plausible_game_message("林默舰长可信吗", CONTEXT))
        self.assertTrue(is_plausible_game_message("继续前进", CONTEXT))
        self.assertTrue(is_plausible_game_message("前往下一个场景", CONTEXT))

    def test_action_help_variants_share_one_semantic_parser(self):
        for message in (
            "我还能干什么",
            "我现在还能做什么",
            "接下来干嘛",
            "下一步呢",
            "然后怎么办",
            "我现在怎么办",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_action_help_request(message))
                self.assertTrue(is_plausible_game_message(message, CONTEXT))

    def test_unrelated_small_talk_does_not_pass_gate(self):
        self.assertFalse(is_plausible_game_message("晚饭吃什么", CONTEXT))
        self.assertFalse(is_plausible_game_message("为什么天空是蓝色的", CONTEXT))

    def test_real_world_word_can_still_be_an_in_world_action(self):
        self.assertTrue(
            is_plausible_game_message("帮我给林默舰长写一封邮件", CONTEXT)
        )


if __name__ == "__main__":
    unittest.main()
