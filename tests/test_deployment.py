import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.application.deployment import (
    WorldDeploymentService,
    build_clue_card_summary,
    build_clue_document_args,
    build_game_chat_title,
    role_card_world_name,
)
from src.providers.image_generation import ImageGenerationError
from src.cards import build_document_clue_card
from src.presentation_assets import (
    CLUE_IMAGE_ASSETS,
    FREE_WORLD_PRESET_ID,
    PRESET_PRESENTATIONS,
)
from src.store import Player
from src.world_schema import GamePlan


ROOT = Path(__file__).resolve().parents[1]


def free_world_plan() -> GamePlan:
    data = json.loads(
        (ROOT / "content" / "echo_ship_single.json").read_text(
            encoding="utf-8"
        )
    )
    presentation = PRESET_PRESENTATIONS[FREE_WORLD_PRESET_ID]
    data.update(
        preset_id=FREE_WORLD_PRESET_ID,
        world_name="艾泽拉斯",
        title="部落营地的元素异常",
        premise="营地附近的元素痕迹每天改变位置。",
        presentation=presentation,
    )
    data["locations"] = [
        {
            "id": presentation["scene_id"],
            "name": presentation["scene_name"],
            "visual_brief": "层叠门廊连接着尚未稳定的部落营地轮廓。",
            "unlock_clue": "C01",
        },
        {
            "id": "element_trail",
            "name": "元素足迹小径",
            "visual_brief": "石质小径穿过旧营地，发光足迹朝两个方向延伸。",
            "unlock_clue": "C01",
        },
    ]
    for clue in data["clues"]:
        if clue.get("document"):
            clue["document"]["image_asset"] = None
    data["actions"] = [
        action for action in data["actions"] if action["action"] != "enter"
    ]
    data["actions"].append(
        {
            "action": "enter",
            "target": "element_trail",
            "rule_id": "enter_requires_clue",
            "bindings": {"clue_id": "C01"},
        }
    )
    return GamePlan.model_validate(data)


