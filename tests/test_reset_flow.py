import unittest
from types import SimpleNamespace

from src.application.reset_flow import (
    ResetFlowContext,
    ResetScope,
    available_reset_scopes,
    effective_reset_scope,
    load_reset_flow_context,
    parse_reset_intent,
    reset_scope_requires_confirmation,
)
from src.agents.intent_router_agent import IntentRouterAgent
from src.reset_cards import (
    build_historical_cleanup_confirmation_card,
    build_historical_cleanup_many_confirmation_card,
    RESET_CONFIRM_ACTION,
    RESET_SCOPE_SELECT_ACTION,
    build_reset_confirmation_card,
    build_reset_scope_card,
)
from src.application.reset_turn_orchestrator import ResetTurnOrchestrator
from src.application.turn_plan import TurnActionKind
from src.card_styles import prepare_card_for_delivery


def card_buttons(node) -> list[dict]:
    if isinstance(node, dict):
        found = [node] if node.get("tag") == "button" else []
        for value in node.values():
            found.extend(card_buttons(value))
        return found
    if isinstance(node, list):
        found: list[dict] = []
        for value in node:
            found.extend(card_buttons(value))
        return found
    return []


def context(**changes) -> ResetFlowContext:
    values = {
        "open_id": "ou_test",
        "pending_type": None,
        "collection_id": None,
        "draft_id": None,
        "draft_mode": None,
        "draft_stage": None,
        "session_id": None,
        "session_title": None,
        "session_owner_open_id": None,
        "session_player_count": None,
        "is_session_owner": False,
        "is_admin": False,
    }
    values.update(changes)
    return ResetFlowContext(**values)


