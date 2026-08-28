import unittest
from types import SimpleNamespace

from src.commands import (
    canonicalize_creation_vocabulary,
    HELP_TEXT,
    CONFIRM_CREATE_COMMAND,
    LLM_TEST_COMMAND,
    RESET_STATE_COMMAND,
    TEMPLATE_CREATE_COMMAND,
    demo_narrative,
    free_create_description_from_intent,
    extract_custom_world_subject,
    is_exit_game_command,
    is_immediate_start_request,
    is_model_identity_query,
    is_start_game_request,
    is_other_templates_query,
    is_reselect_template_request,
    is_restart_game_request,
    is_reset_state_request,
    is_self_identity_query,
    is_template_catalog_query,
    is_template_create_request,
    looks_like_product_question,
    looks_like_custom_world_request,
    model_identity_reply,
    parse_free_create_request,
    parse_lifecycle_request,
    parse_template_entry_request,
    parse_join_command,
    product_help_reply,
    product_intent_label,
)
from src.main import (
    creation_ready_status,
    gameplay_button_context_matches,
    normalize_callback_toast,
    deployment_success_text,
    extract_text,
    strip_message_mentions,
    process_incoming_message,
    resolve_card_action_name,
    run_long_connection_forever,
)
from src.progress_copy import gameplay_progress_copy
from src.cards import CONTENT_SCALE_SELECT_ACTION, build_content_scale_card
from src.application.reset_flow import ResetFlowContext, ResetScope
from src.reset_cards import build_reset_confirmation_card, build_reset_scope_card


class FakeDedupStore:
    def __init__(self, claimed: bool = True) -> None:
        self.claimed = claimed
        self.completed = []
        self.failed = []
        self.ensure_calls = 0

    def ensure_connection(self):
        self.ensure_calls += 1

    def claim_incoming_message(self, message_id, sender):
        return self.claimed

    def complete_incoming_message(self, message_id):
        self.completed.append(message_id)

    def fail_incoming_message(self, message_id, error):
        self.failed.append((message_id, error))


def fake_event():
    return SimpleNamespace(
        event=SimpleNamespace(
            message=SimpleNamespace(message_id="om_test"),
            sender=SimpleNamespace(sender_id=SimpleNamespace(open_id="ou_test")),
        )
    )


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


