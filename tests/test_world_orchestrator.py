import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.agents.world_compiler_agent import CompilationResponse
from src.application.deployment import DeploymentResult
from src.application.world_orchestrator import (
    RunningSessionConflictError,
    WorldDraftChangedError,
    WorldLoreGroundingRequiredError,
    WorldDraftNotReadyError,
    WorldCreationOrchestrator,
    load_creation_conflict,
    resolve_world_display_name,
)
from src.providers.llm import LLMUsage
from src.presentation_assets import (
    FREE_WORLD_PRESET_ID,
    PRESET_PRESENTATIONS,
    PRESET_SCENES,
)
from src.store import Player
from src.world_schema import GamePlan
from src.template_registry import load_bundled_template_records


ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    def __init__(
        self,
        mode="template_enrich",
        *,
        play_mode="single",
        player_count=1,
        preset_id="echo_ship",
        players=None,
        selected_ids=None,
        user_hook_ready=True,
    ) -> None:
        self.mode = mode
        self.play_mode = play_mode
        self.player_count = player_count
        self.preset_id = preset_id
        self.selected_ids = list(selected_ids or [])
        self.user_hook_ready = user_hook_ready
        self.deployed = None
        self.usage = []
        self.players = (
            [Player(open_id="ou_owner", codename="北极星", consented=True)]
            if players is None
            else list(players)
        )
        self.registered = []
        self.running_session = None
        self.ready = True
        self.templates = {
            item["preset_id"]: item for item in load_bundled_template_records()
        }

    def template_preset(self, preset_id):
        return self.templates.get(preset_id)

    def latest_running_session(self, owner_open_id):
        return self.running_session

    def latest_creation_conflict(self, owner_open_id):
        if self.running_session and self.running_session.get("status") != "finished":
            return self.running_session
        return None

    def ready_world_draft(self, owner_open_id):
        if not self.ready:
            return None
        return {
            "draft_id": "draft1",
            "owner_open_id": owner_open_id,
            "mode": self.mode,
            "status": "ready",
            "turn_count": 2,
            "brief_json": {
                "template_id": "three_act_mystery_v1",
                "preset_id": self.preset_id,
                "theme": "失联飞船",
                "hook": "飞船收到来自未来的航行日志",
                "player_count": self.player_count,
                "_play_mode": self.play_mode,
                "content_scale": "standard",
                "duration_minutes": 20,
                "tone": ["科幻", "轻悬疑"],
                "forbidden_topics": ["恐怖", "血腥"],
                "image_enabled": True,
                "_selected_player_ids": self.selected_ids,
                "_user_hook_ready": self.user_hook_ready,
            },
        }

    def consented_players(self, limit=6):
        return self.players[:limit]

    def register_player(self, open_id, codename):
        player = Player(open_id=open_id, codename=codename, consented=True)
        self.players.insert(0, player)
        self.registered.append(player)
        return player

    def mark_world_draft_deployed(self, draft_id, plan, session_id):
        self.deployed = (draft_id, plan, session_id)

    def record_llm_usage(self, **kwargs):
        self.usage.append(kwargs)


class FakeDeployment:
    def __init__(self) -> None:
        self.plan = None
        self.players = None
        self.organizer_open_id = None

    def deploy(self, plan, players, *, organizer_open_id):
        self.plan = plan
        self.players = list(players)
        self.organizer_open_id = organizer_open_id
        return DeploymentResult(
            session_id="session1",
            chat_id="chat1",
            document_id="doc1",
            document_url="https://example/doc1",
        )


