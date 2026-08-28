import unittest
import json

from src.cards import (
    CONTENT_SCALE_SELECT_ACTION,
    GAMEPLAY_STEP_ACTION,
    PLAYER_MULTIPLAYER_ACTION,
    PLAYER_SELECTION_FIELD,
    PLAYER_SINGLE_ACTION,
    build_document_clue_card,
    build_content_scale_card,
    build_game_host_welcome_card,
    build_markdown_info_card,
    build_player_selection_card,
    build_player_selection_confirmed_card,
    build_private_action_card,
    build_role_card,
    build_scene_arrival_card,
    build_world_event_card,
    build_world_preview_card,
)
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


class CardTests(unittest.TestCase):
    def test_button_cards_are_delivered_as_schema_v2_full_width_rows(self) -> None:
        source = build_player_selection_card(candidate_open_ids=["ou_a", "ou_b"])

        delivered = prepare_card_for_delivery(source)
        buttons = card_buttons(delivered)

        self.assertEqual(delivered["schema"], "2.0")
        self.assertEqual(delivered["config"]["width_mode"], "fill")
        self.assertTrue(delivered["config"]["update_multi"])
        self.assertNotIn("elements", delivered)
        self.assertIn("elements", delivered["body"])
        self.assertEqual(len(buttons), 2)
        self.assertTrue(all(button["width"] == "fill" for button in buttons))
        self.assertTrue(
            all(button["form_action_type"] == "submit" for button in buttons)
        )
        self.assertTrue(all("action_type" not in button for button in buttons))

    def test_schema_v2_delivery_replaces_unsupported_note_component(self) -> None:
        source = build_role_card(
            world_title="回声号",
            role_name="导航员",
            public_identity="负责航线",
            secret="收到未来警告",
            goal="决定是否改道",
            starting_scene="驾驶舱",
            opening_options=["检查未来日志"],
        )

        delivered = prepare_card_for_delivery(source)
        serialized = json.dumps(delivered, ensure_ascii=False)

        self.assertNotIn('"tag": "note"', serialized)
        self.assertIn("这部分只发送给你", serialized)

    def test_forced_schema_v2_keeps_static_callback_results_on_v2(self) -> None:
        delivered = prepare_card_for_delivery(
            {
                "config": {"wide_screen_mode": True},
                "elements": [{"tag": "markdown", "content": "处理完成"}],
            },
            force_schema_v2=True,
        )

        self.assertEqual(delivered["schema"], "2.0")
        self.assertTrue(delivered["config"]["update_multi"])
        self.assertEqual(delivered["body"]["elements"][0]["content"], "处理完成")

    def test_content_scale_card_requires_an_explicit_bounded_choice(self) -> None:
        card = build_content_scale_card(
            draft_id="d1",
            play_mode="single",
            player_count=1,
        )
        actions = card_buttons(card)

        self.assertEqual(
            [action["text"]["content"] for action in actions],
            ["选择轻量", "选择完整", "选择丰富"],
        )
        self.assertEqual(card["header"]["title"]["content"], "🎮 这局想怎么玩？")
        serialized = json.dumps(card, ensure_ascii=False)
        self.assertIn("已确认", serialized)
        self.assertIn("本局节奏", serialized)
        self.assertEqual(
            {action["value"]["action"] for action in actions},
            {CONTENT_SCALE_SELECT_ACTION},
        )
        self.assertEqual(
            {action["value"]["draft_id"] for action in actions},
            {"d1"},
        )
        self.assertEqual(len({action["type"] for action in actions}), 1)
        copy = json.dumps(card, ensure_ascii=False)
        self.assertIn("第一次玩可以选完整", copy)
        self.assertNotIn("仍需要你亲自点击确认", copy)

    def test_player_confirmation_uses_conversational_copy(self) -> None:
        card = build_player_selection_confirmed_card(player_count=1)
        copy = json.dumps(card, ensure_ascii=False)

        self.assertIn("这局你自己来", copy)
        self.assertIn("我来主持", copy)
        self.assertNotIn("下一步配置已作为新消息发送", copy)
        self.assertNotIn("游玩成员已确认", copy)

    def test_scene_arrival_card_has_environment_and_concrete_next_step(self) -> None:
        card = build_scene_arrival_card(
            scene_name="记忆档案库",
            description="透明记忆圆筒沿墙排列，一处发光空位格外醒目。",
            guidance="可以先调查《缺失的记忆圆筒》。",
        )

        self.assertEqual(card["header"]["title"]["content"], "📍 记忆档案库")
        serialized = json.dumps(card, ensure_ascii=False)
        self.assertIn("眼前所见", serialized)
        self.assertIn("接下来", serialized)
        self.assertIn("缺失的记忆圆筒", serialized)
        self.assertNotIn("Runtime", serialized)
        self.assertNotIn("稳定度", serialized)
        self.assertTrue(all(item.get("tag") != "img" for item in card["elements"]))

    def test_role_card_has_private_dossier_without_repeating_public_scene_art(self) -> None:
        card = build_role_card(
            world_title="回声号失联时间线",
            role_name="导航员",
            public_identity="负责返航路线与坐标校验",
            secret="你曾经收到过来自未来的警告",
            goal="查清未来日志的来源，并决定是否改道",
            starting_scene="驾驶舱",
        )

        self.assertEqual(
            card["header"]["title"]["content"],
            "🪪 身份卡",
        )
        self.assertEqual(card["header"]["template"], "indigo")
        self.assertEqual(card["elements"][0]["tag"], "markdown")
        self.assertTrue(all(item.get("tag") != "img" for item in card["elements"]))
        self.assertTrue(
            all(item.get("tag") != "column_set" for item in card["elements"])
        )
        serialized = json.dumps(card, ensure_ascii=False)
        self.assertIn("你的角色", serialized)
        self.assertIn("导航员", serialized)
        self.assertIn("公开身份", serialized)
        self.assertIn("所在世界", serialized)
        self.assertIn("回声号失联时间线", serialized)
        self.assertIn("故事起点", serialized)
        self.assertIn("驾驶舱", serialized)
        self.assertIn("私人档案", serialized)
        self.assertIn("本局目标", serialized)
        self.assertIn("你可以从这里开始", serialized)
        self.assertNotIn("身份已经就位", serialized)
        self.assertNotIn("真正的你", serialized)
        self.assertNotIn(" · 角色档案", serialized)
        self.assertEqual(serialized.count("你曾经收到过来自未来的警告"), 1)
        self.assertNotIn("##", serialized)

    def test_role_card_stays_readable_without_scene_art(self) -> None:
        card = build_role_card(
            world_title="回声号",
            role_name="导航员",
            public_identity="负责航线",
            secret="收到未来警告",
            goal="决定是否改道",
            starting_scene="驾驶舱",
        )

        self.assertEqual(card["elements"][0]["tag"], "markdown")
        self.assertTrue(all(item.get("tag") != "img" for item in card["elements"]))

    def test_role_card_does_not_mix_control_plane_labels_into_player_identity(self) -> None:
        card = build_role_card(
            world_title="雾港午夜电台",
            role_name="夜班主持人",
            public_identity="负责夜间节目调度",
            secret="你认得来电里的声音",
            goal="查明来电来源",
            starting_scene="直播间",
        )
        serialized = json.dumps(card, ensure_ascii=False)

        self.assertNotIn("游戏主持人", serialized)
        self.assertNotIn("发起人", serialized)

    def test_game_host_welcome_card_makes_ai_host_visible_in_group(self) -> None:
        card = build_game_host_welcome_card(world_title="雾港*午夜*电台")
        serialized = json.dumps(card, ensure_ascii=False)

        self.assertEqual(
            card["header"]["title"]["content"], "🎭 AI 主持人已就位"
        )
        self.assertIn("发起人也和大家一样是玩家", serialized)
        self.assertIn("雾港\\*午夜\\*电台", card["elements"][0]["content"])

    def test_runtime_information_cards_use_one_full_width_row_per_field(self) -> None:
        private_card = build_private_action_card(
            title="你现在可以这样推进",
            summary="世界正在等待下一次异常。",
            scene_name="深海档案控制室",
            next_steps=["核对已经掌握的线索"],
            status="info",
        )
        world_card = build_world_event_card(
            world_title="深海失落档案",
            event_title="海底城发出能量脉冲",
            public_beat="研究站的档案柜同时解锁了一排。",
        )

        for card in (private_card, world_card):
            self.assertTrue(
                all(
                    item.get("tag") in {"markdown", "note", "column_set"}
                    for item in card["elements"]
                )
            )
        world_serialized = json.dumps(world_card, ensure_ascii=False)
        private_serialized = json.dumps(private_card, ensure_ascii=False)
        self.assertIn("你想先做哪件事？", private_serialized)
        self.assertNotIn("接下来可以", private_serialized)
        self.assertNotIn("当前篇章", world_serialized)
        self.assertNotIn("当前局势", world_serialized)
        self.assertNotIn("稳定度", world_serialized)
        self.assertNotIn("Runtime", world_serialized)
        self.assertNotIn("当前阶段", private_serialized)
        self.assertNotIn("个人行动回执", private_serialized)
        action_buttons = card_buttons(private_card)
        self.assertEqual(len(action_buttons), 1)
        self.assertEqual(action_buttons[0]["name"], GAMEPLAY_STEP_ACTION)
        self.assertEqual(
            action_buttons[0]["value"],
            {
                "action": GAMEPLAY_STEP_ACTION,
                "step": "核对已经掌握的线索",
            },
        )
        self.assertEqual(action_buttons[0]["width"], "fill")
        button_row = next(
            element
            for element in private_card["elements"]
            if element.get("tag") == "column_set"
        )
        self.assertEqual(button_row["flex_mode"], "stretch")
        self.assertEqual(len(button_row["columns"]), 1)

    def test_all_gameplay_card_surfaces_support_buttons_and_text(self) -> None:
        step = "调查《末班乘客与载重记录》"
        role_card = build_role_card(
            world_title="雪山最后一班缆车",
            role_name="夜班调度员",
            public_identity="负责索道调度",
            secret="名单上有你的名字",
            goal="查明乘客去向",
            starting_scene="缆车控制室",
            opening_options=[step],
            private_role=False,
        )
        scene_card = build_scene_arrival_card(
            scene_name="缆车控制室",
            description="控制台显示异常载重。",
            guidance="这里出现了一项新的调查。",
            next_steps=[step],
        )
        world_card = build_world_event_card(
            world_title="雪山最后一班缆车",
            event_title="线路重新接通",
            public_beat="山顶站发来呼叫。",
            next_steps=[step],
        )

        for card in (role_card, scene_card, world_card):
            buttons = card_buttons(card)
            self.assertEqual(len(buttons), 1)
            self.assertEqual(buttons[0]["value"]["step"], step)
            self.assertEqual(buttons[0]["value"]["action"], GAMEPLAY_STEP_ACTION)
            self.assertIn(step, json.dumps(card, ensure_ascii=False))

    def test_gameplay_button_carries_authoritative_state_context(self) -> None:
        card = build_private_action_card(
            title="调查完成",
            summary="新的方向已经出现。",
            scene_name="萧家大厅",
            next_steps=["观察客席上的反应"],
            action_context={
                "session_id": "session_1",
                "runtime_version": 3,
                "scene_id": "clan_hall",
            },
        )
        button = card_buttons(card)[0]

        self.assertEqual(button["value"]["session_id"], "session_1")
        self.assertEqual(button["value"]["runtime_version"], 3)
        self.assertEqual(button["value"]["scene_id"], "clan_hall")

    def test_ending_card_unambiguously_closes_the_game(self) -> None:
        card = build_world_event_card(
            world_title="深海失落档案",
            event_title="回应海底城",
            public_beat=(
                "沉睡的城市重新亮起。\n\n"
                "玩家必须留下自己的记忆作为密钥。\n\n"
                "第一扇居住舱门在海底打开。"
            ),
            ending=True,
        )
        serialized = json.dumps(card, ensure_ascii=False)

        self.assertEqual(card["header"]["title"]["content"], "🏁 本局结束")
        self.assertIn("最终选择", serialized)
        self.assertIn("回应海底城", serialized)
        self.assertIn("📖 故事的结果", serialized)
        self.assertIn("⚖️ 这次选择的代价", serialized)
        self.assertIn("🎞️ 最后一幕", serialized)
        self.assertIn("故事已经走到结局", serialized)
        self.assertNotIn("重置", serialized)

    def test_generic_markdown_card_preserves_structure(self) -> None:
        card = build_markdown_info_card(
            title="🎮 选择本局节奏",
            markdown_content="**1️⃣ 轻量**\n\n一条主线。",
            template="blue",
        )

        self.assertEqual(card["header"]["title"]["content"], "🎮 选择本局节奏")
        self.assertEqual(card["header"]["template"], "blue")
        self.assertEqual(card["elements"][0]["tag"], "markdown")

    def test_world_preview_card_renders_markdown_in_a_scannable_card(self) -> None:
        content = "**1️⃣ 故事从这里开始**\n\n异常出现了。"

        card = build_world_preview_card(content, world_title="测试世界")

        self.assertEqual(card["header"]["title"]["content"], "🌍 测试世界")
        self.assertEqual(card["elements"][0]["tag"], "markdown")
        self.assertEqual(card["elements"][0]["content"], content)

    def test_world_preview_card_has_start_button_when_draft_is_ready(self) -> None:
        card = build_world_preview_card(
            "**故事已经准备好了**",
            world_title="深海失落档案",
            draft_id="draft_1",
        )

        button = card["elements"][-1]["columns"][0]["elements"][0]
        self.assertEqual(button["name"], "world_start_confirm")
        self.assertEqual(button["text"]["content"], "开始游戏")
        self.assertEqual(button["type"], "primary_filled")
        self.assertEqual(button["width"], "fill")
        self.assertEqual(
            button["value"],
            {"action": "world_start_confirm", "draft_id": "draft_1"},
        )

    def test_document_clue_card_explains_tenant_scope(self) -> None:
        card = build_document_clue_card(
            title="山顶站最后呼叫",
            document_url="https://test.example.feishu.cn/docx/doc1",
            summary="录音来自尚未启用的山顶站。",
        )

        self.assertEqual(card["header"]["title"]["content"], "🔓 私人线索已解锁")
        self.assertIn("录音来自尚未启用的山顶站", card["elements"][0]["content"])
        note = card["elements"][1]["elements"][0]["content"]
        self.assertIn("当前游戏所在的飞书企业", note)
        button = card_buttons(card)[0]
        self.assertEqual(button["text"]["content"], "打开线索")
        self.assertEqual(
            button["url"], "https://test.example.feishu.cn/docx/doc1"
        )

        delivered = prepare_card_for_delivery(card)
        delivered_button = card_buttons(delivered)[0]
        button_row = delivered["body"]["elements"][2]
        self.assertEqual(delivered_button["width"], "default")
        self.assertEqual(len(button_row["columns"]), 3)
        self.assertEqual(button_row["columns"][0]["width"], "weighted")
        self.assertEqual(button_row["columns"][1]["width"], "auto")
        self.assertEqual(button_row["columns"][2]["width"], "weighted")
        self.assertEqual(button_row["columns"][0]["weight"], 1)
        self.assertEqual(button_row["columns"][2]["weight"], 1)

    def test_document_clue_card_leaves_the_evidence_image_in_the_document(self) -> None:
        card = build_document_clue_card(
            title="山顶站最后呼叫",
            document_url="https://test.example.feishu.cn/docx/doc1",
            summary="录音来自尚未启用的山顶站。",
        )

        self.assertTrue(all(item["tag"] != "img" for item in card["elements"]))

    def test_single_document_card_keeps_only_the_open_clue_button(self) -> None:
        card = build_document_clue_card(
            title="封存档案访问密钥",
            document_url="https://test.example.feishu.cn/docx/doc1",
            summary="这枚密钥可以打开未登记档案。",
            private_clue=False,
        )

        actions = card_buttons(card)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["text"]["content"], "打开线索")
        self.assertNotIn("name", actions[0])

    def test_player_selection_card_uses_consented_people_picker(self) -> None:
        card = build_player_selection_card(
            candidate_open_ids=["ou_a", "ou_b", "ou_c"]
        )
        form = card["elements"][-1]
        picker = form["elements"][0]
        button_rows = form["elements"][1:]
        buttons = card_buttons(form)
        guidance = card["elements"][0]["content"]

        self.assertEqual(picker["tag"], "multi_select_person")
        self.assertEqual(picker["name"], PLAYER_SELECTION_FIELD)
        self.assertEqual(
            [option["value"] for option in picker["options"]],
            ["ou_a", "ou_b", "ou_c"],
        )
        self.assertEqual(len(button_rows), 2)
        self.assertTrue(all(row["flex_mode"] == "stretch" for row in button_rows))
        self.assertTrue(all(len(row["columns"]) == 1 for row in button_rows))
        self.assertEqual(
            {button["name"] for button in buttons},
            {PLAYER_SINGLE_ACTION, PLAYER_MULTIPLAYER_ACTION},
        )
        self.assertIn("作为玩家自动加入", guidance)
        self.assertIn("游戏由 AI 主持", guidance)
        self.assertIn("1～5 名", guidance)
        self.assertIn("2～6 人", guidance)

        confirmed = build_player_selection_confirmed_card(player_count=3)
        confirmation = confirmed["elements"][0]["content"]
        self.assertIn("作为玩家参与", confirmation)
        self.assertIn("我来主持", confirmation)
        self.assertNotIn("下一步配置已作为新消息发送", confirmation)


if __name__ == "__main__":
    unittest.main()
