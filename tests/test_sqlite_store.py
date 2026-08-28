import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.store import Store
from src.template_registry import load_bundled_template_records


class SQLiteStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "feishuarg.db"
        self.store = Store(
            SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(self.database_path),
            )
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_core_state_lifecycle_works_on_sqlite(self):
        self.store.sync_template_presets(load_bundled_template_records())
        presets = self.store.available_template_presets()
        self.assertEqual(len(presets), 5)
        self.assertTrue(
            all(len(item["single_plan_json"]["locations"]) == 3 for item in presets)
        )

        player = self.store.register_player("ou_test", "北极星")
        self.assertTrue(player.consented)
        self.assertEqual(self.store.latest_consented_player().open_id, "ou_test")

        self.store.set_pending_interaction(
            "cli_test",
            "ou_test",
            "template_selection",
            {"catalog_version": "1.0"},
        )
        self.assertEqual(
            self.store.pending_interaction("cli_test", "ou_test")[
                "interaction_type"
            ],
            "template_selection",
        )

        self.store.create_world_draft(
            "draft1",
            "ou_test",
            "template_enrich",
            {"_stage": "mode_select", "preset_id": "echo_ship"},
        )
        draft = self.store.active_world_draft("ou_test")
        self.assertEqual(draft["brief_json"]["preset_id"], "echo_ship")

        self.store.create_session(
            "session1",
            "ou_test",
            "回声号",
            {
                "roles": [
                    {
                        "id": "navigator",
                        "name": "导航员",
                        "public_identity": "负责航线",
                        "secret": "收到未来警告",
                        "goal": "决定是否改道",
                    }
                ],
                "clues": [],
                "actions": [],
                "locations": [{"id": "bridge", "name": "驾驶舱"}],
                "state_variables": {"phase": "act_1"},
            },
        )
        self.store.assign_session_player(
            "session1",
            "ou_test",
            "navigator",
            "bridge",
        )
        self.store.set_session_status("session1", "running")
        context = self.store.private_scene_context("ou_test")
        self.assertEqual(context["session_id"], "session1")
        self.assertEqual(context["role_id"], "navigator")
        lifecycle_context = self.store.lifecycle_session_context("ou_test")
        self.assertEqual(lifecycle_context["participant_status"], "active")
        self.assertEqual(lifecycle_context["owner_open_id"], "ou_test")
        self.store.update_player_scene("session1", "ou_test", "engine_room")
        context = self.store.private_scene_context("ou_test")
        self.assertEqual(context["current_scene"], "engine_room")

        self.store.begin_player_exit("ou_test")
        self.store.finish_player_exit("session1", "ou_test")
        self.assertIsNone(self.store.private_scene_context("ou_test"))
        lifecycle_context = self.store.lifecycle_session_context("ou_test")
        self.assertEqual(
            lifecycle_context["participant_status"],
            "agent_controlled",
        )

        self.store.record_resource(
            "session1",
            "chat",
            "chat1",
            {"temporary": True},
        )
        self.assertEqual(len(self.store.session_resources("session1")), 1)

    def test_message_dedup_and_dialog_memory_work_on_sqlite(self):
        self.assertTrue(self.store.claim_incoming_message("om_1", "ou_test"))
        self.assertFalse(self.store.claim_incoming_message("om_1", "ou_test"))
        self.store.complete_incoming_message("om_1")

        self.store.append_dialog_turn(
            "cli_test",
            "ou_test",
            "lobby",
            "你好",
            "我在。",
            intent="help",
        )
        messages = self.store.dialog_memory("cli_test", "ou_test", "lobby")
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[-1]["intent"], "help")

        cleared = self.store.clear_dialog_memory("cli_test", "ou_test")
        self.assertEqual(cleared, 1)
        self.assertEqual(
            self.store.dialog_memory("cli_test", "ou_test", "lobby"),
            [],
        )

    def test_finished_session_is_retained_but_not_a_creation_conflict(self):
        minimal_plan = {"roles": [], "clues": [], "state_variables": {}}
        self.store.create_session(
            "finished_session",
            "ou_test",
            "已经结束的世界",
            minimal_plan,
        )
        self.store.set_session_status("finished_session", "finished")

        self.assertIsNone(self.store.latest_creation_conflict("ou_test"))
        self.assertEqual(
            self.store.latest_running_session("ou_test")["session_id"],
            "finished_session",
        )

        self.store.create_session(
            "running_session",
            "ou_test",
            "正在进行的新世界",
            minimal_plan,
        )
        self.store.set_session_status("running_session", "running")

        self.assertEqual(
            self.store.latest_creation_conflict("ou_test")["session_id"],
            "running_session",
        )

    def test_lore_search_usage_does_not_consume_creation_conversation_budget(self):
        self.store.record_llm_usage(
            owner_open_id="ou_test",
            draft_id="draft1",
            agent_name="LoreSearchProvider",
            purpose="external_lore_search",
            model_name="search-model",
            input_tokens=0,
            output_tokens=0,
            total_tokens=5000,
        )
        self.store.record_llm_usage(
            owner_open_id="ou_test",
            draft_id="draft1",
            agent_name="WorldCompilerAgent",
            purpose="world_discovery",
            model_name="chat-model",
            input_tokens=800,
            output_tokens=200,
            total_tokens=1000,
        )

        self.assertEqual(self.store.draft_llm_tokens("draft1"), 1000)


if __name__ == "__main__":
    unittest.main()