class ExtractTextTests(unittest.TestCase):
    def test_gameplay_button_rejects_stale_runtime_or_scene(self) -> None:
        value = {
            "session_id": "s1",
            "runtime_version": 4,
            "scene_id": "hall",
        }
        current = {
            "session_id": "s1",
            "runtime_version": 4,
            "current_scene": "hall",
        }

        self.assertTrue(gameplay_button_context_matches(value, current))
        self.assertFalse(
            gameplay_button_context_matches(
                value,
                {**current, "runtime_version": 5},
            )
        )
        self.assertFalse(
            gameplay_button_context_matches(
                value,
                {**current, "current_scene": "guest_seat"},
            )
        )

    def test_gameplay_progress_copy_matches_selected_action(self) -> None:
        self.assertIn(
            "目标场景",
            gameplay_progress_copy("前往「萧家大厅」，检查席间反应"),
        )
        self.assertIn("调查", gameplay_progress_copy("观察族老的神色"))
        self.assertNotIn("手里又有了哪些线索", gameplay_progress_copy("观察族老"))

    def test_callback_toasts_use_feishu_compatible_visual_semantics(self) -> None:
        self.assertEqual(
            normalize_callback_toast("success", "操作完成"),
            ("info", "✅ 操作完成"),
        )
        self.assertEqual(
            normalize_callback_toast("warning", "状态已变化"),
            ("info", "⚠️ 状态已变化"),
        )
        self.assertEqual(
            normalize_callback_toast("error", "执行失败"),
            ("error", "执行失败"),
        )

    def test_ready_status_naturally_leads_to_player_selection(self) -> None:
        text = creation_ready_status(
            {
                "theme": "卡利姆多梦境异常",
                "player_identity": "暗夜精灵",
                "hook": "翡翠梦境正在侵蚀现实",
            }
        )

        self.assertIn("好，就按这个设定来", text)
        self.assertIn("你自己玩", text)
        self.assertIn("朋友一起", text)
        self.assertNotIn("这个世界已经有了清晰的轮廓", text)
        self.assertNotIn("我会等你确认好", text)
        self.assertNotIn("正式打开这个世界", text)
        self.assertNotIn("卡利姆多梦境异常", text)
        self.assertNotIn("生成标准", text)
        self.assertNotIn("GamePlan", text)
        self.assertNotIn("内部状态", text)

    def test_ready_status_skips_roster_copy_after_players_are_selected(self) -> None:
        text = creation_ready_status(
            {
                "theme": "卡利姆多梦境异常",
                "player_identity": "暗夜精灵",
                "hook": "翡翠梦境正在侵蚀现实",
            },
            next_step="scale",
        )

        self.assertIn("和谁一起玩已经定了", text)
        self.assertIn("轻一点", text)
        self.assertIn("更丰富", text)
        self.assertNotIn("正式打开这个世界", text)
        self.assertNotIn("GamePlan", text)

    def test_extracts_and_strips_text(self) -> None:
        self.assertEqual(extract_text('{"text":"  ping  "}'), "ping")

    def test_invalid_content_is_empty(self) -> None:
        self.assertEqual(extract_text("not-json"), "")

    def test_deployment_success_hides_internal_ids_and_token_usage(self) -> None:
        text = deployment_success_text("雪山最后一班缆车")
        self.assertIn("雪山最后一班缆车", text)
        self.assertIn("单人模式", text)
        self.assertNotIn("私人线索", text)
        self.assertNotIn("Session", text)
        self.assertNotIn("token", text.lower())

    def test_deployment_success_naturally_explains_image_quota_fallback(self) -> None:
        text = deployment_success_text(
            "雪山最后一班缆车",
            media_notice=(
                "🎨 **专属画面这次没有赶上开场**\n\n"
                "绘图服务当前的使用额度已经到上限，游戏可以继续。"
            ),
        )

        self.assertIn("专属画面这次没有赶上开场", text)
        self.assertIn("游戏可以继续", text)
        self.assertNotIn("SetLimitExceeded", text)
        self.assertNotIn("429", text)

    def test_group_message_text_removes_bot_mention_placeholder(self) -> None:
        mentions = [SimpleNamespace(key="@_user_1")]
        self.assertEqual(
            strip_message_mentions("@_user_1 调查航行日志", mentions),
            "调查航行日志",
        )

    def test_plain_card_button_routes_by_action_value(self) -> None:
        action = SimpleNamespace(
            name=None,
            value={
                "action": "world_start_confirm",
                "draft_id": "draft_1",
            },
        )
        self.assertEqual(resolve_card_action_name(action), "world_start_confirm")

    def test_callback_prefers_stable_value_action_over_unique_wire_name(self) -> None:
        action = SimpleNamespace(
            name="reset_scope_select__2",
            value={"action": "reset_scope_select", "scope": "game"},
        )

        self.assertEqual(resolve_card_action_name(action), "reset_scope_select")

    def test_content_scale_button_routes_when_feishu_omits_name(self) -> None:
        card = build_content_scale_card(
            draft_id="d1",
            play_mode="single",
            player_count=1,
        )
        button = card_buttons(card)[0]
        action = SimpleNamespace(name=None, value=button["value"])

        self.assertEqual(resolve_card_action_name(action), CONTENT_SCALE_SELECT_ACTION)

    def test_existing_start_button_with_only_draft_id_still_routes(self) -> None:
        action = SimpleNamespace(name=None, value={"draft_id": "draft_1"})
        self.assertEqual(resolve_card_action_name(action), "world_start_confirm")

    def test_form_card_action_name_remains_supported(self) -> None:
        action = SimpleNamespace(
            name="player_mode_single",
            value={"action": "ignored_fallback"},
        )
        self.assertEqual(resolve_card_action_name(action), "player_mode_single")

    def test_all_reset_buttons_route_when_feishu_omits_button_name(self) -> None:
        context = ResetFlowContext(
            open_id="ou_test",
            pending_type="free_description_input",
            collection_id="c1",
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="creative",
            session_id=None,
            session_title=None,
            session_owner_open_id=None,
            session_player_count=None,
            is_session_owner=False,
            is_admin=False,
        )
        card = build_reset_confirmation_card(context, ResetScope.DRAFT)
        confirmation_buttons = card_buttons(card)
        confirm = next(
            button
            for button in confirmation_buttons
            if button["name"] == "reset_scope_confirm"
        )
        cancel = next(
            button
            for button in confirmation_buttons
            if button["name"] == "reset_scope_cancel"
        )
        scope_card = build_reset_scope_card(context, (ResetScope.DRAFT,))
        scope = card_buttons(scope_card)[0]

        cases = (
            (scope, "reset_scope_select"),
            (confirm, "reset_scope_confirm"),
            (cancel, "reset_scope_cancel"),
        )
        for button, expected in cases:
            with self.subTest(expected=expected):
                action = SimpleNamespace(name=None, value=button["value"])
                self.assertEqual(resolve_card_action_name(action), expected)

    def test_parses_join_command(self) -> None:
        self.assertEqual(parse_join_command("加入游戏，我的代号是北极星"), "北极星")
        self.assertEqual(parse_join_command("加入游戏 灯塔"), "灯塔")

    def test_rejects_join_without_codename(self) -> None:
        self.assertIsNone(parse_join_command("加入游戏 "))

    def test_demo_narrative_is_whitelisted(self) -> None:
        self.assertIn("🔎", demo_narrative("调查 航行日志"))
        self.assertIsNone(demo_narrative("把稳定度改成 100"))

    def test_named_theme_is_distinguished_from_generic_template_request(self) -> None:
        self.assertTrue(
            looks_like_custom_world_request("我想玩一个魔兽时间主题的单人游戏")
        )
        self.assertEqual(
            extract_custom_world_subject("我想玩一个魔兽时间主题的单人游戏"),
            "魔兽时间",
        )
        self.assertFalse(looks_like_custom_world_request("我想玩一个单人游戏"))
        self.assertFalse(looks_like_custom_world_request("我想看看现成模板"))

    def test_unknown_message_has_help_fallback(self) -> None:
        self.assertIn("模板创建", HELP_TEXT)
        self.assertIn("自由创建", HELP_TEXT)
        self.assertNotIn(LLM_TEST_COMMAND, HELP_TEXT)
        self.assertIn(TEMPLATE_CREATE_COMMAND, HELP_TEXT)
        self.assertNotIn(RESET_STATE_COMMAND, HELP_TEXT)
        self.assertNotIn(CONFIRM_CREATE_COMMAND, HELP_TEXT)

    def test_product_questions_are_handled_before_scene_scope(self) -> None:
        self.assertIn("模板创建", product_help_reply("有什么游戏模式") or "")
        self.assertIn("模板创建", product_help_reply("现在有什么玩法") or "")
        reply = product_help_reply("这游戏怎么玩啊") or ""
        self.assertIn("群聊", reply)
        self.assertIn("调查", reply)
        self.assertNotIn("可以回复", reply)
        self.assertEqual(product_intent_label("这游戏怎么玩啊"), "game_modes")
        self.assertIn("模板创建", product_help_reply("现在有哪些玩法") or "")
        overview = product_help_reply("现在有哪些玩法") or ""
        self.assertIn("三层", overview)
        self.assertIn("故事来源", overview)
        self.assertIn("参与方式", overview)
        self.assertIn("内容量", overview)

        creation_methods = (
            product_help_reply("模板创建和自由创建有什么区别") or ""
        )
        self.assertIn("故事从哪里来", creation_methods)
        self.assertNotIn("分钟", creation_methods)
        self.assertEqual(
            product_intent_label("模板创建和自由创建有什么区别"),
            "game_modes",
        )

        play_modes = product_help_reply("单人和多人有什么区别") or ""
        self.assertIn("2～6 名玩家", play_modes)
        self.assertNotIn("分钟", play_modes)

        content_scale = product_help_reply("轻量和丰富有什么区别") or ""
        self.assertIn("多种调查方式", content_scale)
        self.assertIn("更多旁证", content_scale)
        self.assertNotIn("分钟", content_scale)
        self.assertNotIn("2～6 名玩家", content_scale)
        self.assertEqual(product_help_reply("帮助"), HELP_TEXT)
        self.assertIsNone(product_help_reply("我现在能做什么"))
        self.assertIn("加入游戏", product_help_reply("怎么加入游戏") or "")
        self.assertIn(
            "默认开启", product_help_reply("支持生图吗", image_enabled=True) or ""
        )
        self.assertIn("不会用", product_help_reply("会用我的工作数据吗") or "")
        self.assertEqual(product_intent_label("现在有什么玩法"), "game_modes")
        self.assertTrue(looks_like_product_question("配置时还能看哪些玩法吗"))

    def test_exit_game_accepts_natural_phrasing(self) -> None:
        self.assertTrue(is_exit_game_command("退出当前游戏吧"))
        self.assertTrue(is_exit_game_command("我想离开这局游戏"))
        self.assertTrue(is_exit_game_command("我想退出这个游戏"))
        self.assertTrue(is_exit_game_command("我不想玩了"))
        self.assertTrue(is_exit_game_command("结束这一局吧"))
        self.assertTrue(is_exit_game_command("不玩了"))
        self.assertTrue(is_exit_game_command("我先退了"))
        self.assertTrue(is_exit_game_command("先撤了"))
        self.assertTrue(is_exit_game_command("这局就到这里吧"))
        self.assertTrue(is_exit_game_command("我不继续玩了"))
        self.assertTrue(is_exit_game_command("我不接着玩这局了"))
        self.assertTrue(is_exit_game_command("结束参与这局吧"))
        self.assertTrue(is_exit_game_command("请把我移出这局吧"))
        self.assertTrue(is_exit_game_command("后面你们继续吧，我先撤了"))
        self.assertFalse(is_exit_game_command("怎么退出当前游戏"))
        self.assertFalse(is_exit_game_command("我能退出这个游戏吗"))
        self.assertFalse(is_exit_game_command("我不想退出当前游戏"))
        self.assertFalse(is_exit_game_command("不要退出这局"))
        self.assertFalse(is_exit_game_command("我先离开驾驶舱"))
        self.assertFalse(is_exit_game_command("结束扫描"))

    def test_exit_help_does_not_require_a_fixed_phrase(self) -> None:
        reply = product_help_reply("怎么退出游戏") or ""
        self.assertIn("不需要固定说法", reply)
        self.assertNotIn("退出当前游戏", reply)
        self.assertEqual(product_intent_label("怎么退出游戏"), "exit_help")

    def test_reselect_template_accepts_natural_phrasing_without_overmatching(self):
        for message in (
            "我想重新选模板",
            "这个不想玩了，换一个吧",
            "我想玩别的",
            "看看其他世界",
            "重新选",
            "换一个剧本",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_reselect_template_request(message))

        for message in (
            "能重新选模板吗",
            "我不想重新选模板",
            "换一个角色",
            "换个结局",
            "我想换个场景",
        ):
            with self.subTest(message=message):
                self.assertFalse(is_reselect_template_request(message))

    def test_reset_state_accepts_natural_phrasing_without_overmatching(self):
        for message in (
            "重置状态",
            "把状态重置一下，结束这个游戏",
            "帮我重置当前状态",
            "清理当前状态",
            "结束这局并清理资源",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_reset_state_request(message))

        for message in (
            "怎么重置状态",
            "能不能重置状态",
            "重置状态会怎么样",
            "不要重置状态",
            "退出这个游戏吧，不想玩了",
            "结束这个游戏",
            "怎么重新开始",
            "重新开始模板选择",
        ):
            with self.subTest(message=message):
                self.assertFalse(is_reset_state_request(message))

    def test_restart_game_is_distinct_from_reset_only(self) -> None:
        for message in (
            "重新开始",
            "重新开始一下游戏",
            "我想从头开始",
            "把这局从头开始",
            "再来一局",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_restart_game_request(message))
                self.assertFalse(is_reset_state_request(message))
                self.assertIsNone(parse_lifecycle_request(message))

        for message in (
            "怎么重新开始",
            "不要重新开始",
            "重新开始模板选择",
        ):
            with self.subTest(message=message):
                self.assertFalse(is_restart_game_request(message))

    def test_lifecycle_parser_supports_compound_exit_and_reset_requests(self):
        exit_and_memory = parse_lifecycle_request("退出游戏并重置对话")
        reset_and_exit = parse_lifecycle_request("重置并退出游戏")
        short_compound = parse_lifecycle_request("退出并重置")
        reversed_short = parse_lifecycle_request("重置并退出")
        polite_short = parse_lifecycle_request("退出并重置吧")
        polite_reversed = parse_lifecycle_request("重置并退出吧")
        reset_state = parse_lifecycle_request("重置状态")

        self.assertTrue(exit_and_memory.exit_game)
        self.assertTrue(exit_and_memory.reset_conversation)
        self.assertFalse(exit_and_memory.reset_state)
        self.assertTrue(reset_and_exit.exit_game)
        self.assertTrue(reset_and_exit.reset_state)
        self.assertFalse(reset_and_exit.reset_conversation)
        self.assertTrue(short_compound.exit_game)
        self.assertTrue(short_compound.reset_state)
        self.assertTrue(reversed_short.exit_game)
        self.assertTrue(reversed_short.reset_state)
        self.assertTrue(polite_short.exit_game)
        self.assertTrue(polite_short.reset_state)
        self.assertTrue(polite_reversed.exit_game)
        self.assertTrue(polite_reversed.reset_state)
        self.assertTrue(reset_state.reset_state)

    def test_lifecycle_parser_does_not_execute_questions_or_negations(self):
        self.assertIsNone(parse_lifecycle_request("怎么退出并重置状态"))
        self.assertIsNone(parse_lifecycle_request("能重置并退出游戏吗"))
        request = parse_lifecycle_request("不要重置状态，我只想退出这个游戏")
        self.assertTrue(request.exit_game)
        self.assertFalse(request.reset_state)

    def test_model_identity_question_has_direct_answer(self) -> None:
        self.assertTrue(is_model_identity_query("你是什么模型"))
        self.assertTrue(is_model_identity_query("介绍一下你自己"))
        reply = model_identity_reply("doubao-seed-2-1-pro-260628")
        self.assertIn("飞书剧本杀", reply)
        self.assertIn("豆包 Seed 2.1 Pro", reply)
        self.assertIn("AI 游戏主持人", reply)
        self.assertIn("发起人也会作为玩家", reply)
        self.assertNotIn("飞书异界", reply)
        self.assertNotIn("AI测试", reply)

    def test_self_identity_is_distinct_from_model_identity(self) -> None:
        for message in (
            "我是谁",
            "我是什么角色",
            "我的身份是什么",
            "这局给我分了谁",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_self_identity_query(message))
                self.assertFalse(is_model_identity_query(message))
        self.assertFalse(is_self_identity_query("你是谁"))
        self.assertFalse(is_self_identity_query("我是谁写的代码"))

    def test_natural_template_request_is_an_action(self) -> None:
        self.assertTrue(is_template_create_request("我玩模板创建吧"))
        self.assertTrue(is_template_create_request("我想玩模板"))
        self.assertFalse(is_template_create_request("模板创建是什么"))

    def test_template_entry_extracts_play_mode_instead_of_losing_it(self) -> None:
        single = parse_template_entry_request("我想玩下单人模板")
        multiplayer = parse_template_entry_request("我们4个人想玩模板")
        two_player = parse_template_entry_request("我们两个人想玩模板")
        colloquial_two_player = parse_template_entry_request("我跟朋友俩人玩模板")

        self.assertEqual(single.play_mode, "single")
        self.assertEqual(single.player_count, 1)
        self.assertEqual(multiplayer.play_mode, "multiplayer")
        self.assertEqual(multiplayer.player_count, 4)
        self.assertEqual(two_player.play_mode, "multiplayer")
        self.assertEqual(two_player.player_count, 2)
        self.assertEqual(colloquial_two_player.play_mode, "multiplayer")
        self.assertEqual(colloquial_two_player.player_count, 2)
        self.assertIsNone(parse_template_entry_request("有哪些单人模板"))

    def test_template_entry_tolerates_module_typo_without_starting_free_world(self) -> None:
        parsed = parse_template_entry_request("我想玩单人模块")

        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.play_mode, "single")
        self.assertEqual(parsed.player_count, 1)
        self.assertIsNone(extract_custom_world_subject("我想玩单人模块"))
        self.assertEqual(
            canonicalize_creation_vocabulary("我想玩丰富的单人模块"),
            "我想玩丰富的单人模板",
        )
        real_world_module = "我想玩空间站能源模块故障主题"
        self.assertEqual(
            canonicalize_creation_vocabulary(real_world_module),
            real_world_module,
        )
        self.assertIsNotNone(extract_custom_world_subject(real_world_module))

    def test_template_entry_slots_are_independent_of_word_order(self) -> None:
        cases = (
            "我想玩丰富的单人模板模式",
            "单人模板丰富",
            "丰富模板单人",
            "模板单人长篇",
        )

        for message in cases:
            with self.subTest(message=message):
                parsed = parse_template_entry_request(message)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.play_mode, "single")
                self.assertEqual(parsed.player_count, 1)
                self.assertEqual(parsed.content_scale, "long")

    def test_template_slot_question_does_not_start_creation(self) -> None:
        self.assertIsNone(parse_template_entry_request("有哪些丰富的单人模板"))
        self.assertIsNone(parse_template_entry_request("单人模板和多人模板有什么区别"))

    def test_start_game_statement_is_not_a_hidden_command_requirement(self) -> None:
        self.assertTrue(is_start_game_request("现在可以开始游戏了"))
        self.assertTrue(is_start_game_request("就这样开始"))
        self.assertTrue(is_start_game_request("可以"))
        self.assertTrue(is_start_game_request("确认创建"))
        self.assertFalse(is_start_game_request("现在可以开始游戏吗"))

    def test_template_selection_can_request_immediate_start_in_same_message(self) -> None:
        self.assertTrue(is_immediate_start_request("4，可以开始了，不用确认"))
        self.assertTrue(is_immediate_start_request("2可开始了"))
        self.assertTrue(is_immediate_start_request("3能开始"))
        self.assertTrue(is_immediate_start_request("1可以开了"))
        self.assertTrue(is_immediate_start_request("选择第3个并开始"))
        self.assertTrue(is_immediate_start_request("第2个，直接开局"))
        self.assertFalse(is_immediate_start_request("第4个，可以开始吗"))
        self.assertFalse(is_immediate_start_request("第4个，先别开始"))
        self.assertFalse(is_immediate_start_request("第4个，不可开始"))

    def test_returning_to_a_scene_is_not_an_exit_command(self) -> None:
        self.assertFalse(is_exit_game_command("回到档案库吧"))
        self.assertFalse(is_exit_game_command("返回控制室"))

    def test_template_catalog_question_is_not_generic_game_modes(self) -> None:
        self.assertTrue(is_template_catalog_query("现在有哪些模板啊"))
        self.assertTrue(is_template_catalog_query("有什么固定剧本可选"))
        self.assertFalse(is_template_catalog_query("我想玩模板创建"))
        self.assertFalse(is_template_catalog_query("模板创建是什么"))
        self.assertFalse(
            is_template_catalog_query("模板创建和自由创建有什么区别")
        )
        self.assertTrue(is_other_templates_query("还有其他模板吗"))
        self.assertTrue(is_other_templates_query("有没有别的固定剧本"))

    def test_natural_free_creation_extracts_description(self) -> None:
        self.assertEqual(
            parse_free_create_request("我想自由创建一个海底研究站"),
            "海底研究站",
        )
        self.assertEqual(parse_free_create_request("自由创建"), "")
        self.assertEqual(parse_free_create_request("自由创建吧"), "")
        self.assertEqual(parse_free_create_request("我想玩自由创建啊"), "")
        self.assertEqual(
            parse_free_create_request("自由创建一个魔法世界吧"),
            "魔法世界",
        )
        self.assertIsNone(parse_free_create_request("自由创建是什么"))
        self.assertEqual(
            free_create_description_from_intent("我想创建一个魔兽世界主题的游戏"),
            "我想创建一个魔兽世界主题的游戏",
        )
        self.assertEqual(free_create_description_from_intent("开始自由创建"), "")

    def test_duplicate_message_is_not_dispatched(self) -> None:
        store = FakeDedupStore(claimed=False)
        handled = []
        result = process_incoming_message(store, fake_event(), handled.append)
        self.assertFalse(result)
        self.assertEqual(handled, [])
        self.assertEqual(store.ensure_calls, 1)

    def test_claimed_message_is_completed_after_dispatch(self) -> None:
        store = FakeDedupStore()
        handled = []
        result = process_incoming_message(store, fake_event(), handled.append)
        self.assertTrue(result)
        self.assertEqual(len(handled), 1)
        self.assertEqual(store.completed, ["om_test"])
        self.assertEqual(store.failed, [])
        self.assertEqual(store.ensure_calls, 1)

    def test_long_connection_restarts_after_unexpected_exit(self) -> None:
        class FakeGateway:
            def __init__(self):
                self.calls = 0

            def start_long_connection(self, handler):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("connection dropped")
                raise KeyboardInterrupt()

        gateway = FakeGateway()
        delays = []
        with self.assertRaises(KeyboardInterrupt):
            run_long_connection_forever(
                gateway,
                lambda event: None,
                retry_delay_seconds=0.1,
                sleep_fn=delays.append,
            )

        self.assertEqual(gateway.calls, 2)
        self.assertEqual(delays, [0.1])

    def test_long_connection_passes_card_callback_when_configured(self) -> None:
        received = []

        class FakeGateway:
            def start_long_connection(self, handler, card_action_handler):
                received.append((handler, card_action_handler))
                raise KeyboardInterrupt()

        message_handler = lambda event: None
        card_handler = lambda event: None
        with self.assertRaises(KeyboardInterrupt):
            run_long_connection_forever(
                FakeGateway(),
                message_handler,
                card_action_handler=card_handler,
            )

        self.assertEqual(received, [(message_handler, card_handler)])


if __name__ == "__main__":
    unittest.main()
