import unittest
from pathlib import Path

from src.application.audience_projection import AudienceProjectionService
from src.world_schema import GamePlan


ROOT = Path(__file__).resolve().parents[1]


class AudienceProjectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = GamePlan.model_validate_json(
            (ROOT / "content" / "time_museum_single.json").read_text(
                encoding="utf-8"
            )
        )
        self.projector = AudienceProjectionService()

    def test_single_group_prompt_uses_actual_runtime_affordances(self) -> None:
        base = {
            "state_variables": {"phase": "act_2"},
            "public_clue_ids": ["C01"],
            "completed_timed_events": [],
            "known_clues_by_role": {"night_keeper": ["C01"]},
        }
        with_private_discovery = {
            **base,
            "known_clues_by_role": {
                "night_keeper": ["C01", "C02", "C03", "C05"]
            },
        }

        first = self.projector.public_next_prompt(self.plan, base)
        second = self.projector.public_next_prompt(
            self.plan,
            with_private_discovery,
        )

        self.assertIn("检查修复台上重复出现的拆装痕迹", first)
        self.assertIn("核对馆长办公室终端的异常授权", first)
        self.assertNotEqual(first, second)
        self.assertIn("把访客册装入时间校准器", second)
        self.assertNotIn("确认被城市遗忘的访客是否真实存在", first)

    def test_ending_has_no_admin_or_cleanup_prompt(self) -> None:
        runtime = {
            "state_variables": {"phase": "ended"},
            "public_clue_ids": ["C01", "C03"],
            "completed_timed_events": ["midnight_reset"],
            "known_clues_by_role": {"night_keeper": ["C00", "C01", "C03"]},
        }

        self.assertIsNone(self.projector.public_next_prompt(self.plan, runtime))

    def test_timer_result_exposes_the_exact_progression_action(self) -> None:
        runtime = {
            "state_variables": {"phase": "act_2"},
            "public_clue_ids": ["C01"],
            "completed_timed_events": ["midnight_reset"],
            "known_clues_by_role": {"night_keeper": ["C01", "C03"]},
        }

        prompt = self.projector.public_next_prompt(self.plan, runtime)

        self.assertIn("把访客册装入时间校准器", prompt)
        self.assertNotIn("判断五座城市", prompt)


if __name__ == "__main__":
    unittest.main()
