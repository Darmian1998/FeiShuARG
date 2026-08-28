import unittest

from src.application.deployment import (
    build_clue_image_prompt,
    build_scene_image_prompt,
)
from src.image_prompts import GAME_CONCEPT_STYLE
from tests.test_deployment import free_world_plan


EXPECTED_LABELS = (
    "Use case:",
    "Asset type:",
    "Primary request:",
    "Scene/backdrop:",
    "Subject:",
    "Style/medium:",
    "Composition/framing:",
    "Lighting/mood:",
    "Color palette:",
    "Materials/textures:",
    "Constraints:",
    "Avoid:",
)


class RuntimeImagePromptTests(unittest.TestCase):
    def test_populated_scene_requires_named_cast_groups_and_key_objects(self) -> None:
        plan = free_world_plan()
        location = plan.locations[0].model_copy(
            update={
                "name": "萧家大厅",
                "visual_brief": (
                    "萧炎站在大厅中央，纳兰嫣然和葛叶位于客席，"
                    "萧战与三位族老坐在主位，后方聚集萧家子弟。"
                ),
                "visible_characters": [
                    "萧炎",
                    "纳兰嫣然与葛叶",
                    "萧战与三位族老",
                    "后方的萧家子弟人群",
                ],
                "key_objects": ["黑色古戒", "云岚宗名帖", "退婚礼盒"],
            }
        )

        prompt = build_scene_image_prompt(plan, location)

        for expected in (
            "萧炎",
            "纳兰嫣然与葛叶",
            "萧战与三位族老",
            "萧家子弟人群",
            "黑色古戒",
            "云岚宗名帖",
            "退婚礼盒",
        ):
            self.assertIn(expected, prompt)
        self.assertIn("not an empty environment", prompt)
        self.assertIn("preserve singular/plural counts", prompt)
        self.assertNotIn("no people", prompt)

    def test_scene_and_clue_use_same_structured_visual_contract(self) -> None:
        plan = free_world_plan()
        scene_prompt = build_scene_image_prompt(plan, plan.locations[1])
        clue_prompt = build_clue_image_prompt(plan, plan.clues[0])

        for prompt in (scene_prompt, clue_prompt):
            for label in EXPECTED_LABELS:
                self.assertIn(label, prompt)
            self.assertIn(GAME_CONCEPT_STYLE, prompt)
            self.assertIn("wide 16:9", prompt)
            self.assertIn("no readable text", prompt)
            self.assertLessEqual(len(prompt), 2400)
            for rejected_negative_example in ("色情", "血腥", "死亡"):
                self.assertNotIn(rejected_negative_example, prompt)

        self.assertIn(plan.locations[1].visual_brief, scene_prompt)
        self.assertIn(plan.clues[0].content, clue_prompt)


if __name__ == "__main__":
    unittest.main()
