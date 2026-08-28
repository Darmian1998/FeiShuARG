import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.application.scene_transition import SceneTransitionService
from src.world_schema import GamePlan
from tests.test_deployment import ROOT, free_world_plan


class FakeStore:
    def __init__(
        self,
        *,
        current_scene="world_threshold",
        resources=None,
        plan=None,
        known_clue_ids=None,
    ):
        self.plan = plan or free_world_plan()
        self.context = {
            "session_id": "session1",
            "title": self.plan.title,
            "game_plan": self.plan.model_dump(mode="json"),
            "role_id": self.plan.roles[0].id,
            "current_scene": current_scene,
            "runtime": {
                "state_variables": self.plan.state_variables,
                "known_clues_by_role": {
                    self.plan.roles[0].id: list(
                        known_clue_ids or ["C00", "C01"]
                    )
                },
                "public_clue_ids": [],
            },
        }
        self.resources = list(
            resources
            or [
                {
                    "resource_type": "chat",
                    "resource_id": "chat_1",
                    "metadata": {},
                }
            ]
        )
        self.scene_updates = []
        self.usage = []

    def private_scene_context(self, open_id):
        return dict(self.context)

    def update_player_scene(self, session_id, open_id, current_scene):
        self.scene_updates.append((session_id, open_id, current_scene))
        self.context["current_scene"] = current_scene

    def session_resources(self, session_id):
        return list(reversed(self.resources))

    def record_resource(self, session_id, resource_type, resource_id, metadata):
        self.resources.append(
            {
                "resource_type": resource_type,
                "resource_id": resource_id,
                "metadata": metadata,
            }
        )

    def record_llm_usage(self, **kwargs):
        self.usage.append(kwargs)