class DeploymentDocumentTests(unittest.TestCase):
    def test_historical_plan_uses_title_prefix_as_world_name(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        ).model_copy(
            update={"world_name": None, "title": "斗破苍穹：退婚当日"}
        )

        self.assertEqual(role_card_world_name(plan), "斗破苍穹")

    def test_deployment_requires_organizer_to_join_as_player(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        service = WorldDeploymentService(
            SimpleNamespace(image_enabled=False, tts_enabled=False),
            Mock(),
            gateway=Mock(),
        )

        with self.assertRaisesRegex(RuntimeError, "发起人必须作为玩家加入"):
            service.deploy(
                plan.model_dump(mode="json"),
                [Player(open_id="ou_player", codename="玩家", consented=True)],
                organizer_open_id="ou_organizer",
            )

    def test_all_template_clues_use_clean_titles_and_existing_images(self) -> None:
        files = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for filename in files:
            with self.subTest(filename=filename):
                plan = GamePlan.model_validate_json(
                    (ROOT / "content" / filename).read_text(encoding="utf-8")
                )
                for clue in plan.clues:
                    args = build_clue_document_args(
                        clue,
                        image_enabled=True,
                    )
                    self.assertEqual(args["title"], clue.title)
                    self.assertNotIn("飞书异界", args["title"])
                    self.assertNotIn("Session", args["content"])
                    self.assertNotIn("会话", args["content"])
                    self.assertGreaterEqual(len(args["sections"]), 2)
                    self.assertTrue(args["image_path"].is_file())
                    card_summary = build_clue_card_summary(clue)
                    self.assertNotIn(clue.content, card_summary)
                    card = build_document_clue_card(
                        title=clue.title,
                        document_url="https://example/doc",
                        summary=card_summary,
                        private_clue=False,
                    )
                    self.assertTrue(
                        all(element["tag"] != "img" for element in card["elements"])
                    )

    def test_clue_image_respects_game_image_switch(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        args = build_clue_document_args(plan.clues[0], image_enabled=False)
        self.assertIsNone(args["image_path"])
        self.assertIsNotNone(args["sections"])

    def test_generated_clue_without_document_gets_rich_preset_fallback(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        legacy_clue = plan.clues[0].model_copy(update={"document": None})

        args = build_clue_document_args(
            legacy_clue,
            image_enabled=True,
            fallback_image_asset="echo-future-log-v1.png",
        )

        self.assertEqual(len(args["sections"]), 2)
        self.assertEqual(args["sections"][0]["body"], legacy_clue.content)
        self.assertTrue(args["image_path"].is_file())
        self.assertIn("只对你开放", args["closing_note"])

    def test_group_title_is_clear_and_hides_internal_session_id(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "snow_cable_car_single.json").read_text(
                encoding="utf-8"
            )
        )
        title = build_game_chat_title(plan)
        self.assertEqual(
            title,
            "🎭 飞书剧本杀单人游戏：《雪山最后一班缆车》",
        )
        self.assertNotIn("|", title)
        self.assertNotIn("·", title)
        self.assertNotRegex(title, r"[0-9a-f]{6}$")

    def test_group_title_does_not_nest_existing_book_title_marks(self) -> None:
        plan = GamePlan.model_validate_json(
            (ROOT / "content" / "snow_cable_car_single.json").read_text(
                encoding="utf-8"
            )
        ).model_copy(
            update={
                "title": "《吞噬星空》地球篇：争夺陨墨星传承",
                "world_name": None,
            }
        )

        self.assertEqual(
            build_game_chat_title(plan),
            "🎭 飞书剧本杀单人游戏：《吞噬星空》地球篇",
        )

    def test_free_world_deployment_uses_only_neutral_presentation_assets(self) -> None:
        plan = free_world_plan()
        store = Mock()
        store.session_resources.return_value = []
        gateway = Mock()
        gateway.create_chat.return_value = "chat_1"
        gateway.send_npc_card.side_effect = ["opening_1", "broadcast_1"]
        gateway.upload_message_image.return_value = "img_1"
        gateway.send_image_card.return_value = "image_message_1"
        gateway.create_document.return_value = "doc_1"
        gateway.get_document_url.return_value = "https://example/doc_1"
        gateway.send_document_clue_card.return_value = "clue_message_1"
        settings = SimpleNamespace(image_enabled=True, tts_enabled=False)
        failed_provider = Mock()
        failed_provider.generate.side_effect = ImageGenerationError(
            "火山生图失败",
            code="SetLimitExceeded",
            status_code=429,
        )
        service = WorldDeploymentService(
            settings,
            store,
            gateway=gateway,
            image_provider=failed_provider,
        )

        result = service.deploy(
            plan.model_dump(mode="json"),
            [Player(open_id="ou_owner", codename="发起人", consented=True)],
            organizer_open_id="ou_owner",
        )

        self.assertIn("专属画面这次没有赶上开场", result.media_notice or "")
        self.assertIn("绘图额度当前已经用完", result.media_notice or "")
        self.assertNotIn("SetLimitExceeded", result.media_notice or "")
        self.assertNotIn("429", result.media_notice or "")

        npc_ids = [
            call.args[2].id for call in gateway.send_npc_card.call_args_list
        ]
        self.assertEqual(npc_ids, ["world_guide"])
        opening_kwargs = gateway.send_npc_card.call_args.kwargs
        self.assertIn(plan.public_intro, opening_kwargs["dialogue"])
        self.assertIn(plan.group_broadcast, opening_kwargs["dialogue"])
        message_calls = [call[0] for call in gateway.method_calls]
        self.assertLess(
            message_calls.index("send_card"),
            message_calls.index("send_image_card"),
        )
        self.assertLess(
            message_calls.index("send_image_card"),
            message_calls.index("send_npc_card"),
        )
        self.assertLess(
            message_calls.index("send_npc_card"),
            message_calls.index("send_document_clue_card"),
        )
        self.assertEqual(
            failed_provider.generate.call_count,
            len(plan.locations) + len(plan.clues),
        )
        scene_path = gateway.upload_message_image.call_args_list[0].args[0]
        self.assertEqual(scene_path.name, "free-world-threshold-v1.png")
        image_card_kwargs = gateway.send_image_card.call_args.kwargs
        self.assertIn("中性氛围配图", image_card_kwargs["caption"])
        self.assertEqual(gateway.create_document.call_count, len(plan.clues))
        self.assertEqual(gateway.grant_document_view.call_count, 1)
        self.assertEqual(gateway.send_document_clue_card.call_count, 1)
        clue_card_kwargs = gateway.send_document_clue_card.call_args.kwargs
        self.assertNotIn("image_key", clue_card_kwargs)
        gateway.create_chat.assert_called_once_with(
            build_game_chat_title(plan),
            ["ou_owner"],
            single_player=True,
        )
        gateway.ensure_document_chat_tab.assert_not_called()
        document_kwargs = gateway.create_document.call_args_list[0].kwargs
        self.assertEqual(
            document_kwargs["image_path"].name,
            "free-world-anomaly-v1.png",
        )
        self.assertGreaterEqual(len(document_kwargs["sections"]), 2)
        clue_card_kwargs = gateway.send_document_clue_card.call_args_list[0].kwargs
        self.assertEqual(
            gateway.send_document_clue_card.call_args_list[0].args[:2],
            ("chat_id", "chat_1"),
        )
        self.assertFalse(clue_card_kwargs["private_clue"])
        self.assertEqual(
            clue_card_kwargs["summary"], build_clue_card_summary(plan.clues[0])
        )
        self.assertNotIn(plan.clues[0].content, clue_card_kwargs["summary"])
        role_card_call = next(
            call
            for call in gateway.send_card.call_args_list
            if call.args[2]["header"]["title"]["content"] == "🪪 身份卡"
        )
        self.assertEqual(role_card_call.args[:2], ("chat_id", "chat_1"))
        role_card = role_card_call.args[2]
        self.assertEqual(role_card["header"]["title"]["content"], "🪪 身份卡")
        self.assertIn(plan.roles[0].name, str(role_card["elements"]))
        self.assertTrue(all(item.get("tag") != "img" for item in role_card["elements"]))
        gateway.send_image_card.assert_called_once()
        self.assertIn(
            plan.roles[0].secret,
            str(role_card),
        )
        self.assertIn("你知道的事", str(role_card))
        self.assertNotIn("这部分只发送给你", str(role_card))
        role_card_text = str(role_card)
        self.assertIn("艾泽拉斯", role_card_text)
        self.assertNotIn("部落营地的元素异常", role_card_text)
        self.assertIn(plan.acts[0].entry_beat, role_card_text)
        self.assertNotIn(plan.presentation.scene_name, role_card_text)
        from src.application.runtime_affordances import RuntimeAffordanceService

        initial_runtime = {
            "state_variables": dict(plan.state_variables),
            "known_clues_by_role": {
                plan.roles[0].id: [
                    clue.id
                    for clue in plan.clues
                    if clue.initial_owner_role == plan.roles[0].id
                ]
            },
            "committed_clue_ids": [],
            "public_clue_ids": [],
            "completed_timed_events": [],
        }
        executable_options = RuntimeAffordanceService().next_steps(
            plan,
            initial_runtime,
            plan.roles[0].id,
        )
        choice_card_call = next(
            call
            for call in gateway.send_card.call_args_list
            if call.args[2]["header"]["title"]["content"]
            == "🎮 你想先做什么？"
        )
        choice_card_text = str(choice_card_call.args[2])
        for option in executable_options:
            self.assertNotIn(option, role_card_text)
            self.assertIn(option, choice_card_text)
        for option in set(plan.acts[0].private_options) - set(executable_options):
            self.assertNotIn(option, role_card_text)
            self.assertNotIn(option, choice_card_text)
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
        self.assertLess(ordered_messages.index("scene"), ordered_messages.index("clue"))
        self.assertLess(ordered_messages.index("clue"), ordered_messages.index("choices"))
        host_card_calls = [
            call
            for call in gateway.send_card.call_args_list
            if call.args[:2] == ("chat_id", "chat_1")
            and call.args[2]["header"]["title"]["content"]
            == "🎭 AI 主持人已就位"
        ]
        self.assertEqual(len(host_card_calls), 1)
        host_card = host_card_calls[0].args[2]
        self.assertEqual(
            host_card["header"]["title"]["content"],
            "🎭 AI 主持人已就位",
        )

    def test_free_world_deployment_precompiles_all_dynamic_images_and_cleans_them(self) -> None:
        plan = free_world_plan()
        generated_images = []

        def generate(prompt, *, purpose):
            cleanup = Mock()
            image = SimpleNamespace(
                path=(
                    ROOT / "assets" / "images" / "free-world-threshold-v1.png"
                    if purpose.startswith("scene-")
                    else ROOT
                    / "assets"
                    / "images"
                    / "clues"
                    / "free-world-anomaly-v1.png"
                ),
                model="doubao-seedream-5-0-260128",
                output_tokens=100,
                total_tokens=100,
                cleanup=cleanup,
            )
            generated_images.append(image)
            return image

        provider = Mock()
        provider.generate.side_effect = generate
        store = Mock()
        store.session_resources.return_value = []
        gateway = Mock()
        gateway.create_chat.return_value = "chat_1"
        gateway.send_npc_card.side_effect = ["opening_1", "broadcast_1"]
        gateway.upload_message_image.return_value = "img_1"
        gateway.send_image_card.return_value = "image_message_1"
        gateway.create_document.return_value = "doc_1"
        gateway.get_document_url.return_value = "https://example/doc_1"
        gateway.send_document_clue_card.return_value = "clue_message_1"
        settings = SimpleNamespace(image_enabled=True, tts_enabled=False)
        service = WorldDeploymentService(
            settings,
            store,
            gateway=gateway,
            image_provider=provider,
        )

        service.deploy(
            plan.model_dump(mode="json"),
            [Player(open_id="ou_owner", codename="发起人", consented=True)],
            organizer_open_id="ou_owner",
        )

        purposes = [call.kwargs["purpose"] for call in provider.generate.call_args_list]
        self.assertEqual(
            set(purposes),
            {
                *(f"scene-{location.id}" for location in plan.locations),
                *(f"clue-{clue.id.lower()}" for clue in plan.clues),
            },
        )
        scene_prompt = next(
            call.args[0]
            for call in provider.generate.call_args_list
            if call.kwargs["purpose"] == "scene-world_threshold"
        )
        self.assertIn("部落营地", scene_prompt)
        self.assertNotIn("echo_ship", scene_prompt)
        for call in provider.generate.call_args_list:
            prompt = call.args[0]
            self.assertIn("Use case: stylized-concept", prompt)
            self.assertIn("Style/medium: polished cinematic game concept art", prompt)
            self.assertIn("safe for all-ages", prompt)
            self.assertNotIn("色情", prompt)
            self.assertNotIn("血腥", prompt)
        image_card_kwargs = gateway.send_image_card.call_args.kwargs
        self.assertIn("动态生成", image_card_kwargs["caption"])
        for document_call in gateway.create_document.call_args_list:
            self.assertEqual(
                document_call.kwargs["image_path"].name,
                "free-world-anomaly-v1.png",
            )
        self.assertEqual(
            store.record_llm_usage.call_count,
            len(plan.locations) + len(plan.clues),
        )
        for image in generated_images:
            image.cleanup.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
