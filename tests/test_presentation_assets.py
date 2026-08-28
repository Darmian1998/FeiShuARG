import unittest
from pathlib import Path

from src.presentation_assets import (
    CLUE_IMAGE_ASSETS,
    FREE_WORLD_PRESET_ID,
    LOCATION_SCENE_IMAGE_ASSETS,
    PRESET_PRESENTATIONS,
    PRESET_SCENES,
    SCENE_IMAGE_ASSETS,
)


ROOT = Path(__file__).resolve().parents[1]


class PresentationAssetTests(unittest.TestCase):
    def test_every_presentation_has_existing_scene_and_clue_assets(self) -> None:
        for preset_id, presentation in PRESET_PRESENTATIONS.items():
            with self.subTest(preset_id=preset_id):
                scene_path = ROOT / SCENE_IMAGE_ASSETS[presentation["image_asset"]]
                clue_path = (
                    ROOT
                    / "assets"
                    / "images"
                    / "clues"
                    / CLUE_IMAGE_ASSETS[preset_id]
                )
                self.assertTrue(scene_path.is_file())
                self.assertTrue(clue_path.is_file())

    def test_each_fixed_template_has_three_unique_registered_scene_images(self) -> None:
        for preset_id, scenes in PRESET_SCENES.items():
            with self.subTest(preset_id=preset_id):
                self.assertEqual(len(scenes), 3)
                self.assertEqual(len({scene["id"] for scene in scenes}), 3)
                self.assertEqual(
                    scenes[0]["id"],
                    PRESET_PRESENTATIONS[preset_id]["scene_id"],
                )
                for scene in scenes:
                    image_path = ROOT / LOCATION_SCENE_IMAGE_ASSETS[preset_id][
                        scene["id"]
                    ]
                    self.assertTrue(image_path.is_file())
                    self.assertTrue(scene["visual_brief"])

    def test_free_world_fallback_is_not_a_fixed_story_preset(self) -> None:
        presentation = PRESET_PRESENTATIONS[FREE_WORLD_PRESET_ID]
        serialized = " ".join(presentation.values()).lower()

        self.assertEqual(presentation["scene_id"], "world_threshold")
        self.assertEqual(presentation["image_asset"], "free_world")
        for fixed_marker in (
            "echo",
            "ship",
            "bridge",
            "radio",
            "museum",
            "cable",
            "archive",
        ):
            self.assertNotIn(fixed_marker, serialized)


if __name__ == "__main__":
    unittest.main()
