import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.application.creation import WorldCreationService
from src.application.creation_turn_orchestrator import CreationTurnOrchestrator
from src.application.private_turn_orchestrator import (
    PrivateTurnOrchestrator,
    PrivateTurnResult,
)
from src.application.turn_plan import TurnActionKind
from src.application.turn_plan import plan_lifecycle_actions
from src.commands import LifecycleRequest
from src.store import Store
from tests.test_creation import FakeAgent, FakeStore, SETTINGS as CREATION_SETTINGS
from tests.test_game_runtime import FakeRuntimeGateway


ROOT = Path(__file__).resolve().parents[1]


class NoopActionParser:
    def parse(self, **kwargs):
        return SimpleNamespace(
            proposal=SimpleNamespace(action=None, target=None, confidence=0.0),
            usage=SimpleNamespace(
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
            ),
        )


class WrongAvailableActionParser:
    """Models the former bug: remap explicit C03 to currently available C05."""

    def __init__(self) -> None:
        self.calls = 0

    def parse(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(
            proposal=SimpleNamespace(
                action="investigate",
                target="closure_overwrite",
                confidence=0.99,
            ),
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=5,
                total_tokens=15,
            ),
        )


class TurnOrchestrationTests(unittest.TestCase):
    def test_scene_and_clue_results_are_appended_after_followup_messages(self) -> None:
        for intent in ("scene_transition", "clue_unlocked", "clue_revealed"):
            with self.subTest(intent=intent):
                result = PrivateTurnResult(
                    handled=True,
                    card={"tag": "markdown"},
                    intent=intent,
                )
                self.assertTrue(result.result_card_after_followups)

        ordinary = PrivateTurnResult(
            handled=True,
            card={"tag": "markdown"},
            intent="clue_committed",
        )
        self.assertFalse(ordinary.result_card_after_followups)

    def test_lifecycle_multi_action_uses_the_same_action_plan(self) -> None:
        plan = plan_lifecycle_actions(
            LifecycleRequest(
                exit_game=True,
                reset_state=True,
                reset_conversation=True,
            )
        )

        self.assertEqual(
            plan.kinds,
            (
                TurnActionKind.EXIT_GAME.value,
                TurnActionKind.RESET_STATE.value,
                TurnActionKind.RESET_CONVERSATION.value,
            ),
        )

    def test_explicit_move_and_investigate_cannot_be_remapped_to_other_clue(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "turns.db"),
                image_enabled=False,
                llm_intent_model="fake-mini",
                ark_image_generation_enabled=False,
            )
            store = Store(settings)
            try:
                plan = json.loads(
                    (ROOT / "content" / "snow_cable_car_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.register_player("ou_test", "北极星")
                store.create_session("snow", "ou_test", plan["title"], plan)
                store.assign_session_player(
                    "snow",
                    "ou_test",
                    plan["roles"][0]["id"],
                    "suspended_cabin",
                )
                store.record_resource("snow", "chat", "chat_snow", {})
                store.set_session_status("snow", "running")
                snapshot = store.session_runtime_snapshot("snow")
                runtime = snapshot["runtime_json"]
                runtime["state_variables"]["phase"] = "act_2"
                runtime["known_clues_by_role"][plan["roles"][0]["id"]] = [
                    "C00",
                    "C01",
                    "C02",
                ]
                runtime["committed_clue_ids"] = ["C01"]
                runtime["public_clue_ids"] = ["C01"]
                store.commit_session_runtime_event(
                    session_id="snow",
                    actor_open_id="system",
                    action_token="setup:snow",
                    event_type="test_setup",
                    payload={},
                    runtime=runtime,
                    expected_version=int(snapshot["version"]),
                )
                parser = WrongAvailableActionParser()
                result = PrivateTurnOrchestrator(
                    settings,
                    store,
                    FakeRuntimeGateway(),
                    action_parser=parser,
                ).execute(
                    "ou_test",
                    "前往「封闭山顶站」，调查《山顶站十七分钟循环呼叫》",
                    action_token="real-conversation-regression",
                )

                self.assertTrue(result.handled)
                self.assertEqual(
                    result.plan.kinds,
                    (
                        TurnActionKind.MOVE_SCENE.value,
                        TurnActionKind.RUN_GAME_ACTION.value,
                    ),
                )
                self.assertEqual(parser.calls, 0)
                context = store.private_scene_context("ou_test")
                self.assertEqual(context["current_scene"], "summit_station")
                known = context["runtime"]["known_clues_by_role"]["dispatcher"]
                self.assertIn("C03", known)
                self.assertNotIn("C05", known)
            finally:
                store.close()

    def test_creation_selection_and_start_are_one_ordered_plan(self) -> None:
        store = FakeStore()
        WorldCreationService(
            CREATION_SETTINGS,
            store,
            FakeAgent([]),
        ).start_template(
            "ou_test",
            preferred_play_mode="single",
            preferred_player_count=1,
            preferred_content_scale="long",
        )

        result = CreationTurnOrchestrator(
            CREATION_SETTINGS,
            store,
        ).continue_pending(
            "ou_test",
            "4，可以开始了，不用确认",
            store.pending,
        )

        self.assertTrue(result.handled)
        self.assertTrue(result.deploy_requested)
        self.assertTrue(result.reply.ready)
        self.assertEqual(
            result.plan.kinds,
            (
                TurnActionKind.SELECT_TEMPLATE.value,
                TurnActionKind.START_GAME.value,
            ),
        )
        self.assertEqual(store.draft["brief_json"]["preset_id"], "time_museum")

    def test_already_sent_legacy_world_card_still_accepts_natural_text(self):
        store = FakeStore()
        WorldCreationService(
            CREATION_SETTINGS,
            store,
            FakeAgent([]),
        ).start_free_card("ou_test")

        result = CreationTurnOrchestrator(
            CREATION_SETTINGS,
            store,
        ).continue_pending(
            "ou_test",
            "我想创建一个魔兽世界主题的游戏",
            store.pending,
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.reply.action, "finalize_world_input")
        self.assertEqual(store.pending["payload_json"]["state"], "processing")
        self.assertEqual(
            [
                item["text"]
                for item in store.pending["payload_json"]["source_segments"]
            ],
            ["我想创建一个魔兽世界主题的游戏"],
        )
        self.assertEqual(
            result.plan.kinds,
            (
                TurnActionKind.CONTINUE_WORLD_INPUT.value,
                TurnActionKind.PRESENT_REPLY.value,
            ),
        )

    def test_compact_selection_and_start_are_one_ordered_plan(self) -> None:
        store = FakeStore()
        WorldCreationService(
            CREATION_SETTINGS,
            store,
            FakeAgent([]),
        ).start_template(
            "ou_test",
            preferred_play_mode="single",
            preferred_player_count=1,
            preferred_content_scale="long",
        )

        result = CreationTurnOrchestrator(
            CREATION_SETTINGS,
            store,
        ).continue_pending(
            "ou_test",
            "2可开始了",
            store.pending,
        )

        self.assertEqual(
            result.plan.kinds,
            (
                TurnActionKind.SELECT_TEMPLATE.value,
                TurnActionKind.START_GAME.value,
            ),
        )
        self.assertEqual(
            store.draft["brief_json"]["preset_id"],
            "fog_harbor_radio",
        )

    def test_creation_question_stops_at_preview(self) -> None:
        store = FakeStore()
        WorldCreationService(
            CREATION_SETTINGS,
            store,
            FakeAgent([]),
        ).start_template(
            "ou_test",
            preferred_play_mode="single",
            preferred_player_count=1,
            preferred_content_scale="long",
        )

        result = CreationTurnOrchestrator(
            CREATION_SETTINGS,
            store,
        ).continue_pending(
            "ou_test",
            "4，可以开始吗",
            store.pending,
        )

        self.assertTrue(result.handled)
        self.assertFalse(result.deploy_requested)
        self.assertEqual(result.plan.actions[-1].kind, TurnActionKind.PRESENT_REPLY)

    def test_private_move_and_investigate_are_one_ordered_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "turns.db"),
                image_enabled=False,
                llm_intent_model="fake-mini",
                ark_image_generation_enabled=False,
            )
            store = Store(settings)
            try:
                plan = json.loads(
                    (ROOT / "content" / "echo_ship_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.register_player("ou_test", "北极星")
                store.create_session("s1", "ou_test", plan["title"], plan)
                store.assign_session_player(
                    "s1",
                    "ou_test",
                    plan["roles"][0]["id"],
                    plan["presentation"]["scene_id"],
                )
                store.record_resource("s1", "chat", "chat1", {"temporary": True})
                store.set_session_status("s1", "running")
                orchestrator = PrivateTurnOrchestrator(
                    settings,
                    store,
                    FakeRuntimeGateway(),
                    action_parser=NoopActionParser(),
                )
                first = orchestrator.execute(
                    "ou_test",
                    "查看一下航行日志",
                    action_token="m1",
                )
                self.assertEqual(len(first.private_followup_cards), 0)
                committed = orchestrator.execute(
                    "ou_test",
                    "将未来日志写入舰桥导航系统",
                    action_token="m2",
                )
                self.assertEqual(len(committed.private_followup_cards), 0)
                self.assertEqual(len(committed.group_followup_cards), 0)

                result = orchestrator.execute(
                    "ou_test",
                    "前往反应堆维护廊，调查反应堆逆向功率记录",
                    action_token="m3",
                )

                self.assertTrue(result.handled)
                self.assertEqual(
                    result.plan.kinds,
                    (
                        TurnActionKind.MOVE_SCENE.value,
                        TurnActionKind.RUN_GAME_ACTION.value,
                    ),
                )
                runtime = store.session_runtime_snapshot("s1")["runtime_json"]
                self.assertIn(
                    "C02",
                    runtime["known_clues_by_role"][plan["roles"][0]["id"]],
                )
                self.assertIn("反应堆逆向功率记录", str(result.card))
            finally:
                store.close()

    def test_main_no_longer_executes_runtime_or_scene_services_directly(self) -> None:
        source = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        self.assertNotIn(".try_action(", source)
        self.assertNotIn(".try_transition(", source)
        self.assertNotIn(
            "from .application.world_orchestrator import (\n",
            source[source.find("def complete_world_deployment") :],
        )


if __name__ == "__main__":
    unittest.main()
