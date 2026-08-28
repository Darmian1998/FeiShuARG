import unittest

from src.application.historical_cleanup import resolve_finished_session_cleanup
from src.reset_cards import (
    build_historical_cleanup_confirmation_card,
    build_historical_cleanup_many_confirmation_card,
    build_historical_cleanup_selection_card,
)


class FakeFinishedStore:
    def finished_sessions_for_owner(self, owner_open_id, *, limit=20):
        return [
            {
                "session_id": "old_soul_village",
                "title": "圣魂村的变异武魂传承",
                "status": "finished",
            },
            {
                "session_id": "other_finished",
                "title": "雾港午夜电台",
                "status": "finished",
            },
        ]


class HistoricalCleanupTests(unittest.TestCase):
    def test_named_cleanup_resolves_only_the_finished_session_in_the_message(self):
        target = resolve_finished_session_cleanup(
            FakeFinishedStore(),
            "ou_owner",
            "清除那个圣魂村的游戏",
        )

        self.assertIsNotNone(target)
        self.assertEqual(len(target.candidates), 1)
        self.assertEqual(target.candidates[0].session_id, "old_soul_village")
        self.assertEqual(target.candidates[0].title, "圣魂村的变异武魂传承")

    def test_non_cleanup_story_message_is_not_consumed(self):
        target = resolve_finished_session_cleanup(
            FakeFinishedStore(),
            "ou_owner",
            "前往圣魂村调查武魂异常",
        )
        self.assertIsNone(target)

    def test_ambiguous_cleanup_returns_candidates_instead_of_guessing(self):
        resolution = resolve_finished_session_cleanup(
            FakeFinishedStore(),
            "ou_owner",
            "清除这些历史游戏",
        )

        self.assertEqual(len(resolution.candidates), 2)
        self.assertFalse(resolution.clear_all)

    def test_explicit_all_cleanup_can_target_the_whole_matching_category(self):
        resolution = resolve_finished_session_cleanup(
            FakeFinishedStore(),
            "ou_owner",
            "清除全部这一类游戏",
        )

        self.assertEqual(len(resolution.candidates), 2)
        self.assertTrue(resolution.clear_all)

    def test_confirmation_card_explains_session_isolation(self):
        card = build_historical_cleanup_confirmation_card(
            session_id="old_soul_village",
            title="圣魂村的变异武魂传承",
        )
        text = str(card)
        self.assertIn("只处理这一个已结束的 Session", text)
        self.assertIn("当前运行中的游戏", text)
        self.assertIn("old_soul_village", text)

        resolution = resolve_finished_session_cleanup(
            FakeFinishedStore(),
            "ou_owner",
            "清除这些历史游戏",
        )
        selection = str(build_historical_cleanup_selection_card(resolution.candidates))
        self.assertIn("选择要清理的历史游戏", selection)
        self.assertIn("old_soul_village", selection)

        batch = str(
            build_historical_cleanup_many_confirmation_card(resolution.candidates)
        )
        self.assertIn("确认全部清理", batch)
        self.assertIn("other_finished", batch)


if __name__ == "__main__":
    unittest.main()
