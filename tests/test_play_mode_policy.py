import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.application.play_mode_policy import PlayMode, PlayModePolicy
from src.application.game_channel_router import (
    GameChannelRouter,
    GameplayChannelRoute,
)
from src.application.private_turn_orchestrator import PrivateTurnOrchestrator
from src.store import Store
from tests.test_game_runtime import FakeRuntimeGateway


ROOT = Path(__file__).resolve().parents[1]


class PlayModePolicyTests(unittest.TestCase):
    def test_single_and_multiplayer_have_opposite_gameplay_channels(self) -> None:
        single = PlayModePolicy.from_player_count(1)
        multiplayer = PlayModePolicy.from_player_count(2)

        self.assertEqual(single.mode, PlayMode.SINGLE)
        self.assertEqual(single.gameplay_channel, "group")
        self.assertTrue(single.allows_group_gameplay())
        self.assertFalse(single.allows_private_gameplay())
        self.assertEqual(multiplayer.gameplay_channel, "p2p")
        self.assertFalse(multiplayer.allows_group_gameplay())
        self.assertTrue(multiplayer.allows_private_gameplay())

    def test_channel_router_covers_all_single_and_multiplayer_boundaries(self) -> None:
        class FakeChannelStore:
            @staticmethod
            def private_scene_context(open_id):
                if open_id == "single":
                    return {"game_plan": {"player_count": 1}}
                if open_id == "multi":
                    return {"game_plan": {"player_count": 3}}
                return None

            @staticmethod
            def group_scene_context(chat_id, open_id):
                if chat_id == "single_chat" and open_id == "single":
                    return {"game_plan": {"player_count": 1}}
                if chat_id == "multi_chat" and open_id == "multi":
                    return {"game_plan": {"player_count": 3}}
                return None

        router = GameChannelRouter(FakeChannelStore())

        self.assertEqual(
            router.resolve(
                chat_type="group",
                chat_id="single_chat",
                open_id="single",
            ).route,
            GameplayChannelRoute.SINGLE_GROUP,
        )
        self.assertEqual(
            router.resolve(chat_type="p2p", open_id="single").route,
            GameplayChannelRoute.SINGLE_PRIVATE_CONTROL,
        )
        self.assertEqual(
            router.resolve(chat_type="p2p", open_id="multi").route,
            GameplayChannelRoute.MULTIPLAYER_PRIVATE,
        )
        self.assertEqual(
            router.resolve(
                chat_type="group",
                chat_id="multi_chat",
                open_id="multi",
            ).route,
            GameplayChannelRoute.GROUP_READ_ONLY,
        )

    def test_single_group_context_and_commit_form_one_playable_loop(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "single-group.db"),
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
                store.register_player("ou_single", "单人玩家")
                store.create_session("s1", "ou_single", plan["title"], plan)
                store.assign_session_player(
                    "s1",
                    "ou_single",
                    plan["roles"][0]["id"],
                    plan["presentation"]["scene_id"],
                )
                store.record_resource("s1", "chat", "chat_single", {})
                store.set_session_status("s1", "running")

                context = store.group_scene_context("chat_single", "ou_single")
                self.assertIsNotNone(context)
                self.assertIsNone(
                    store.group_scene_context("chat_single", "ou_outsider")
                )

                gateway = FakeRuntimeGateway()
                orchestrator = PrivateTurnOrchestrator(
                    settings,
                    store,
                    gateway,
                )
                investigated = orchestrator.execute(
                    "ou_single",
                    "调查《来自未来的航行日志》",
                    action_token="m1",
                    image_receive_id_type="chat_id",
                    image_receive_id="chat_single",
                )
                self.assertEqual(investigated.intent, "clue_unlocked")
                self.assertEqual(gateway.clue_cards[-1][0:2], ("chat_id", "chat_single"))
                self.assertFalse(gateway.clue_cards[-1][2]["private_clue"])

                committed = orchestrator.execute(
                    "ou_single",
                    "将未来日志写入舰桥导航系统",
                    action_token="m2",
                    image_receive_id_type="chat_id",
                    image_receive_id="chat_single",
                )
                runtime = store.session_runtime_snapshot("s1")["runtime_json"]

                self.assertEqual(committed.intent, "clue_committed")
                self.assertIsNone(committed.group_card)
                self.assertIn("将未来日志写入舰桥导航系统", str(committed.card))
                self.assertIn("C01", runtime["committed_clue_ids"])
                self.assertEqual(runtime["state_variables"]["phase"], "act_2")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