class FakeCompiler:
    def compile(self, brief, template):
        data = json.loads(
            (ROOT / "content" / "echo_ship_single.json").read_text(encoding="utf-8")
        )
        data.update(
            brief_id=brief.brief_id,
            preset_id=brief.preset_id,
            title=brief.theme,
            premise=brief.hook,
            player_count=brief.player_count,
            duration_minutes=brief.duration_minutes,
        )
        presentation = PRESET_PRESENTATIONS[brief.preset_id]
        data["presentation"] = presentation
        data["actions"] = [
            action for action in data["actions"] if action["action"] != "enter"
        ]
        if brief.preset_id == FREE_WORLD_PRESET_ID:
            data["locations"] = [
                {
                    "id": presentation["scene_id"],
                    "name": presentation["scene_name"],
                    "visual_brief": "当前世界的中性入口空间。",
                    "unlock_clue": "C01",
                },
                {
                    "id": "second_scene",
                    "name": "第二场景",
                    "visual_brief": "与入口明显不同的调查地点。",
                    "unlock_clue": "C01",
                },
                {
                    "id": "third_scene",
                    "name": "第三场景",
                    "visual_brief": "承载最终证据的第三个调查地点。",
                    "unlock_clue": "C02",
                },
                {
                    "id": "fourth_scene",
                    "name": "第四场景",
                    "visual_brief": "用于完整体验额外铺垫的第四个调查地点。",
                    "unlock_clue": "C02",
                },
            ]
            data["clues"] = [
                clue for clue in data["clues"] if clue["id"] != "C05"
            ]
            scene_mapping = {
                "reactor_gallery": "second_scene",
                "navigation_observatory": "third_scene",
            }
            for action in data["actions"]:
                required_scene = action["bindings"].get("requires_scene")
                if required_scene in scene_mapping:
                    action["bindings"]["requires_scene"] = scene_mapping[
                        required_scene
                    ]
            data["actions"].extend(
                [
                    {
                        "action": "enter",
                        "target": presentation["scene_id"],
                        "rule_id": "enter_requires_clue",
                        "bindings": {"clue_id": "C01"},
                    },
                    {
                        "action": "enter",
                        "target": "second_scene",
                        "rule_id": "enter_requires_clue",
                        "bindings": {"clue_id": "C01"},
                    },
                    {
                        "action": "enter",
                        "target": "third_scene",
                        "rule_id": "enter_requires_clue",
                        "bindings": {"clue_id": "C02"},
                    },
                ]
            )
            for clue in data["clues"]:
                clue["document"]["image_asset"] = None
        else:
            data["locations"] = [
                {
                    "id": scene["id"],
                    "name": scene["name"],
                    "visual_brief": scene["visual_brief"],
                    "unlock_clue": "C01",
                }
                for scene in PRESET_SCENES[brief.preset_id]
            ]
            data["actions"].extend(
                {
                    "action": "enter",
                    "target": scene["id"],
                    "rule_id": "enter_requires_clue",
                    "bindings": {"clue_id": "C01"},
                }
                for scene in PRESET_SCENES[brief.preset_id]
            )
        if brief.player_count > len(data["roles"]):
            base_role = dict(data["roles"][0])
            data["roles"] = [
                {
                    **base_role,
                    "id": f"player_{index + 1}",
                    "name": f"玩家{index + 1}",
                }
                for index in range(brief.player_count)
            ]
            for clue in data["clues"]:
                if clue.get("initial_owner_role"):
                    clue["initial_owner_role"] = "player_1"
        if brief.player_count > 1:
            for act in data["acts"][:2]:
                act["exit_trigger"]["rule_id"] = "clue_revealed"
            for action in data["actions"]:
                if action["action"] != "commit":
                    continue
                action["action"] = "reveal"
                action["rule_id"] = "clue_revealed"
        return CompilationResponse(
            plan=GamePlan.model_validate(data),
            usage=LLMUsage(input_tokens=100, output_tokens=50, total_tokens=150),
        )


class WrongPresetCompiler(FakeCompiler):
    def compile(self, brief, template):
        response = super().compile(brief, template)
        return CompilationResponse(
            plan=response.plan.model_copy(update={"preset_id": "echo_ship"}),
            usage=response.usage,
        )


class CancellingCompiler(FakeCompiler):
    def __init__(self, store) -> None:
        self.store = store

    def compile(self, brief, template):
        response = super().compile(brief, template)
        self.store.ready = False
        return response


SETTINGS = SimpleNamespace(
    llm_model="fake-model",
)


