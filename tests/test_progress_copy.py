import unittest

from src.progress_copy import (
    INTENT_PROGRESS_COPY,
    PROGRESS_COPY,
    intent_progress_copy,
    progress_copy,
)


class ProgressCopyTests(unittest.TestCase):
    def test_each_phase_has_specific_human_readable_copy(self) -> None:
        self.assertIn("世界", progress_copy("creating"))
        self.assertIn("线索", progress_copy("playing_scene"))
        self.assertIn("玩法", progress_copy("lobby"))
        self.assertIn("游戏群", progress_copy("deploying"))

    def test_plain_loading_placeholder_is_not_used(self) -> None:
        for text in [*PROGRESS_COPY.values(), *INTENT_PROGRESS_COPY.values()]:
            self.assertNotEqual(text, "正在回复…")
            self.assertNotIn("|", text)
            self.assertNotIn("·", text)

    def test_intent_status_matches_the_action_about_to_run(self) -> None:
        self.assertIn(
            "自定义世界",
            intent_progress_copy("start_free", phase="lobby"),
        )
        self.assertIn(
            "现成世界",
            intent_progress_copy("start_template", phase="lobby"),
        )
        self.assertIn(
            "确认前不会改变",
            intent_progress_copy(
                "system_lifecycle",
                phase="playing",
                system_actions=["reset_state"],
            ),
        )


if __name__ == "__main__":
    unittest.main()