class ResetFlowTests(unittest.TestCase):
    def test_reset_phrases_are_split_by_scope(self) -> None:
        cases = {
            "重置一下": ResetScope.UNCLEAR,
            "清空当前故事": ResetScope.STORY,
            "重置本局设置": ResetScope.CONFIG,
            "放弃本次创建": ResetScope.DRAFT,
            "重置整个游戏": ResetScope.GAME,
            "重置所有游戏": ResetScope.ALL_GAMES,
            "重置全部游戏": ResetScope.ALL_GAMES,
            "重置一下状态": ResetScope.GAME,
            "我想重新开始": ResetScope.RESTART,
            "重新开始游戏": ResetScope.RESTART,
            "重新来一局": ResetScope.RESTART,
            "重置一下游戏，我想重新选进度": ResetScope.RECONFIGURE,
            "我想重新开始并重新选内容量": ResetScope.RECONFIGURE,
            "重新选择内容量": ResetScope.RECONFIGURE,
            "清空对话": ResetScope.CONVERSATION,
            "退出并重置": ResetScope.GAME,
            "所有状态都重置一下，我想重新开始": ResetScope.ALL_GAMES,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_reset_intent(text).scope, expected)
        self.assertIsNone(parse_reset_intent("怎么重置整个游戏"))
        self.assertIsNone(parse_reset_intent("不要重置"))
        compound = parse_reset_intent("重置整个游戏并清空对话")
        self.assertEqual(compound.scope, ResetScope.GAME)
        self.assertTrue(compound.also_clear_conversation)
        self.assertEqual(
            parse_reset_intent("帮我恢复初始状态").scope,
            ResetScope.UNCLEAR,
        )

    def test_recent_finished_game_can_offer_reconfigure_without_live_session(self) -> None:
        current = context(reconfigurable_session_id="old_session")

        self.assertIn(ResetScope.RECONFIGURE, available_reset_scopes(current))
        self.assertTrue(reset_scope_requires_confirmation(ResetScope.RECONFIGURE))
        card = build_reset_scope_card(
            current,
            available_reset_scopes(current),
        )
        serialized = str(card)
        self.assertIn("保留世界，重新选择内容量", serialized)
        confirmation = str(
            build_reset_confirmation_card(current, ResetScope.RECONFIGURE)
        )
        self.assertIn("保留世界设定", confirmation)
        self.assertIn("重新选择内容量", confirmation)
        self.assertNotIn("Session", confirmation)

    def test_mini_reset_scope_output_is_structured_and_non_executing(self) -> None:
        game = IntentRouterAgent._parse_output("G|0.97", phase="reset_scope")
        story = IntentRouterAgent._parse_output("S|92%", phase="reset_scope")
        reconfigure = IntentRouterAgent._parse_output("P|0.96", phase="reset_scope")
        unclear = IntentRouterAgent._parse_output("U|0.40", phase="reset_scope")

        self.assertEqual(game.intent, "reset_request")
        self.assertEqual(game.reset_scope, "game")
        self.assertEqual(story.reset_scope, "story")
        self.assertEqual(reconfigure.reset_scope, "reconfigure")
        self.assertEqual(unclear.intent, "unclear")
        self.assertEqual(unclear.reset_scope, "unclear")

    def test_creation_editor_only_offers_relevant_reset_scopes(self) -> None:
        current = context(
            pending_type="free_description_input",
            collection_id="c1",
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="creative",
        )

        self.assertEqual(
            available_reset_scopes(current),
            (ResetScope.STORY, ResetScope.DRAFT, ResetScope.CONVERSATION),
        )
        self.assertEqual(
            effective_reset_scope(current, ResetScope.GAME),
            ResetScope.DRAFT,
        )
        self.assertEqual(
            effective_reset_scope(current, ResetScope.RESTART),
            ResetScope.DRAFT,
        )

    def test_config_and_running_game_scopes_are_stage_and_permission_aware(self) -> None:
        preview = context(
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="preview",
        )
        self.assertEqual(
            available_reset_scopes(preview),
            (
                ResetScope.STORY,
                ResetScope.CONFIG,
                ResetScope.DRAFT,
                ResetScope.CONVERSATION,
            ),
        )

        single_owner = context(
            session_id="s1",
            session_owner_open_id="ou_test",
            session_player_count=1,
            is_session_owner=True,
        )
        self.assertEqual(
            available_reset_scopes(single_owner),
            (ResetScope.RESTART, ResetScope.GAME, ResetScope.CONVERSATION),
        )
        all_games_owner = context(
            session_id="s1",
            session_owner_open_id="ou_test",
            session_player_count=1,
            is_session_owner=True,
            owned_session_count=2,
        )
        self.assertIn(ResetScope.ALL_GAMES, available_reset_scopes(all_games_owner))
        multiplayer_member = context(
            session_id="s1",
            session_owner_open_id="ou_owner",
            session_player_count=3,
        )
        self.assertEqual(
            available_reset_scopes(multiplayer_member),
            (ResetScope.CONVERSATION,),
        )

    def test_context_loader_accepts_serialized_game_plan_and_owner_permission(self) -> None:
        class FakeStore:
            def pending_interaction(self, app_id, open_id):
                return None

            def active_world_draft(self, open_id):
                return None

            def lifecycle_session_context(self, open_id):
                return {
                    "session_id": "s1",
                    "title": "测试世界",
                    "owner_open_id": "ou_test",
                    "game_plan": '{"player_count": 1}',
                }

            def latest_running_session(self, open_id):
                return None

            def system_role(self, app_id, open_id):
                return None

        loaded = load_reset_flow_context(
            SimpleNamespace(app_id="app"),
            FakeStore(),
            "ou_test",
        )

        self.assertEqual(loaded.session_player_count, 1)
        self.assertTrue(loaded.is_session_owner)
        self.assertIn(ResetScope.RESTART, available_reset_scopes(loaded))

    def test_high_impact_scopes_require_confirmation(self) -> None:
        for scope in (
            ResetScope.STORY,
            ResetScope.DRAFT,
            ResetScope.GAME,
            ResetScope.RESTART,
            ResetScope.ALL_GAMES,
        ):
            self.assertTrue(reset_scope_requires_confirmation(scope))
        self.assertFalse(reset_scope_requires_confirmation(ResetScope.CONFIG))
        self.assertFalse(reset_scope_requires_confirmation(ResetScope.CONVERSATION))

    def test_reset_cards_use_scope_selection_then_confirmation(self) -> None:
        current = context(
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="preview",
        )
        scopes = available_reset_scopes(current)
        selection = build_reset_scope_card(current, scopes)
        selection_actions = [button["name"] for button in card_buttons(selection)]
        confirmation = build_reset_confirmation_card(current, ResetScope.DRAFT)
        confirm_button = next(
            button
            for button in card_buttons(confirmation)
            if button["name"] == RESET_CONFIRM_ACTION
        )

        self.assertTrue(selection_actions)
        self.assertEqual(set(selection_actions), {RESET_SCOPE_SELECT_ACTION})
        self.assertEqual(confirm_button["name"], RESET_CONFIRM_ACTION)
        self.assertEqual(
            confirmation["header"]["title"]["content"],
            "要放弃这次创建吗？",
        )
        self.assertEqual(confirm_button["text"]["content"], "放弃创建")
        self.assertEqual(confirm_button["value"]["draft_id"], "d1")
        selection_text = str(selection)
        self.assertIn("让机器人忘记之前的聊天", selection_text)
        self.assertIn("不会删除飞书消息", selection_text)
        self.assertNotIn("只清空对话", selection_text)
        delivered_selection = prepare_card_for_delivery(selection)
        delivered_names = [
            button["name"] for button in card_buttons(delivered_selection)
        ]
        self.assertEqual(len(delivered_names), len(set(delivered_names)))
        self.assertTrue(
            all(
                button["value"]["action"] == RESET_SCOPE_SELECT_ACTION
                for button in card_buttons(delivered_selection)
            )
        )

        compound_confirmation = build_reset_confirmation_card(
            current,
            ResetScope.DRAFT,
            clear_conversation=True,
        )
        compound_button = next(
            button
            for button in card_buttons(compound_confirmation)
            if button["name"] == RESET_CONFIRM_ACTION
        )
        self.assertTrue(compound_button["value"]["clear_conversation"])

    def test_all_games_confirmation_names_the_full_owned_scope(self) -> None:
        current = context(
            session_id="s1",
            session_owner_open_id="ou_test",
            session_player_count=1,
            is_session_owner=True,
            owned_session_count=3,
        )

        card = build_reset_confirmation_card(current, ResetScope.ALL_GAMES)
        serialized = str(card)

        self.assertIn("要结束并清理所有游戏吗？", serialized)
        self.assertIn("你创建过的所有游戏", serialized)
        self.assertIn("全部清理", serialized)
        self.assertNotIn("这一局", serialized)

    def test_game_reset_confirmation_is_natural_and_compact(self) -> None:
        current = context(
            session_id="s1",
            session_owner_open_id="ou_test",
            session_player_count=1,
            is_session_owner=True,
        )

        card = build_reset_confirmation_card(current, ResetScope.GAME)
        buttons = card_buttons(card)
        button_row = card["elements"][-1]

        self.assertEqual(card["header"]["title"]["content"], "要结束并清理这一局吗？")
        self.assertNotIn("尚未重置", str(card))
        self.assertNotIn("Session", str(card))
        self.assertEqual(
            [button["text"]["content"] for button in buttons],
            ["结束并清理", "继续游戏"],
        )
        self.assertEqual(len(button_row["columns"]), 4)
        self.assertEqual(button_row["columns"][0]["weight"], 1)
        self.assertEqual(button_row["columns"][-1]["weight"], 1)
        self.assertTrue(
            all(
                column["elements"][0]["width"] == "default"
                for column in button_row["columns"][1:3]
            )
        )

    def test_historical_cleanup_confirmations_keep_utility_buttons_compact(self) -> None:
        cards = (
            build_historical_cleanup_confirmation_card(
                session_id="s1",
                title="上一局",
            ),
            build_historical_cleanup_many_confirmation_card(
                [SimpleNamespace(session_id="s1", title="上一局")]
            ),
        )

        for card in cards:
            with self.subTest(title=card["header"]["title"]["content"]):
                button_row = card["elements"][-1]
                self.assertEqual(len(button_row["columns"]), 4)
                self.assertTrue(
                    all(
                        column["elements"][0]["width"] == "default"
                        for column in button_row["columns"][1:3]
                    )
                )

    def test_reset_turn_orchestrator_uses_action_plan_for_every_branch(self) -> None:
        class FakeStore:
            def pending_interaction(self, app_id, open_id):
                return {
                    "interaction_type": "free_description_input",
                    "payload_json": {"collection_id": "c1"},
                }

            def active_world_draft(self, open_id):
                return {
                    "draft_id": "d1",
                    "mode": "free_description",
                    "brief_json": {"_stage": "creative"},
                }

            def lifecycle_session_context(self, open_id):
                return None

            def latest_running_session(self, open_id):
                return None

            def system_role(self, app_id, open_id):
                return "admin"

        orchestrator = ResetTurnOrchestrator(
            SimpleNamespace(app_id="app"),
            FakeStore(),
        )

        ambiguous = orchestrator.plan_message("ou_test", "重置一下")
        whole = orchestrator.plan_message(
            "ou_test",
            "所有状态都重置一下，我想重新开始",
        )
        confirmed = orchestrator.plan_scope(
            whole.context,
            whole.intent,
            confirmed=True,
            source="card",
        )

        self.assertEqual(
            ambiguous.plan.kinds,
            (TurnActionKind.REQUEST_INTENT_FALLBACK.value,),
        )
        self.assertEqual(
            whole.plan.kinds,
            (TurnActionKind.PRESENT_RESET_CONFIRMATION.value,),
        )
        self.assertEqual(
            confirmed.plan.kinds,
            (TurnActionKind.RESET_STATE.value,),
        )
        self.assertEqual(
            confirmed.plan.actions[0].payload["scope"],
            "all_games",
        )
        self.assertEqual(confirmed.plan.source, "card")


if __name__ == "__main__":
    unittest.main()