class SceneTransitionTests(unittest.TestCase):
    @staticmethod
    def settings(*, image_enabled=True):
        return SimpleNamespace(
            image_enabled=image_enabled,
            ark_image_generation_enabled=False,
        )

    def test_first_entry_reuses_precompiled_scene_image_and_updates_authoritative_scene(self):
        store = FakeStore(
            resources=[
                {
                    "resource_type": "scene_image_asset",
                    "resource_id": "img_precompiled",
                    "metadata": {"scene_id": "element_trail"},
                }
            ]
        )
        gateway = Mock()
        gateway.send_image_card.return_value = "message_1"
        provider = Mock()
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=provider,
        )

        result = service.try_transition("ou_owner", "进入元素足迹小径")

        self.assertTrue(result.handled)
        self.assertTrue(result.image_reused)
        self.assertFalse(result.image_generated)
        self.assertEqual(result.scene_id, "element_trail")
        self.assertEqual(
            store.scene_updates,
            [("session1", "ou_owner", "element_trail")],
        )
        provider.generate.assert_not_called()
        gateway.send_image_card.assert_called_once()
        self.assertEqual(gateway.send_image_card.call_args.args[0], "open_id")
        self.assertEqual(gateway.send_image_card.call_args.args[1], "ou_owner")
        self.assertEqual(
            gateway.send_image_card.call_args.kwargs["caption"],
            "你已抵达「元素足迹小径」。",
        )
        self.assertNotIn("场景图", result.text)
        self.assertIsNotNone(result.card)
        self.assertIn("眼前所见", str(result.card))
        self.assertIn("接下来", str(result.card))
        self.assertEqual(len(store.usage), 0)
        private_messages = [
            resource
            for resource in store.resources
            if resource["resource_type"] == "private_scene_image_message"
        ]
        self.assertEqual(len(private_messages), 1)
        self.assertEqual(private_messages[0]["metadata"]["visibility"], "private")

    def test_reentering_scene_reuses_cached_image_without_model_call(self):
        store = FakeStore(
            resources=[
                {
                    "resource_type": "chat",
                    "resource_id": "chat_1",
                    "metadata": {},
                },
                {
                    "resource_type": "scene_image_asset",
                    "resource_id": "img_cached",
                    "metadata": {"scene_id": "element_trail"},
                },
            ]
        )
        gateway = Mock()
        gateway.send_image_card.return_value = "message_2"
        provider = Mock()
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=provider,
        )

        result = service.try_transition("ou_owner", "前往元素足迹小径")

        self.assertTrue(result.image_reused)
        self.assertFalse(result.image_generated)
        provider.generate.assert_not_called()
        self.assertEqual(gateway.send_image_card.call_args.args[2], "img_cached")

    def test_next_scene_phrase_uses_location_order(self):
        store = FakeStore()
        gateway = Mock()
        provider = Mock()
        provider.generate.side_effect = RuntimeError("image unavailable")
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=provider,
        )

        result = service.try_transition("ou_owner", "继续前进")

        self.assertTrue(result.handled)
        self.assertEqual(result.scene_id, "element_trail")
        self.assertIn("你进入了", result.text)
        self.assertNotIn("没有生成", result.text)
        self.assertIsNotNone(result.card)
        gateway.send_image_card.assert_not_called()

    def test_non_movement_message_is_not_consumed(self):
        store = FakeStore()
        service = SceneTransitionService(
            self.settings(),
            store,
            Mock(),
            image_provider=Mock(),
        )

        result = service.try_transition("ou_owner", "检查手里的线索")

        self.assertFalse(result.handled)
        self.assertEqual(store.scene_updates, [])

    def test_scene_entry_waits_for_runtime_clue_unlock(self):
        store = FakeStore(known_clue_ids=["C00"])
        service = SceneTransitionService(
            self.settings(),
            store,
            Mock(),
            image_provider=Mock(),
        )

        result = service.try_transition("ou_owner", "进入元素足迹小径")

        self.assertTrue(result.handled)
        self.assertIsNone(result.scene_id)
        self.assertIn("条件还没有满足", result.text)
        self.assertEqual(store.scene_updates, [])

    def test_fixed_template_entry_uses_bundled_scene_without_seedream(self):
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        store = FakeStore(current_scene="bridge", plan=plan)
        gateway = Mock()
        gateway.upload_message_image.return_value = "img_reactor"
        gateway.send_image_card.return_value = "message_reactor"
        provider = Mock()
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=provider,
        )

        result = service.try_transition("ou_owner", "进入反应堆维护廊")

        self.assertTrue(result.handled)
        self.assertTrue(result.image_bundled)
        self.assertFalse(result.image_generated)
        provider.generate.assert_not_called()
        image_path = gateway.upload_message_image.call_args.args[0]
        self.assertEqual(image_path.name, "echo-ship-reactor-gallery-v1.png")
        self.assertEqual(
            gateway.send_image_card.call_args.kwargs["caption"],
            "你已抵达「反应堆维护廊」。",
        )
        self.assertNotIn("内置模板", gateway.send_image_card.call_args.kwargs["caption"])
        self.assertIn("将未来日志写入舰桥导航系统", result.text)
        self.assertNotIn("继续核对现有线索", result.text)

    def test_completed_scene_points_back_to_exact_progression_action(self):
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "time_museum_single.json").read_text(
                encoding="utf-8"
            )
        )
        store = FakeStore(
            current_scene="future_gallery",
            plan=plan,
            known_clue_ids=["C00", "C01", "C02", "C03", "C05"],
        )
        store.context["runtime"]["state_variables"] = {
            **plan.state_variables,
            "phase": "act_2",
        }
        store.context["runtime"]["committed_clue_ids"] = ["C01"]
        store.context["runtime"]["completed_timed_events"] = ["midnight_reset"]
        service = SceneTransitionService(
            self.settings(image_enabled=False),
            store,
            Mock(),
        )

        result = service.try_transition("ou_owner", "进入未开放展厅")
        card_text = json.dumps(result.card, ensure_ascii=False)

        self.assertIn("把访客册装入时间校准器", card_text)
        self.assertNotIn("继续核对现有线索", card_text)
        self.assertNotIn("这里没有遗漏的新线索", card_text)

    def test_all_fixed_last_scenes_point_to_the_final_commit(self):
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for filename in filenames:
            with self.subTest(template=filename):
                plan = GamePlan.model_validate_json(
                    (ROOT / "content" / filename).read_text(encoding="utf-8")
                )
                store = FakeStore(
                    current_scene=plan.locations[-1].id,
                    plan=plan,
                    known_clue_ids=["C00", "C01", "C02", "C03", "C05"],
                )
                store.context["runtime"]["state_variables"] = {
                    **plan.state_variables,
                    "phase": "act_2",
                }
                store.context["runtime"]["committed_clue_ids"] = ["C01"]
                store.context["runtime"]["completed_timed_events"] = [
                    plan.timed_events[0].id
                ]
                expected = next(
                    str(action.bindings["player_label"])
                    for action in plan.actions
                    if action.action.value == "commit"
                    and action.bindings.get("clue_id") == "C03"
                )
                result = SceneTransitionService(
                    self.settings(image_enabled=False),
                    store,
                    Mock(),
                ).try_transition("ou_owner", f"进入{plan.locations[-1].name}")

                card_text = json.dumps(result.card, ensure_ascii=False)
                self.assertIn(expected, card_text)
                self.assertNotIn("继续核对现有线索", card_text)

    def test_compound_move_and_investigate_marks_followup_for_runtime(self):
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "fog_harbor_radio_single.json").read_text(
                encoding="utf-8"
            )
        )
        store = FakeStore(current_scene="broadcast_booth", plan=plan)
        store.context["runtime"]["state_variables"] = {
            **plan.state_variables,
            "phase": "act_2",
        }
        gateway = Mock()
        gateway.upload_message_image.return_value = "img_tape_archive"
        gateway.send_image_card.return_value = "message_tape_archive"
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=Mock(),
        )

        result = service.try_transition(
            "ou_owner",
            "前往磁带档案室，调查《十年前的同频磁带》",
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.scene_id, "tape_archive")
        self.assertTrue(result.followup_requested)
        self.assertIn("播放档案室里的二十四小时备份带", result.text)

    def test_return_to_unique_scene_suffix_is_treated_as_navigation(self):
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "deep_sea_archive_single.json").read_text(
                encoding="utf-8"
            )
        )
        store = FakeStore(
            current_scene="abyss_observation",
            plan=plan,
            known_clue_ids=["C00", "C01", "C02", "C03"],
        )
        gateway = Mock()
        gateway.upload_message_image.return_value = "img_memory_vault"
        gateway.send_image_card.return_value = "message_memory_vault"
        service = SceneTransitionService(
            self.settings(),
            store,
            gateway,
            image_provider=Mock(),
        )

        result = service.try_transition("ou_owner", "回到档案库吧")

        self.assertTrue(result.handled)
        self.assertEqual(result.scene_id, "memory_vault")
        self.assertEqual(
            store.scene_updates,
            [("session1", "ou_owner", "memory_vault")],
        )
        self.assertIsNotNone(result.card)

    def test_all_fixed_templates_use_the_same_safe_scene_arrival_card(self):
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        forbidden = (
            "Runtime",
            "稳定度",
            "内置模板",
            "场景图已经",
            "没有生成",
            "investigate",
        )
        for filename in filenames:
            with self.subTest(template=filename):
                plan = GamePlan.model_validate_json(
                    (ROOT / "content" / filename).read_text(encoding="utf-8")
                )
                store = FakeStore(current_scene=plan.locations[0].id, plan=plan)
                store.context["runtime"]["state_variables"] = {
                    **plan.state_variables,
                    "phase": "act_2",
                }
                gateway = Mock()
                gateway.upload_message_image.return_value = f"img_{plan.preset_id}"
                gateway.send_image_card.return_value = f"message_{plan.preset_id}"
                service = SceneTransitionService(
                    self.settings(),
                    store,
                    gateway,
                    image_provider=Mock(),
                )

                result = service.try_transition(
                    "ou_owner",
                    f"前往{plan.locations[1].name}",
                )

                self.assertTrue(result.handled)
                self.assertIsNotNone(result.card)
                card_text = json.dumps(result.card, ensure_ascii=False)
                self.assertIn(plan.locations[1].name, card_text)
                expected_label = next(
                    str(action.bindings["player_label"])
                    for action in plan.actions
                    if action.action.value == "investigate"
                    and action.bindings.get("clue_id") == "C02"
                )
                self.assertIn(expected_label, card_text)
                self.assertIn("眼前所见", card_text)
                self.assertIn("接下来", card_text)
                self.assertTrue(all(term not in card_text for term in forbidden))
                self.assertTrue(
                    all(item.get("tag") != "img" for item in result.card["elements"])
                )


if __name__ == "__main__":
    unittest.main()
