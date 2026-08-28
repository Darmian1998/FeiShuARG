import unittest

from src.application.reset_flow import ResetFlowContext, ResetScope
from src.application.world_input_card import WorldInputState
from src.card_styles import (
    CARD_BUTTON_DANGER,
    CARD_BUTTON_FILLED,
    CARD_BUTTON_OUTLINE,
    prepare_card_for_delivery,
)
from src.cards import (
    build_content_scale_card,
    build_player_selection_card,
    build_private_action_card,
    build_world_deployment_failure_card,
    build_world_input_card,
    build_world_preview_card,
)
from src.reset_cards import build_reset_confirmation_card, build_reset_scope_card


def button_types(value) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        if value.get("tag") == "button":
            found.append(str(value.get("type") or ""))
        for child in value.values():
            found.extend(button_types(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(button_types(child))
    return found


class CardButtonStyleTests(unittest.TestCase):
    def test_all_representative_cards_avoid_plain_default_buttons(self) -> None:
        state = WorldInputState(
            collection_id="c1",
            mode="initial",
            prompt="描述世界",
            segments=(),
            source_segments=(),
            state="collecting",
        )
        reset_context = ResetFlowContext(
            open_id="ou_test",
            pending_type="free_description_input",
            collection_id="c1",
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="creative",
            session_id=None,
            session_title=None,
            session_owner_open_id=None,
            session_player_count=None,
            is_session_owner=False,
            is_admin=False,
        )
        cards = [
            build_world_input_card(state),
            build_content_scale_card(
                draft_id="d1",
                play_mode="single",
                player_count=1,
            ),
            build_player_selection_card(candidate_open_ids=["ou_2", "ou_3"]),
            build_world_preview_card("预览", draft_id="d1"),
            build_world_deployment_failure_card(
                "编译失败，草稿仍然保留。",
                world_title="测试世界",
                draft_id="d1",
            ),
            build_private_action_card(
                title="下一步",
                summary="可以继续行动",
                scene_name="测试场景",
                next_steps=["调查入口", "检查记录", "询问引路人"],
            ),
            build_reset_scope_card(
                reset_context,
                (ResetScope.STORY, ResetScope.DRAFT),
            ),
            build_reset_confirmation_card(reset_context, ResetScope.DRAFT),
        ]

        types = [item for card in cards for item in button_types(card)]
        self.assertTrue(types)
        self.assertNotIn("default", types)
        self.assertTrue(
            set(types)
            <= {CARD_BUTTON_OUTLINE, CARD_BUTTON_FILLED, CARD_BUTTON_DANGER}
        )
        for card in cards:
            delivered = prepare_card_for_delivery(card)
            self.assertTrue(delivered["config"]["update_multi"])

    def test_secondary_primary_and_danger_semantics_stay_distinct(self) -> None:
        state = WorldInputState(
            collection_id="c1",
            mode="initial",
            prompt="描述世界",
            segments=(),
            source_segments=(),
            state="collecting",
        )
        editor_types = button_types(build_world_input_card(state))

        self.assertEqual(editor_types, [CARD_BUTTON_OUTLINE, CARD_BUTTON_FILLED])

    def test_unspecified_button_width_defaults_to_compact_not_full_row(self) -> None:
        delivered = prepare_card_for_delivery(
            {
                "config": {"wide_screen_mode": True},
                "elements": [
                    {
                        "tag": "button",
                        "type": CARD_BUTTON_OUTLINE,
                        "name": "utility_action",
                        "text": {"tag": "plain_text", "content": "取消"},
                    }
                ],
            }
        )

        button = delivered["body"]["elements"][0]
        self.assertEqual(button["width"], "default")


if __name__ == "__main__":
    unittest.main()
