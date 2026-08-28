import copy
import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from src.application.runtime_affordances import RuntimeAffordanceService
from src.gameplan import GamePlanError, load_compiled_world, load_single_player_plan
from src.world_schema import (
    GamePlan,
    GeneratedGamePlanContent,
    RealityMode,
    WorldBrief,
    WorldTemplate,
    assemble_free_world_game_plan,
    validate_compilation,
)


ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "content" / "echo_ship_single.json"
BRIEF_PATH = ROOT / "content" / "world_briefs" / "echo_ship_single_v1.json"
TEMPLATE_PATH = ROOT / "content" / "world_templates" / "three_act_mystery_v1.json"


class GamePlanTests(unittest.TestCase):
    def _free_compilation_case(self) -> tuple[WorldBrief, WorldTemplate, dict]:
        brief_data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
        brief_data.update(
            preset_id="free_world",
            theme="记忆潮汐",
            hook="城市每天退去一段公共记忆，玩家必须找到保留下来的现实痕迹。",
        )
        brief = WorldBrief.model_validate(brief_data)
        template = WorldTemplate.model_validate_json(
            TEMPLATE_PATH.read_text(encoding="utf-8")
        )

        plan_data = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan_data.update(
            preset_id="free_world",
            title=brief.theme,
            premise=brief.hook,
            presentation={
                "scene_id": "world_threshold",
                "scene_name": "世界交界处",
                "opening_speaker_id": "world_guide",
                "broadcast_speaker_id": "anomaly_signal",
                "image_asset": "free_world",
            },
        )
        scene_ids = {
            "bridge": "world_threshold",
            "reactor_gallery": "memory_alley",
            "navigation_observatory": "tide_archive",
        }
        scene_names = {
            "world_threshold": "世界交界处",
            "memory_alley": "褪色街巷",
            "tide_archive": "潮汐档案馆",
        }
        for location in plan_data["locations"]:
            location["id"] = scene_ids[location["id"]]
            location["name"] = scene_names[location["id"]]
            location["visual_brief"] = f"{location['name']}里留下可供调查的现实痕迹。"
        plan_data["locations"].append(
            {
                "id": "branch_gallery",
                "name": "分支回廊",
                "visual_brief": "分支回廊展示额外调查方向与世界变化留下的痕迹。",
                "unlock_clue": "C02",
            }
        )
        for action in plan_data["actions"]:
            if action["target"] in scene_ids:
                action["target"] = scene_ids[action["target"]]
            required_scene = action["bindings"].get("requires_scene")
            if required_scene in scene_ids:
                action["bindings"]["requires_scene"] = scene_ids[required_scene]
        for clue in plan_data["clues"]:
            clue["document"]["image_asset"] = None
        plan_data["clues"] = [
            clue for clue in plan_data["clues"] if clue["id"] != "C05"
        ]
        return brief, template, plan_data

    @staticmethod
    def _generated_content(plan_data: dict) -> GeneratedGamePlanContent:
        return GeneratedGamePlanContent.model_validate(
            {
                "title": plan_data["title"],
                "premise": plan_data["premise"],
                "acts": [
                    {
                        key: act[key]
                        for key in (
                            "name",
                            "goal",
                            "entry_beat",
                            "public_options",
                            "private_options",
                        )
                    }
                    for act in plan_data["acts"]
                ],
                "public_intro": plan_data["public_intro"],
                "group_broadcast": plan_data["group_broadcast"],
                "roles": [
                    {
                        key: role[key]
                        for key in ("name", "public_identity", "secret", "goal")
                    }
                    for role in plan_data["roles"]
                ],
                "clues": [
                    {
                        "title": clue["title"],
                        "content": clue["content"],
                        "document": {
                            key: value
                            for key, value in clue["document"].items()
                            if key != "image_asset"
                        },
                    }
                    for clue in plan_data["clues"]
                ],
                "locations": [
                    {
                        "name": location["name"],
                        "visual_brief": location["visual_brief"],
                        "visible_characters": location.get(
                            "visible_characters", []
                        ),
                        "key_objects": location.get("key_objects", []),
                    }
                    for location in plan_data["locations"]
                ],
                "timed_events": [
                    {
                        key: event[key]
                        for key in (
                            "title",
                            "public_beat",
                            "announcement_tease",
                            "followup_options",
                        )
                    }
                    for event in plan_data["timed_events"]
                ],
                "endings": [
                    {"name": ending["name"], "public_beat": ending["public_beat"]}
                    for ending in plan_data["endings"]
                ],
            }
        )

    def test_accepts_compiled_world(self) -> None:
        plan = load_compiled_world(BRIEF_PATH, TEMPLATE_PATH, PLAN_PATH)
        self.assertEqual(len(plan["acts"]), 3)
        self.assertEqual(len(plan["roles"]), 1)
        self.assertEqual(plan["template_version"], "1.0")

    def test_accepts_free_world_using_template_generation_limits(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan = GamePlan.model_validate(plan_data)

        result = validate_compilation(brief, template, plan)

        self.assertEqual(len(result.locations), 4)
        self.assertEqual(len(result.clues), 5)
        self.assertEqual(len(result.actions), 14)
        self.assertTrue(
            all(
                clue.document is not None and clue.document.image_asset is None
                for clue in result.clues
            )
        )

    def test_content_assembler_accepts_short_minimum_without_model_control_fields(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        brief = WorldBrief.model_validate(
            {
                **brief.model_dump(mode="json"),
                "content_scale": "short",
                "duration_minutes": 15,
            }
        )
        plan_data["locations"] = plan_data["locations"][:3]
        plan_data["locations"][0]["name"] = "中央记忆广场"
        plan_data["locations"][0]["visible_characters"] = [
            "记得旧世界的城市维护员",
            "围在告示牌前的居民",
        ]
        plan_data["locations"][0]["key_objects"] = [
            "被涂空的城市日历",
            "停止走动的日晷",
        ]
        plan_data["clues"] = plan_data["clues"][:4]
        content = self._generated_content(plan_data)

        plan = assemble_free_world_game_plan(brief, template, content)
        result = validate_compilation(brief, template, plan)

        self.assertEqual(len(result.locations), 3)
        self.assertEqual(len(result.clues), 4)
        self.assertEqual(result.preset_id, "free_world")
        self.assertEqual(result.locations[0].name, "中央记忆广场")
        self.assertEqual(result.presentation.scene_name, "中央记忆广场")
        self.assertEqual(
            result.locations[0].visible_characters,
            ["记得旧世界的城市维护员", "围在告示牌前的居民"],
        )
        self.assertEqual(
            result.locations[0].key_objects,
            ["被涂空的城市日历", "停止走动的日晷"],
        )
        self.assertEqual(set(result.state_variables), set(template.state_schema))
        self.assertEqual(
            {item.resource_type for item in result.resource_plan},
            set(template.required_resource_types),
        )
        c03_progression = next(
            action
            for action in result.actions
            if action.action.value in {"commit", "reveal"}
            and action.bindings.get("clue_id") == "C03"
        )
        self.assertNotIn("requires_event", c03_progression.bindings)

    def test_content_assembler_accepts_long_maximum_with_variable_counts(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        brief = WorldBrief.model_validate(
            {
                **brief.model_dump(mode="json"),
                "content_scale": "long",
                "duration_minutes": 30,
            }
        )
        plan_data["locations"].append(
            {
                "id": "fifth_scene",
                "name": "第五场景",
                "visual_brief": "第五处地点呈现与前四处不同的世界后果与收束线索。",
                "unlock_clue": "C02",
            }
        )
        source_plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        c05 = copy.deepcopy(
            next(clue for clue in source_plan["clues"] if clue["id"] == "C05")
        )
        c05["document"]["image_asset"] = None
        plan_data["clues"].append(c05)
        extra_ending = copy.deepcopy(plan_data["endings"][0])
        extra_ending["name"] = "保留第三条道路"
        plan_data["endings"].append(extra_ending)
        content = self._generated_content(plan_data)

        plan = assemble_free_world_game_plan(brief, template, content)
        result = validate_compilation(brief, template, plan)

        self.assertEqual(len(result.locations), 5)
        self.assertEqual(len(result.clues), 6)
        self.assertEqual(len(result.endings), 3)
        self.assertEqual(
            len(result.actions),
            (len(result.clues) - 1)
            + 2
            + len(result.locations)
            + 2
            + len(result.endings),
        )

    def test_free_single_player_rejects_npc_as_the_playable_role(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["roles"][0].update(
            name="老杰克",
            public_identity="圣魂村前任村长，带你离开村子的引路人",
            secret="他知道多年前的异变真相",
            goal="护送你抵达下一座城镇",
        )
        plan_data["acts"][0]["public_options"][0] = (
            "检查老杰克有没有给你留下有用的东西"
        )
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "玩家角色视角冲突"):
            validate_compilation(brief, template, plan)

    def test_free_world_repairs_only_mechanical_role_and_scene_links(self) -> None:
        _, _, plan_data = self._free_compilation_case()
        c00 = next(clue for clue in plan_data["clues"] if clue["id"] == "C00")
        c00["initial_owner_role"] = "invented_role"
        opening = plan_data["presentation"]["scene_id"]
        expected_entries = {
            location["id"]
            for location in plan_data["locations"]
            if location["id"] != opening
        }
        plan_data["actions"] = [
            action
            for action in plan_data["actions"]
            if not (
                action["action"] == "enter"
                and action["target"] in expected_entries
            )
        ]

        plan = GamePlan.model_validate(plan_data)

        repaired_c00 = next(clue for clue in plan.clues if clue.id == "C00")
        enter_targets = {
            action.target for action in plan.actions if action.action.value == "enter"
        }
        self.assertEqual(repaired_c00.initial_owner_role, plan.roles[0].id)
        self.assertTrue(expected_entries <= enter_targets)

    def test_free_world_normalizes_enter_action_to_runtime_contract(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        enter = next(
            action
            for action in plan_data["actions"]
            if action["action"] == "enter"
            and action["target"] != plan_data["presentation"]["scene_id"]
        )
        location_id = enter["target"]
        location_index = next(
            index
            for index, location in enumerate(plan_data["locations"])
            if location["id"] == location_id
        )
        clue_id = ("C01", "C01", "C02")[min(location_index, 2)]
        enter["target"] = f"enter_{location_id}"
        enter["bindings"] = {
            "requires_clue": clue_id,
            "target_location": location_id,
        }

        plan = GamePlan.model_validate(plan_data)
        result = validate_compilation(brief, template, plan)
        repaired = next(
            action
            for action in result.actions
            if action.action.value == "enter" and action.target == location_id
        )

        self.assertEqual(repaired.bindings, {"clue_id": clue_id})

    def test_free_world_rejects_scene_count_beyond_image_budget(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        extra_location = copy.deepcopy(plan_data["locations"][-1])
        extra_location.update(
            id="overflow_scene",
            name="多余场景",
            visual_brief="这个额外场景会突破当前动态图片预算。",
        )
        plan_data["locations"].append(extra_location)
        extra_enter = copy.deepcopy(
            next(
                action
                for action in plan_data["actions"]
                if action["action"] == "enter"
            )
        )
        extra_enter["target"] = "overflow_scene"
        plan_data["actions"].append(extra_enter)
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "场景数超出当前内容量预算"):
            validate_compilation(brief, template, plan)

    def test_free_world_rejects_invented_local_clue_image(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["clues"][1]["document"]["image_asset"] = "made-up-clue.png"
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "不能虚构本地图片文件名"):
            validate_compilation(brief, template, plan)

    def test_free_world_ignores_model_invented_extra_action_slot(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        extra_action = copy.deepcopy(plan_data["actions"][0])
        extra_action["target"] = "redundant_investigation"
        plan_data["actions"].append(extra_action)
        plan = GamePlan.model_validate(plan_data)

        result = validate_compilation(brief, template, plan)
        self.assertEqual(len(result.actions), 14)
        self.assertNotIn("redundant_investigation", {item.target for item in result.actions})

    def test_standard_free_world_rejects_extra_events_and_endings(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        extra_event = copy.deepcopy(plan_data["timed_events"][0])
        extra_event["id"] = "extra_pulse"
        plan_data["timed_events"].append(extra_event)
        extra_ending = copy.deepcopy(plan_data["endings"][0])
        extra_ending["id"] = "extra_ending"
        extra_ending["trigger"]["bindings"]["choice"] = "extra_choice"
        plan_data["endings"].append(extra_ending)

        plan = GamePlan.model_validate(plan_data)
        with self.assertRaisesRegex(ValueError, "剧情脉冲数量|结局数量"):
            validate_compilation(brief, template, plan)

    def test_long_free_world_accepts_three_endings_with_derived_actions(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        brief = WorldBrief.model_validate(
            {
                **brief.model_dump(mode="json"),
                "content_scale": "long",
                "duration_minutes": 30,
            }
        )
        plan_data.update(content_scale="long", duration_minutes=30)
        plan_data["locations"].append(
            {
                "id": "fourth_scene",
                "name": "第四场景",
                "visual_brief": "第四处场景用于承载丰富体验的额外调查与结局铺垫。",
                "unlock_clue": "C02",
            }
        )
        extra_ending = copy.deepcopy(plan_data["endings"][0])
        extra_ending["id"] = "extra_ending"
        extra_ending["trigger"]["bindings"]["choice"] = "extra_choice"
        plan_data["endings"].append(extra_ending)

        plan = GamePlan.model_validate(plan_data)
        result = validate_compilation(brief, template, plan)

        self.assertEqual(len(result.endings), 3)
        self.assertEqual(
            sum(action.action.value == "choose" for action in result.actions),
            3,
        )

    def test_free_world_assigns_missing_scene_unlocks_before_action_compile(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["locations"][1]["unlock_clue"] = None
        plan_data["locations"][2]["unlock_clue"] = "invented_clue"

        plan = GamePlan.model_validate(plan_data)
        result = validate_compilation(brief, template, plan)

        self.assertEqual(len(result.actions), 14)
        self.assertEqual(
            {action.target for action in result.actions if action.action.value == "enter"},
            {location.id for location in result.locations},
        )

    def test_free_world_expands_summary_endings_to_three_part_closure(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        for ending in plan_data["endings"]:
            ending["public_beat"] = "选择完成，异常逐渐平息。"

        plan = GamePlan.model_validate(plan_data)
        result = validate_compilation(brief, template, plan)

        for ending in result.endings:
            paragraphs = [
                part for part in ending.public_beat.split("\n\n") if part.strip()
            ]
            self.assertGreaterEqual(len(paragraphs), 3)
            self.assertGreaterEqual(len(ending.public_beat), 160)

    def test_free_world_action_labels_use_story_options_without_spoiler_title(self) -> None:
        brief, template, plan_data = self._free_compilation_case()

        plan = GamePlan.model_validate(plan_data)
        result = validate_compilation(brief, template, plan)
        c01 = next(clue for clue in result.clues if clue.id == "C01")
        actions = [
            item
            for item in result.actions
            if item.bindings.get("clue_id") == "C01"
            and item.action.value == "investigate"
        ]
        labels = {str(action.bindings["player_label"]) for action in actions}

        self.assertEqual(len(actions), 2)
        self.assertTrue(labels.issubset(set(result.acts[0].private_options + result.acts[0].public_options)))
        self.assertTrue(all(c01.title not in label for label in labels))

    def test_light_free_world_keeps_two_routes_in_each_investigation_act(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        brief = WorldBrief.model_validate(
            {
                **brief.model_dump(mode="json"),
                "content_scale": "short",
                "duration_minutes": 15,
            }
        )
        plan_data["locations"] = plan_data["locations"][:3]
        plan_data["clues"] = plan_data["clues"][:4]

        plan = assemble_free_world_game_plan(
            brief,
            template,
            self._generated_content(plan_data),
        )
        result = validate_compilation(brief, template, plan)

        route_counts = {
            clue_id: sum(
                1
                for action in result.actions
                if action.action.value == "investigate"
                and action.bindings.get("clue_id") == clue_id
            )
            for clue_id in ("C01", "C02")
        }
        self.assertEqual(route_counts, {"C01": 2, "C02": 2})
        initial_runtime = {
            "state_variables": {**result.state_variables, "phase": "act_1"},
            "known_clues_by_role": {result.roles[0].id: ["C00"]},
            "committed_clue_ids": [],
            "public_clue_ids": [],
            "completed_timed_events": [],
        }
        first_steps = RuntimeAffordanceService().next_steps(
            result,
            initial_runtime,
            result.roles[0].id,
        )
        first_route_labels = {
            str(action.bindings["player_label"])
            for action in result.actions
            if action.action.value == "investigate"
            and action.bindings.get("clue_id") == "C01"
        }
        self.assertEqual(len(first_steps), 2)
        self.assertEqual(set(first_steps), first_route_labels)
        progression_labels = [
            str(action.bindings.get("player_label") or "")
            for action in result.actions
            if action.action.value in {"commit", "reveal"}
        ]
        self.assertTrue(all("主线证据" not in label for label in progression_labels))

    def test_free_world_replaces_overlong_model_action_label(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["actions"][0]["bindings"]["player_label"] = "检查" * 30
        plan = GamePlan.model_validate(plan_data)

        result = validate_compilation(brief, template, plan)
        labels = [
            str(action.bindings.get("player_label") or "")
            for action in result.actions
            if action.bindings.get("player_label")
        ]
        self.assertTrue(all(len(label) <= 48 for label in labels))

    def test_free_world_replaces_duplicate_model_action_labels(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["actions"][1]["bindings"]["player_label"] = plan_data[
            "actions"
        ][0]["bindings"]["player_label"]
        plan = GamePlan.model_validate(plan_data)

        result = validate_compilation(brief, template, plan)
        labels = [
            str(action.bindings.get("player_label") or "")
            for action in result.actions
            if action.bindings.get("player_label")
        ]
        self.assertEqual(len(labels), len(set(labels)))

    def test_free_world_replaces_model_action_rule_mismatch(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["actions"][0]["rule_id"] = "enter_requires_clue"
        plan = GamePlan.model_validate(plan_data)

        result = validate_compilation(brief, template, plan)
        self.assertEqual(result.actions[0].rule_id.value, "investigate_unlocks_clue")

    def test_compilation_rejects_template_state_extension(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["state_variables"]["model_owned_secret"] = True
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "状态字段必须与模板完全一致"):
            validate_compilation(brief, template, plan)

    def test_compilation_rejects_presentation_asset_override(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["presentation"]["opening_speaker_id"] = "echo_system"
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "场景、角色或图片方案"):
            validate_compilation(brief, template, plan)

    def test_compilation_rejects_resource_type_extension(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["resource_plan"].append(
            {
                "logical_id": "external_operation",
                "resource_type": "external_api",
                "temporary": True,
                "cleanup_action": "delete_document",
            }
        )
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "不能新增外部操作"):
            validate_compilation(brief, template, plan)

    def test_compilation_rejects_non_temporary_template_resource(self) -> None:
        brief, template, plan_data = self._free_compilation_case()
        plan_data["resource_plan"][0]["temporary"] = False
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "可清理的临时资源"):
            validate_compilation(brief, template, plan)

    def test_accepts_bundled_single_player_plan(self) -> None:
        plan = load_single_player_plan(PLAN_PATH)
        self.assertEqual(plan["player_count"], 1)

    def test_all_fixed_timed_events_have_player_facing_titles(self) -> None:
        for plan_path in sorted((ROOT / "content").glob("*_single.json")):
            with self.subTest(plan=plan_path.name):
                plan = GamePlan.model_validate_json(
                    plan_path.read_text(encoding="utf-8")
                )
                self.assertTrue(plan.timed_events)
                self.assertTrue(all(event.title for event in plan.timed_events))
                self.assertTrue(
                    all(
                        event.trigger_after_clue == "C02"
                        for event in plan.timed_events
                    )
                )
                self.assertTrue(
                    all("世界发生变化" not in event.title for event in plan.timed_events)
                )
                self.assertTrue(
                    all(
                        "这个时间" not in (event.announcement_tease or "")
                        and "到达这个时间" not in event.public_beat
                        for event in plan.timed_events
                    )
                )

    def test_all_fixed_templates_have_real_parallel_story_options(self) -> None:
        for plan_path in sorted((ROOT / "content").glob("*_single.json")):
            with self.subTest(plan=plan_path.name):
                plan = GamePlan.model_validate_json(
                    plan_path.read_text(encoding="utf-8")
                )
                self.assertTrue({"C04", "C05"} <= {clue.id for clue in plan.clues})
                self.assertGreaterEqual(len(plan.acts[0].private_options), 3)
                self.assertGreaterEqual(len(plan.acts[1].private_options), 2)
                self.assertTrue(
                    all(len(act.public_options) >= 2 for act in plan.acts)
                )

    def test_all_fixed_investigation_buttons_are_non_spoiler_labels(self) -> None:
        for plan_path in sorted((ROOT / "content").glob("*_single.json")):
            with self.subTest(plan=plan_path.name):
                plan = GamePlan.model_validate_json(
                    plan_path.read_text(encoding="utf-8")
                )
                clues = {clue.id: clue for clue in plan.clues}
                investigations = [
                    action
                    for action in plan.actions
                    if action.action.value == "investigate"
                ]
                self.assertEqual(len(investigations), 5)
                for action in investigations:
                    clue_id = str(action.bindings["clue_id"])
                    label = str(action.bindings.get("player_label") or "")
                    self.assertTrue(label)
                    self.assertNotIn(clues[clue_id].title, label)

                opening_labels = {
                    str(action.bindings["player_label"])
                    for action in investigations
                    if action.bindings.get("requires_phase") == "act_1"
                }
                self.assertTrue(
                    opening_labels.issubset(set(plan.acts[0].private_options))
                )
                self.assertTrue(
                    all(event.announcement_tease for event in plan.timed_events)
                )
                self.assertTrue(
                    all(
                        len(event.followup_options) >= 2
                        for event in plan.timed_events
                    )
                )

    def test_fog_template_uses_one_24_hour_audio_loop_rule(self) -> None:
        plan_text = (ROOT / "content" / "fog_harbor_radio_single.json").read_text(
            encoding="utf-8"
        )
        brief_text = (
            ROOT / "content" / "world_briefs" / "fog_harbor_radio_single_v1.json"
        ).read_text(encoding="utf-8")
        plan = GamePlan.model_validate_json(plan_text)

        self.assertNotIn("十年前的同频磁带", plan_text)
        self.assertNotIn("七分钟", plan_text)
        self.assertIn("二十四小时备份录音", plan_text)
        self.assertIn("声音和录音时间戳", brief_text)
        c03 = next(clue for clue in plan.clues if clue.id == "C03")
        self.assertIn("明晚仍在值班的你", c03.content)
        self.assertTrue(
            all("电台从城市档案中被抹去" not in ending.public_beat for ending in plan.endings)
        )

    def test_fixed_templates_declare_matching_reality_contracts(self) -> None:
        expected = {
            "echo_ship": RealityMode.SPECULATIVE,
            "fog_harbor_radio": RealityMode.SUPERNATURAL,
            "deep_sea_archive": RealityMode.SPECULATIVE,
            "time_museum": RealityMode.SUPERNATURAL,
            "snow_cable_car": RealityMode.SUPERNATURAL,
        }
        for preset_id, reality_mode in expected.items():
            with self.subTest(preset_id=preset_id):
                brief = WorldBrief.model_validate_json(
                    (
                        ROOT
                        / "content"
                        / "world_briefs"
                        / f"{preset_id}_single_v1.json"
                    ).read_text(encoding="utf-8")
                )
                plan = GamePlan.model_validate_json(
                    (ROOT / "content" / f"{preset_id}_single.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertEqual(brief.reality_mode, reality_mode)
                self.assertEqual(plan.reality_mode, reality_mode)

    def test_snow_template_uses_one_consistent_17_minute_overlap_rule(self) -> None:
        plan_text = (ROOT / "content" / "snow_cable_car_single.json").read_text(
            encoding="utf-8"
        )
        plan = GamePlan.model_validate_json(plan_text)
        self.assertEqual(plan.reality_mode, RealityMode.SUPERNATURAL)
        self.assertNotIn("明日车票", plan_text)
        self.assertNotIn("声音都会少一个", plan_text)
        self.assertIn("每隔十七分钟", plan_text)
        self.assertIn("五名旧乘客", plan_text)
        self.assertIn("一个周期后的你", plan_text)
        self.assertTrue(
            all("五名" in ending.public_beat for ending in plan.endings)
        )

    def test_each_template_core_anomalies_are_covered_by_its_world_rules(self) -> None:
        briefs = {
            preset_id: WorldBrief.model_validate_json(
                (
                    ROOT
                    / "content"
                    / "world_briefs"
                    / f"{preset_id}_single_v1.json"
                ).read_text(encoding="utf-8")
            )
            for preset_id in (
                "echo_ship",
                "fog_harbor_radio",
                "deep_sea_archive",
                "time_museum",
                "snow_cable_car",
            )
        }
        rules = {
            preset_id: "\n".join(brief.world_rules)
            for preset_id, brief in briefs.items()
        }
        self.assertIn("七分钟", rules["echo_ship"])
        self.assertIn("船员记忆", rules["echo_ship"])
        self.assertIn("实体不能穿过", rules["fog_harbor_radio"])
        self.assertIn("本地设备", rules["fog_harbor_radio"])
        self.assertIn("维护员生物模板", rules["deep_sea_archive"])
        self.assertIn("智能维护膜", rules["deep_sea_archive"])
        self.assertIn("管理员", rules["time_museum"])
        self.assertIn("实体修复痕迹", rules["time_museum"])
        self.assertIn("每隔十七分钟", rules["snow_cable_car"])
        self.assertIn("第六条记录", rules["snow_cable_car"])

        echo = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        echo_c03 = next(clue for clue in echo.clues if clue.id == "C03")
        self.assertIn("约七年", echo_c03.content)

        fog_text = (ROOT / "content" / "fog_harbor_radio_single.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("原始磁带已经出现在录音机里", fog_text)
        self.assertIn("实体磁带没有穿越", fog_text)

        deep_text = (ROOT / "content" / "deep_sea_archive_single.json").read_text(
            encoding="utf-8"
        )
        self.assertIn("智能维护膜", deep_text)
        self.assertNotIn("有人用你的身体特征从另一边敲", deep_text)

    def test_realistic_contract_rejects_supernatural_text_anywhere_in_plan(self) -> None:
        plan_data = json.loads(
            (ROOT / "content" / "snow_cable_car_single.json").read_text(
                encoding="utf-8"
            )
        )
        plan_data["reality_mode"] = "realistic"
        plan_data["clues"][0]["document"]["closing_note"] = (
            "这里藏着一封来自未来的信。"
        )
        with self.assertRaisesRegex(ValidationError, "现实世界"):
            GamePlan.model_validate(plan_data)

    def test_realistic_contract_rejects_supernatural_world_brief(self) -> None:
        brief_data = json.loads(
            (
                ROOT
                / "content"
                / "world_briefs"
                / "snow_cable_car_single_v1.json"
            ).read_text(encoding="utf-8")
        )
        brief_data["reality_mode"] = "realistic"
        brief_data["special_twist"] = "调度员收到一封来自未来的信"
        with self.assertRaisesRegex(ValidationError, "现实世界"):
            WorldBrief.model_validate(brief_data)

    def test_accepts_all_bundled_template_presets(self) -> None:
        cases = (
            ("fog_harbor_radio_single_v1.json", "fog_harbor_radio_single.json"),
            ("deep_sea_archive_single_v1.json", "deep_sea_archive_single.json"),
            ("time_museum_single_v1.json", "time_museum_single.json"),
            ("snow_cable_car_single_v1.json", "snow_cable_car_single.json"),
        )
        for brief_name, plan_name in cases:
            with self.subTest(plan=plan_name):
                plan = load_compiled_world(
                    ROOT / "content" / "world_briefs" / brief_name,
                    TEMPLATE_PATH,
                    ROOT / "content" / plan_name,
                )
                self.assertEqual(plan["player_count"], 1)
                self.assertNotEqual(plan["preset_id"], "echo_ship")

    def test_rejects_public_secret_leak(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["public_intro"] = plan["roles"][0]["secret"]
        with self.assertRaises(ValidationError):
            GamePlan.model_validate(plan)

    def test_rejects_unknown_rule(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["actions"][0]["rule_id"] = "run_arbitrary_code"
        with self.assertRaises(ValidationError):
            GamePlan.model_validate(plan)

    def test_rejects_resource_without_cleanup(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["resource_plan"][0].pop("cleanup_action")
        with self.assertRaises(ValidationError):
            GamePlan.model_validate(plan)

    def test_rejects_private_clue_without_document(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["clues"][0]["document"] = None
        with self.assertRaisesRegex(ValidationError, "缺少完整文档"):
            GamePlan.model_validate(plan)

    def test_rejects_question_addressed_to_noninteractive_artifact(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["acts"][0]["private_options"][2] = (
            "询问舰长的留言：最后一次授权了什么？"
        )
        with self.assertRaisesRegex(ValidationError, "非交互载体"):
            GamePlan.model_validate(plan)

    def test_rejects_gameplan_without_initial_private_clue(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan["clues"][0]["initial_owner_role"] = None
        plan["clues"][0]["public"] = True
        with self.assertRaisesRegex(ValidationError, "初始私人线索"):
            GamePlan.model_validate(plan)

    def test_world_brief_requires_explicit_presentation_preset(self) -> None:
        brief = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
        brief.pop("preset_id")
        with self.assertRaises(ValidationError):
            WorldBrief.model_validate(brief)

    def test_gameplan_requires_explicit_presentation(self) -> None:
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan.pop("presentation")
        with self.assertRaises(ValidationError):
            GamePlan.model_validate(plan)

    def test_single_player_world_is_a_supported_product_mode(self) -> None:
        data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
        data["player_count"] = 1
        brief = WorldBrief.model_validate(data)
        self.assertEqual(brief.player_count, 1)

    def test_two_player_world_is_a_supported_multiplayer_mode(self) -> None:
        data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
        data["player_count"] = 2
        brief = WorldBrief.model_validate(data)
        self.assertEqual(brief.player_count, 2)

    def test_rejects_plan_that_ignores_image_preference(self) -> None:
        brief_data = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
        brief_data["image_enabled"] = False
        brief = WorldBrief.model_validate(brief_data)
        plan = GamePlan.model_validate_json(PLAN_PATH.read_text(encoding="utf-8"))
        template = WorldTemplate.model_validate_json(
            TEMPLATE_PATH.read_text(encoding="utf-8")
        )
        with self.assertRaisesRegex(ValueError, "图片开关"):
            validate_compilation(brief, template, plan)

    def test_compilation_rejects_summary_only_endings(self) -> None:
        brief = WorldBrief.model_validate_json(
            BRIEF_PATH.read_text(encoding="utf-8")
        )
        template = WorldTemplate.model_validate_json(
            TEMPLATE_PATH.read_text(encoding="utf-8")
        )
        plan_data = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        plan_data["endings"][0]["public_beat"] = "飞船返航，故事结束。"
        plan = GamePlan.model_validate(plan_data)

        with self.assertRaisesRegex(ValueError, "三段完整叙事"):
            validate_compilation(brief, template, plan)


if __name__ == "__main__":
    unittest.main()
