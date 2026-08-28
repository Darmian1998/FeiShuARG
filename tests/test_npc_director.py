import json
import unittest
from pathlib import Path

from src.application.npc_director import NpcDirector
from src.npc import NPC_EVENT_BEATS
from src.world_schema import GamePlan


ROOT = Path(__file__).resolve().parents[1]


class NpcDirectorTests(unittest.TestCase):
    def test_all_fixed_templates_cover_the_main_runtime_events(self) -> None:
        required = {
            "clue_unlocked:C02",
            "clue_unlocked:C03",
            "clue_revealed:C01",
            "timed_event_fired",
        }
        for plan_path in sorted((ROOT / "content").glob("*_single.json")):
            plan = GamePlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
            with self.subTest(template=plan.preset_id):
                self.assertTrue(required.issubset(NPC_EVENT_BEATS[plan.preset_id]))
                private_card = NpcDirector().reaction_card(
                    plan,
                    event_key="clue_unlocked:C02",
                    scene_name=plan.locations[1].name,
                    visibility="private",
                )
                public_card = NpcDirector().reaction_card(
                    plan,
                    event_key="timed_event_fired",
                    scene_name=plan.locations[-1].name,
                    visibility="public",
                )
                self.assertIsNotNone(private_card)
                self.assertIsNotNone(public_card)
                serialized = json.dumps(
                    [private_card, public_card],
                    ensure_ascii=False,
                )
                self.assertNotIn("Runtime", serialized)
                self.assertNotIn("稳定度", serialized)
                self.assertNotIn("当前角色", serialized)

    def test_free_world_has_no_unvalidated_fixed_npc_reaction(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        ).model_copy(update={"preset_id": "free_world"})

        card = NpcDirector().reaction_card(
            plan,
            event_key="timed_event_fired",
            scene_name="世界交界处",
            visibility="public",
        )

        self.assertIsNone(card)


if __name__ == "__main__":
    unittest.main()