class WorldOrchestratorTests(unittest.TestCase):
    def test_existing_work_name_comes_from_grounded_lore_not_episode_title(self):
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        ).model_copy(update={"title": "退婚当日：萧家大厅的抉择"})
        brief = SimpleNamespace(
            theme="斗破苍穹退婚当日",
            reference_lore=SimpleNamespace(
                summary="【作品与版本】本局采用《斗破苍穹》的公开世界观。",
                query="我想玩斗破苍穹退婚当日",
            ),
        )

        self.assertEqual(resolve_world_display_name(brief, plan), "斗破苍穹")

    def test_running_session_raises_typed_conflict_without_touching_draft(self):
        store = FakeStore()
        store.running_session = {
            "session_id": "running1",
            "title": "上一局",
            "status": "running",
        }

        with self.assertRaises(RunningSessionConflictError) as caught:
            WorldCreationOrchestrator(
                SETTINGS,
                store,
                deployment=FakeDeployment(),
            ).confirm("ou_owner")

        self.assertEqual(caught.exception.session["session_id"], "running1")
        self.assertIsNone(store.deployed)

    def test_legacy_existing_work_draft_without_lore_cannot_compile(self):
        store = FakeStore(
            "free_description",
            preset_id=FREE_WORLD_PRESET_ID,
            user_hook_ready=True,
        )
        original_ready = store.ready_world_draft

        def ready_with_existing_work(owner_open_id):
            draft = original_ready(owner_open_id)
            draft["brief_json"]["_canonical_text"] = "我想玩斗罗大陆蓝电霸王龙武魂"
            return draft

        store.ready_world_draft = ready_with_existing_work
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_required_for_existing_works=True,
        )

        with self.assertRaises(WorldLoreGroundingRequiredError):
            WorldCreationOrchestrator(
                settings,
                store,
                compiler=FakeCompiler(),
                deployment=FakeDeployment(),
            ).confirm("ou_owner")

    def test_explicit_model_no_search_decision_can_compile_without_lore(self):
        store = FakeStore(
            "free_description",
            preset_id=FREE_WORLD_PRESET_ID,
            user_hook_ready=True,
        )
        original_ready = store.ready_world_draft

        def ready_with_model_decision(owner_open_id):
            draft = original_ready(owner_open_id)
            draft["brief_json"]["_canonical_text"] = "基于《斗罗大陆》的世界观"
            draft["brief_json"]["_lore_search_decision"] = "not_needed"
            return draft

        store.ready_world_draft = ready_with_model_decision
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_required_for_existing_works=True,
        )
        deployment = FakeDeployment()

        WorldCreationOrchestrator(
            settings,
            store,
            compiler=FakeCompiler(),
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertIsNotNone(deployment.plan)

    def test_finished_session_does_not_block_a_new_game(self):
        store = FakeStore("template_enrich")
        store.running_session = {
            "session_id": "finished1",
            "title": "已结束的上一局",
            "status": "finished",
        }
        deployment = FakeDeployment()

        result = WorldCreationOrchestrator(
            SETTINGS,
            store,
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertFalse(result.used_llm)
        self.assertIsNotNone(store.deployed)
        self.assertEqual(deployment.organizer_open_id, "ou_owner")

    def test_shared_conflict_loader_excludes_finished_for_every_entry_point(self):
        store = FakeStore()
        store.running_session = {
            "session_id": "finished1",
            "title": "历史游戏",
            "status": "finished",
        }
        self.assertIsNone(load_creation_conflict(store, "ou_owner"))

        store.running_session["status"] = "running"
        self.assertEqual(
            load_creation_conflict(store, "ou_owner")["session_id"],
            "finished1",
        )

    def test_template_single_player_deploys_without_llm(self) -> None:
        store = FakeStore("template_enrich")
        deployment = FakeDeployment()
        result = WorldCreationOrchestrator(
            SETTINGS, store, deployment=deployment
        ).confirm("ou_owner")

        self.assertFalse(result.used_llm)
        self.assertEqual(deployment.plan["player_count"], 1)
        self.assertEqual(store.deployed[2], "session1")
        self.assertEqual(store.usage, [])

    def test_single_player_organizer_is_registered_as_a_player(self) -> None:
        store = FakeStore("template_enrich", players=[])
        deployment = FakeDeployment()

        result = WorldCreationOrchestrator(
            SETTINGS, store, deployment=deployment
        ).confirm("ou_owner")

        self.assertFalse(result.used_llm)
        self.assertEqual(len(store.registered), 1)
        self.assertEqual(store.registered[0].open_id, "ou_owner")
        self.assertEqual(store.registered[0].codename, "发起人")
        self.assertEqual(deployment.organizer_open_id, "ou_owner")
        self.assertEqual(deployment.players[0].open_id, "ou_owner")

    def test_multiplayer_uses_exact_roster_selected_by_card(self) -> None:
        players = [
            Player(open_id="ou_a", codename="甲", consented=True),
            Player(open_id="ou_b", codename="乙", consented=True),
            Player(open_id="ou_c", codename="丙", consented=True),
        ]
        store = FakeStore(
            "free_description",
            play_mode="multiplayer",
            player_count=3,
            players=players,
            selected_ids=["ou_owner", "ou_b", "ou_a"],
        )
        deployment = FakeDeployment()

        WorldCreationOrchestrator(
            SETTINGS,
            store,
            compiler=FakeCompiler(),
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertEqual(
            [player.open_id for player in deployment.players],
            ["ou_owner", "ou_b", "ou_a"],
        )

    def test_two_player_multiplayer_compiles_and_deploys_exact_pair(self) -> None:
        players = [
            Player(open_id="ou_a", codename="甲", consented=True),
        ]
        store = FakeStore(
            "free_description",
            play_mode="multiplayer",
            player_count=2,
            players=players,
            selected_ids=["ou_owner", "ou_a"],
        )
        deployment = FakeDeployment()

        WorldCreationOrchestrator(
            SETTINGS,
            store,
            compiler=FakeCompiler(),
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertEqual(deployment.plan["player_count"], 2)
        self.assertEqual(len(deployment.plan["roles"]), 2)
        self.assertEqual(
            [player.open_id for player in deployment.players],
            ["ou_owner", "ou_a"],
        )

    def test_free_description_compiles_once_and_records_usage(self) -> None:
        store = FakeStore("free_description")
        deployment = FakeDeployment()
        result = WorldCreationOrchestrator(
            SETTINGS,
            store,
            compiler=FakeCompiler(),
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertTrue(result.used_llm)
        self.assertEqual(result.llm_tokens, 150)
        self.assertEqual(len(store.usage), 1)
        self.assertEqual(deployment.plan["preset_id"], FREE_WORLD_PRESET_ID)
        self.assertEqual(
            deployment.plan["presentation"]["image_asset"],
            FREE_WORLD_PRESET_ID,
        )

    def test_free_description_forces_control_preset_before_runtime_validation(self) -> None:
        store = FakeStore("free_description")
        deployment = FakeDeployment()

        WorldCreationOrchestrator(
            SETTINGS,
            store,
            compiler=WrongPresetCompiler(),
            deployment=deployment,
        ).confirm("ou_owner")

        self.assertEqual(deployment.plan["preset_id"], FREE_WORLD_PRESET_ID)
        self.assertEqual(len(deployment.plan["actions"]), 14)

    def test_free_description_without_user_hook_is_rejected_before_compile(self) -> None:
        store = FakeStore("free_description", user_hook_ready=False)
        compiler = FakeCompiler()
        deployment = FakeDeployment()

        with self.assertRaises(WorldDraftNotReadyError):
            WorldCreationOrchestrator(
                SETTINGS,
                store,
                compiler=compiler,
                deployment=deployment,
            ).confirm("ou_owner")

        self.assertIsNone(deployment.plan)
        self.assertEqual(store.usage, [])

    def test_changed_draft_is_rejected_after_compile_before_deployment(self) -> None:
        store = FakeStore("free_description")
        deployment = FakeDeployment()

        with self.assertRaises(WorldDraftChangedError):
            WorldCreationOrchestrator(
                SETTINGS,
                store,
                compiler=CancellingCompiler(store),
                deployment=deployment,
            ).confirm("ou_owner")

        self.assertIsNone(deployment.plan)
        self.assertIsNone(store.deployed)

    def test_compiled_callback_runs_before_deployment(self) -> None:
        store = FakeStore("free_description")
        deployment = FakeDeployment()
        callback_states = []

        WorldCreationOrchestrator(
            SETTINGS,
            store,
            compiler=FakeCompiler(),
            deployment=deployment,
        ).confirm(
            "ou_owner",
            on_compiled=lambda: callback_states.append(deployment.plan),
        )

        self.assertEqual(callback_states, [None])
        self.assertIsNotNone(deployment.plan)

    def test_explicit_multiplayer_does_not_silently_downgrade(self) -> None:
        store = FakeStore(
            "template_enrich", play_mode="multiplayer", player_count=3
        )
        with self.assertRaisesRegex(RuntimeError, "选择了 3 人的多人体验"):
            WorldCreationOrchestrator(
                SETTINGS, store, deployment=FakeDeployment()
            ).confirm("ou_owner")

    def test_legacy_draft_without_play_mode_does_not_downgrade_to_single(self) -> None:
        store = FakeStore(
            "template_enrich",
            play_mode=None,
            player_count=3,
        )
        with self.assertRaisesRegex(RuntimeError, "草稿需要 3 人"):
            WorldCreationOrchestrator(
                SETTINGS, store, deployment=FakeDeployment()
            ).confirm("ou_owner")

    def test_fixed_template_uses_selected_preset_plan(self) -> None:
        store = FakeStore(preset_id="fog_harbor_radio")
        deployment = FakeDeployment()
        WorldCreationOrchestrator(
            SETTINGS, store, deployment=deployment
        ).confirm("ou_owner")
        self.assertEqual(deployment.plan["preset_id"], "fog_harbor_radio")
        self.assertEqual(
            deployment.plan["presentation"]["scene_id"], "broadcast_booth"
        )


if __name__ == "__main__":
    unittest.main()
