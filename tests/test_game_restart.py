import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.application.game_restart import (
    prepare_game_reconfigure,
    prepare_game_restart,
    reconfigure_single_game,
    restart_single_game,
)
from src.store import Store
from src.template_registry import bootstrap_template_registry


ROOT = Path(__file__).resolve().parents[1]


class GameRestartTests(unittest.TestCase):
    def test_restart_never_regenerates_when_source_assets_are_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "missing-assets.db"),
                app_id="cli_test",
                image_enabled=True,
                ark_image_generation_enabled=True,
                tts_enabled=True,
            )
            store = Store(settings)
            gateway = Mock()
            try:
                old_plan = json.loads(
                    (ROOT / "content" / "snow_cable_car_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.register_player("ou_owner", "玩家")
                store.create_session(
                    "old_session",
                    "ou_owner",
                    old_plan["title"],
                    old_plan,
                )
                store.assign_session_player(
                    "old_session",
                    "ou_owner",
                    old_plan["roles"][0]["id"],
                    old_plan["presentation"]["scene_id"],
                )
                store.set_session_status("old_session", "finished")
                restart_plan = prepare_game_restart(store, "ou_owner")

                with self.assertRaisesRegex(RuntimeError, "不能在不重新生成资源"):
                    restart_single_game(
                        settings,
                        store,
                        gateway,
                        "ou_owner",
                        restart_plan,
                    )

                gateway.create_chat.assert_not_called()
                gateway.create_document.assert_not_called()
                gateway.upload_message_image.assert_not_called()
                gateway.upload_audio.assert_not_called()
                self.assertEqual(
                    store.session_by_id("old_session")["status"],
                    "finished",
                )
            finally:
                store.close()

    def test_restart_creates_new_group_and_reuses_compiled_resources(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "replay.db"),
                app_id="cli_test",
                image_enabled=True,
                ark_image_generation_enabled=False,
                tts_enabled=False,
            )
            store = Store(settings)
            gateway = Mock()
            gateway.create_chat.return_value = "new_chat"
            gateway.send_card.side_effect = ["new_host", "new_role", "new_choices"]
            gateway.send_image_card.return_value = "new_image_message"
            gateway.send_npc_card.return_value = "new_npc"
            gateway.get_document_url.side_effect = (
                lambda document_id: f"https://example/{document_id}"
            )
            gateway.send_document_clue_card.return_value = "new_clue_card"
            try:
                bootstrap_template_registry(store)
                old_plan = json.loads(
                    (ROOT / "content" / "snow_cable_car_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.register_player("ou_owner", "玩家")
                store.create_session(
                    "old_session",
                    "ou_owner",
                    old_plan["title"],
                    old_plan,
                )
                store.assign_session_player(
                    "old_session",
                    "ou_owner",
                    old_plan["roles"][0]["id"],
                    old_plan["presentation"]["scene_id"],
                )
                store.record_resource(
                    "old_session",
                    "chat",
                    "old_chat",
                    {"temporary": True},
                )
                store.record_resource(
                    "old_session",
                    "scene_image_asset",
                    "existing_image_key",
                    {
                        "scene_id": old_plan["presentation"]["scene_id"],
                        "source": "ark_generated",
                        "model": "doubao-seedream-5-0-lite-260128",
                    },
                )
                for clue in old_plan["clues"]:
                    store.record_resource(
                        "old_session",
                        "docx",
                        f"doc_{clue['id']}",
                        {"temporary": True, "clue_id": clue["id"]},
                    )
                store.set_session_status("old_session", "finished")
                restart_plan = prepare_game_restart(store, "ou_owner")

                result = restart_single_game(
                    settings,
                    store,
                    gateway,
                    "ou_owner",
                    restart_plan,
                )

                self.assertTrue(result.reused_resources)
                self.assertNotEqual(result.deployment.session_id, "old_session")
                self.assertEqual(result.deployment.chat_id, "new_chat")
                gateway.create_chat.assert_called_once()
                gateway.create_document.assert_not_called()
                gateway.upload_message_image.assert_not_called()
                gateway.upload_audio.assert_not_called()
                gateway.send_image_card.assert_called_once()
                self.assertEqual(
                    gateway.send_image_card.call_args.args[2],
                    "existing_image_key",
                )
                ordered_messages: list[str] = []
                for method_call in gateway.method_calls:
                    if method_call[0] == "send_image_card":
                        ordered_messages.append("scene")
                    elif method_call[0] == "send_document_clue_card":
                        ordered_messages.append("clue")
                    elif method_call[0] == "send_card":
                        header = method_call.args[2]["header"]["title"]["content"]
                        if header == "🎮 你想先做什么？":
                            ordered_messages.append("choices")
                self.assertLess(
                    ordered_messages.index("scene"),
                    ordered_messages.index("clue"),
                )
                self.assertLess(
                    ordered_messages.index("clue"),
                    ordered_messages.index("choices"),
                )
                gateway.delete_chat.assert_called_once_with("old_chat")
                new_resources = store.session_resources(
                    result.deployment.session_id
                )
                self.assertEqual(
                    sum(
                        item["resource_type"] == "docx"
                        for item in new_resources
                    ),
                    len(old_plan["clues"]),
                )
                self.assertTrue(
                    any(
                        item["resource_type"] == "scene_image_asset"
                        and item["resource_id"] == "existing_image_key"
                        for item in new_resources
                    )
                )
                self.assertEqual(
                    store.session_by_id("old_session")["status"],
                    "restarted",
                )
                self.assertEqual(
                    store.session_by_id(result.deployment.session_id)["status"],
                    "running",
                )
            finally:
                store.close()

    def test_recent_reset_session_can_initialize_same_template_again(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = Store(
                SimpleNamespace(
                    db_provider="sqlite",
                    sqlite_path=str(Path(temp_dir) / "restart.db"),
                )
            )
            try:
                bootstrap_template_registry(store)
                old_plan = json.loads(
                    (ROOT / "content" / "snow_cable_car_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.create_session(
                    "old_session",
                    "ou_owner",
                    old_plan["title"],
                    old_plan,
                )
                store.assign_session_player(
                    "old_session",
                    "ou_owner",
                    old_plan["roles"][0]["id"],
                    old_plan["presentation"]["scene_id"],
                )
                store.set_session_status("old_session", "finished")
                lifecycle = store.lifecycle_session_context("ou_owner")
                lifecycle_plan = lifecycle["game_plan"]
                if isinstance(lifecycle_plan, str):
                    lifecycle_plan = json.loads(lifecycle_plan)
                self.assertEqual(lifecycle_plan["player_count"], 1)
                store.mark_session_cleaned("old_session", "reset")

                restart = prepare_game_restart(store, "ou_owner")

                self.assertEqual(restart.source_session_id, "old_session")
                self.assertEqual(restart.game_plan["preset_id"], "snow_cable_car")
                self.assertEqual(restart.game_plan["player_count"], 1)
                self.assertEqual(
                    restart.game_plan["content_scale"],
                    old_plan["content_scale"],
                )
                self.assertEqual(
                    restart.game_plan["duration_minutes"],
                    old_plan["duration_minutes"],
                )
                self.assertNotEqual(
                    restart.game_plan["brief_id"],
                    old_plan["brief_id"],
                )
                self.assertEqual(
                    restart.game_plan["timed_events"][0]["trigger_after_clue"],
                    "C02",
                )
            finally:
                store.close()

    def test_reset_session_can_return_to_content_scale_without_losing_world(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(temp_dir) / "reconfigure.db"),
                app_id="cli_test",
            )
            store = Store(settings)
            try:
                old_plan = json.loads(
                    (ROOT / "content" / "snow_cable_car_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                store.create_world_draft(
                    "old_draft",
                    "ou_owner",
                    "template_enrich",
                    {
                        "template_id": old_plan["template_id"],
                        "preset_id": old_plan["preset_id"],
                        "theme": old_plan["title"],
                        "hook": old_plan["premise"],
                        "content_scale": "short",
                        "duration_minutes": 15,
                        "image_enabled": True,
                        "player_count": 1,
                        "_play_mode": "single",
                        "_selected_player_ids": ["ou_owner"],
                        "_stage": "preview",
                    },
                )
                store.create_session(
                    "old_session",
                    "ou_owner",
                    old_plan["title"],
                    old_plan,
                )
                store.mark_world_draft_deployed(
                    "old_draft",
                    old_plan,
                    "old_session",
                )
                store.mark_session_cleaned("old_session", "reset")

                plan = prepare_game_reconfigure(store, "ou_owner")
                result = reconfigure_single_game(
                    settings,
                    store,
                    object(),
                    "ou_owner",
                    plan,
                )
                draft = store.active_world_draft("ou_owner")

                self.assertEqual(result.draft_id, draft["draft_id"])
                self.assertEqual(draft["brief_json"]["theme"], old_plan["title"])
                self.assertEqual(draft["brief_json"]["_stage"], "config")
                self.assertNotIn("content_scale", draft["brief_json"])
                self.assertNotIn("duration_minutes", draft["brief_json"])
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
