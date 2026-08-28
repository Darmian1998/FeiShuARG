import unittest

from src.application.world_input_card import (
    WORLD_DESCRIPTION_SAVE_ACTION,
    WORLD_DESCRIPTION_SUBMIT_ACTION,
    WORLD_SEGMENT_ADD_ACTION,
    WORLD_SEGMENT_FINISH_ACTION,
)
from src.application.world_input_editor import (
    DEFAULT_WORLD_INPUT_EDITOR,
    WORLD_INPUT_EDITORS,
)


class WorldInputEditorAdapterTests(unittest.TestCase):
    def test_single_story_v2_is_the_default_implementation(self) -> None:
        self.assertEqual(DEFAULT_WORLD_INPUT_EDITOR.version, "single_story_v2")
        self.assertEqual(DEFAULT_WORLD_INPUT_EDITOR.field_name(), "world_description_0")
        self.assertEqual(
            DEFAULT_WORLD_INPUT_EDITOR.actions,
            frozenset(
                {WORLD_DESCRIPTION_SAVE_ACTION, WORLD_DESCRIPTION_SUBMIT_ACTION}
            ),
        )

    def test_buggy_multi_field_v2_card_is_combined_as_one_replacement(self) -> None:
        submission = WORLD_INPUT_EDITORS.parse(
            WORLD_DESCRIPTION_SAVE_ACTION,
            {
                "world_description_2": "第三段",
                "world_description_0": "第一段",
                "world_description_1": "第二段",
            },
        )

        self.assertEqual(submission.editor_version, "single_story_v2")
        self.assertEqual(submission.operation, "save")
        self.assertEqual(submission.write_mode, "replace")
        self.assertEqual(submission.parts, ("第一段", "第二段", "第三段"))

    def test_legacy_segment_v1_actions_remain_append_compatible(self) -> None:
        saved = WORLD_INPUT_EDITORS.parse(
            WORLD_SEGMENT_ADD_ACTION,
            {"world_segment": "旧卡补充"},
        )
        submitted = WORLD_INPUT_EDITORS.parse(
            WORLD_SEGMENT_FINISH_ACTION,
            {"world_segment": "旧卡最后一段"},
        )

        self.assertEqual(saved.editor_version, "segment_v1")
        self.assertEqual(saved.operation, "save")
        self.assertEqual(saved.write_mode, "append")
        self.assertEqual(saved.parts, ("旧卡补充",))
        self.assertEqual(submitted.operation, "submit")
        self.assertEqual(submitted.write_mode, "append")

    def test_unknown_action_is_not_claimed_by_any_editor(self) -> None:
        self.assertFalse(WORLD_INPUT_EDITORS.supports("unknown_action"))
        with self.assertRaisesRegex(ValueError, "不是当前世界输入操作"):
            WORLD_INPUT_EDITORS.parse("unknown_action", {})


if __name__ == "__main__":
    unittest.main()
