import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from src.agents.narrative_agent import (
    NarrativeAgent,
    NarrativeResult,
    PrivateScopeResult,
)
from src.agents.intent_router_agent import IntentResult, IntentRouterAgent
from src.agents.template_selection_agent import TemplateSelectionAgent
from src.agents.world_compiler_agent import BriefPatch
from src.agents.world_compiler_agent import (
    DISCOVERY_PROMPT,
    FREE_WORLD_CONTENT_PROMPT,
    DiscoveryTurn,
    WORLD_COMPACTION_PROMPT,
    WORLD_COMPILER_PROMPT,
    WorldCompactState,
    WorldCompilerAgent,
)
from src.application.social_reply import SocialReplyService
from src.world_schema import GeneratedGamePlanContent


class LLMContractTests(unittest.TestCase):
    def test_world_structured_generation_uses_responses_api_and_json_schema(self) -> None:
        model = Mock()
        model.with_structured_output.return_value = Mock()
        settings = SimpleNamespace(
            llm_timeout_seconds=20,
            llm_compile_timeout_seconds=90,
            llm_compile_max_retries=0,
            llm_compile_max_output_tokens=4096,
            llm_compile_schema_retries=1,
        )

        with patch(
            "src.agents.world_compiler_agent.create_chat_model",
            return_value=model,
        ) as create_model:
            WorldCompilerAgent(settings)

        compile_call = create_model.call_args_list[0]
        self.assertEqual(compile_call.kwargs["timeout_seconds"], 90)
        self.assertEqual(compile_call.kwargs["max_retries"], 0)
        self.assertEqual(compile_call.kwargs["max_output_tokens"], 4096)
        self.assertEqual(
            [call.kwargs["api_mode"] for call in create_model.call_args_list],
            ["responses", "responses", "responses"],
        )
        for schema_call in model.with_structured_output.call_args_list:
            self.assertEqual(schema_call.kwargs["method"], "json_schema")
            self.assertTrue(schema_call.kwargs["strict"])
        schemas = [call.args[0] for call in model.with_structured_output.call_args_list]
        self.assertIn(GeneratedGamePlanContent, schemas)

    def test_free_world_content_schema_excludes_authoritative_runtime_fields(self) -> None:
        fields = set(GeneratedGamePlanContent.model_fields)

        self.assertFalse(
            fields
            & {
                "template_id",
                "brief_id",
                "preset_id",
                "content_scale",
                "reality_mode",
                "player_count",
                "actions",
                "state_variables",
                "resource_plan",
                "presentation",
            }
        )
        self.assertIn("不要输出或选择 template_id", FREE_WORLD_CONTENT_PROMPT)
        self.assertIn("在区间内", FREE_WORLD_CONTENT_PROMPT)

    def test_latency_sensitive_agents_stay_on_chat_completions(self) -> None:
        settings = SimpleNamespace(
            llm_intent_model="doubao-mini",
            llm_social_model="doubao-mini",
            llm_model="doubao-lite",
            llm_timeout_seconds=20,
            social_reply_mode="model",
        )

        with patch(
            "src.agents.intent_router_agent.create_chat_model",
            return_value=Mock(),
        ) as create_intent:
            IntentRouterAgent(settings)
        self.assertEqual(
            create_intent.call_args.kwargs["api_mode"], "chat_completions"
        )

        narrative_model = Mock()
        with patch(
            "src.agents.narrative_agent.create_chat_model",
            return_value=narrative_model,
        ) as create_narrative:
            NarrativeAgent(settings)
        self.assertEqual(
            [call.kwargs["api_mode"] for call in create_narrative.call_args_list],
            ["chat_completions", "chat_completions"],
        )

        with patch(
            "src.agents.template_selection_agent.create_chat_model",
            return_value=Mock(),
        ) as create_template:
            TemplateSelectionAgent(settings)
        self.assertEqual(
            create_template.call_args.kwargs["api_mode"], "chat_completions"
        )

        with patch(
            "src.application.social_reply.create_chat_model",
            return_value=Mock(),
        ) as create_social:
            service = SocialReplyService(settings)
            _ = service.structured_model
        self.assertEqual(
            create_social.call_args.kwargs["api_mode"], "chat_completions"
        )

    def test_full_gameplan_compile_retries_missing_structured_submission_once(self) -> None:
        raw_first = Mock()
        raw_first.usage_metadata = {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
        }
        raw_first.response_metadata = {"finish_reason": "stop"}
        raw_first.content = ""
        raw_first.tool_calls = []
        raw_second = Mock()
        raw_second.usage_metadata = {
            "input_tokens": 110,
            "output_tokens": 60,
            "total_tokens": 170,
        }
        parsed_plan = Mock()
        structured = Mock()
        structured.invoke.side_effect = [
            {"raw": raw_first, "parsed": None, "parsing_error": None},
            {"raw": raw_second, "parsed": parsed_plan, "parsing_error": None},
        ]
        agent = WorldCompilerAgent.__new__(WorldCompilerAgent)
        agent.structured_model = structured
        brief = Mock()
        brief.preset_id = "echo_ship"
        brief.model_dump.return_value = {"preset_id": "echo_ship"}
        template = Mock()
        template.model_dump.return_value = {"template_id": "three_act_mystery_v1"}

        result = agent.compile(brief, template)

        self.assertIs(result.plan, parsed_plan)
        self.assertEqual(result.usage.total_tokens, 320)
        self.assertEqual(structured.invoke.call_count, 2)
        retry_system = structured.invoke.call_args_list[1].args[0][0].content
        self.assertIn("上一轮 JSON 提交失败", retry_system)
        self.assertIn("GamePlan JSON Schema", retry_system)

    def test_full_gameplan_compile_retries_sdk_pydantic_parse_error(self) -> None:
        try:
            BriefPatch.model_validate({"theme": 123})
        except ValidationError as exc:
            validation_error = exc
        raw_second = Mock()
        raw_second.usage_metadata = {
            "input_tokens": 110,
            "output_tokens": 60,
            "total_tokens": 170,
        }
        parsed_plan = Mock()
        structured = Mock()
        structured.invoke.side_effect = [
            validation_error,
            {"raw": raw_second, "parsed": parsed_plan, "parsing_error": None},
        ]
        agent = WorldCompilerAgent.__new__(WorldCompilerAgent)
        agent.structured_model = structured
        agent.compile_schema_retries = 1
        brief = Mock()
        brief.preset_id = "echo_ship"
        brief.model_dump.return_value = {"preset_id": "echo_ship"}
        template = Mock()
        template.model_dump.return_value = {"template_id": "three_act_mystery_v1"}

        result = agent.compile(brief, template)

        self.assertIs(result.plan, parsed_plan)
        self.assertEqual(structured.invoke.call_count, 2)
        retry_system = structured.invoke.call_args_list[1].args[0][0].content
        self.assertIn("string_type", retry_system)
        self.assertNotIn("input_value", retry_system)

    def test_discovery_prompt_allows_user_delegated_creative_decisions(self) -> None:
        self.assertIn("你帮我想", DISCOVERY_PROMPT)
        self.assertIn("直接给出一个能玩的具体方案", DISCOVERY_PROMPT)
        self.assertIn("不要默认使用", DISCOVERY_PROMPT)

    def test_discovery_prompt_normalizes_obvious_named_concept_typos(self) -> None:
        self.assertIn("同音字", DISCOVERY_PROMPT)
        self.assertIn("魔兽时间主题", DISCOVERY_PROMPT)

    def test_discovery_timeout_does_not_trigger_a_second_long_model_call(self) -> None:
        discovery_model = Mock()
        discovery_model.invoke.side_effect = TimeoutError("request timed out")
        agent = WorldCompilerAgent.__new__(WorldCompilerAgent)
        agent.discovery_model = discovery_model

        with self.assertRaisesRegex(RuntimeError, "解析超时"):
            agent.discover(
                mode="free_description",
                current_draft={"theme": "斗破苍穹"},
                latest_user_message="从退婚事件开始",
                turn_count=1,
            )

        self.assertEqual(discovery_model.invoke.call_count, 1)

    def test_discovery_retries_when_sdk_raises_json_parse_error(self) -> None:
        raw_second = Mock()
        raw_second.usage_metadata = {
            "input_tokens": 120,
            "output_tokens": 80,
            "total_tokens": 200,
        }
        parsed = DiscoveryTurn(
            patch=BriefPatch(theme="魔兽世界"),
            ready_to_preview=False,
            summary="已规范化用户主题",
        )
        model = Mock()
        model.invoke.side_effect = [
            ValidationError.from_exception_data("DiscoveryTurn", []),
            {"raw": raw_second, "parsed": parsed, "parsing_error": None},
        ]
        agent = WorldCompilerAgent.__new__(WorldCompilerAgent)
        agent.discovery_model = model

        result = agent.discover(
            mode="free_description",
            current_draft={},
            latest_user_message="魔兽时间主题",
            turn_count=0,
        )

        self.assertEqual(result.turn.patch.theme, "魔兽世界")
        self.assertEqual(model.invoke.call_count, 2)
        self.assertIn(
            "确保 JSON 完整闭合",
            model.invoke.call_args_list[1].args[0][0].content,
        )

    def test_discovery_prompt_defines_clear_world_acceptance_contract(self) -> None:
        self.assertIn("一句话或几段文字", DISCOVERY_PROMPT)
        self.assertIn("ready：内容安全", DISCOVERY_PROMPT)
        self.assertIn("needs_clarification", DISCOVERY_PROMPT)
        self.assertIn("blocked", DISCOVERY_PROMPT)
        self.assertIn("玩家身份、玩家目标和氛围可以由你提出", DISCOVERY_PROMPT)
        self.assertIn("change_intent", DiscoveryTurn.model_json_schema()["properties"])
        self.assertIn("replace_fields", DiscoveryTurn.model_json_schema()["properties"])
        self.assertIn("明确替换、撤销或纠正", DISCOVERY_PROMPT)
        self.assertIn("input_mode=full_snapshot", DISCOVERY_PROMPT)
        self.assertIn("previous_user_description", DISCOVERY_PROMPT)

    def test_world_compiler_preserves_input_safety_boundary(self) -> None:
        self.assertIn("world_brief.forbidden_topics", WORLD_COMPILER_PROMPT)
        self.assertIn("不得自行加入色情或性剥削", WORLD_COMPILER_PROMPT)
        self.assertIn("forbidden_topics", FREE_WORLD_CONTENT_PROMPT)

    def test_world_compiler_uses_template_limits_without_copying_fixed_story(self) -> None:
        self.assertIn("generation_budget", FREE_WORLD_CONTENT_PROMPT)
        self.assertIn("不负责运行时控制字段", FREE_WORLD_CONTENT_PROMPT)
        self.assertIn("actions", FREE_WORLD_CONTENT_PROMPT)
        self.assertIn("不要填写图片文件名", FREE_WORLD_CONTENT_PROMPT)

    def test_world_compaction_contract_preserves_user_facts_and_sources(self) -> None:
        self.assertIn("locked_facts", WORLD_COMPACTION_PROMPT)
        self.assertIn("不得擅自改写", WORLD_COMPACTION_PROMPT)
        self.assertIn("source_segment_ids", WORLD_COMPACTION_PROMPT)
        state = WorldCompactState.model_validate(
            {
                "world": "云上城市",
                "locked_facts": ["居民需要交出记忆"],
                "superseded_facts": ["居民原本不需要交出记忆"],
                "source_segment_ids": ["seg_1"],
            }
        )
        self.assertEqual(state.source_segment_ids, ["seg_1"])
        self.assertEqual(
            state.superseded_facts, ["居民原本不需要交出记忆"]
        )

    def test_discovery_tokenization_texts_cover_prompt_schema_and_payload(self) -> None:
        texts = WorldCompilerAgent.discovery_tokenization_texts(
            mode="free_description",
            current_draft={"theme": "记忆城市"},
            latest_user_message="城市每天丢失一段记忆",
            turn_count=2,
            recent_conversation=[{"role": "user", "content": "第一段"}],
            input_mode="full_snapshot",
            previous_user_description="旧城市每天丢失记忆",
        )

        self.assertEqual(len(texts), 3)
        self.assertIn("先判断内容状态", texts[0])
        self.assertIn("ready_to_preview", texts[1])
        self.assertIn("城市每天丢失一段记忆", texts[2])
        self.assertIn('"input_mode": "full_snapshot"', texts[2])
        self.assertIn("旧城市每天丢失记忆", texts[2])

    def test_narrative_result_rejects_unknown_fields(self) -> None:
        with self.assertRaises(ValidationError):
            NarrativeResult.model_validate(
                {
                    "text": "收到信号。",
                    "visibility": "private",
                    "unexpected_state_change": {"stability": 100},
                }
            )

    def test_narrative_visibility_is_whitelisted(self) -> None:
        with self.assertRaises(ValidationError):
            NarrativeResult.model_validate(
                {"text": "秘密", "visibility": "all_players"}
            )

    def test_private_scope_requires_explicit_clue_references(self) -> None:
        with self.assertRaises(ValidationError):
            PrivateScopeResult.model_validate(
                {
                    "in_scope": True,
                    "category": "hint",
                    "confidence": 0.9,
                    "reply": "先检查日志。",
                }
            )

    def test_partial_reply_streams_only_after_boundary_metadata(self) -> None:
        buffer = (
            '{"in_scope":true,"category":"clue","confidence":0.95,'
            '"referenced_clue_ids":["C01"],"reply":"日志在警告你'
        )
        partial = NarrativeAgent._extract_validated_partial_reply(buffer, {"C01"})
        self.assertEqual(partial, "日志在警告你")

    def test_partial_reply_does_not_stream_unknown_clue(self) -> None:
        buffer = (
            '{"in_scope":true,"category":"clue","confidence":0.95,'
            '"referenced_clue_ids":["C99"],"reply":"不该出现的秘密'
        )
        partial = NarrativeAgent._extract_validated_partial_reply(buffer, {"C01"})
        self.assertIsNone(partial)

    def test_intent_router_cannot_propose_state_mutation(self) -> None:
        with self.assertRaises(ValidationError):
            IntentResult.model_validate(
                {"intent": "reset_session", "confidence": 0.99}
            )

    def test_compact_intent_output_is_whitelisted(self) -> None:
        result = IntentRouterAgent._parse_output("G|0.99")
        self.assertEqual(result.intent, "game_modes")
        self.assertEqual(result.confidence, 0.99)

    def test_compact_intent_can_propose_safe_draft_start(self) -> None:
        result = IntentRouterAgent._parse_output("T|0.96")
        self.assertEqual(result.intent, "start_template")

    def test_lobby_template_intent_keeps_single_or_multiplayer_slot(self) -> None:
        single = IntentRouterAgent._parse_output(
            "START_TEMPLATE+SINGLE+SCALE_LONG|0.98",
            phase="lobby",
        )
        multiplayer = IntentRouterAgent._parse_output(
            "START_TEMPLATE+MULTIPLAYER+PLAYERS_2|0.97",
            phase="lobby",
        )
        unspecified_count = IntentRouterAgent._parse_output(
            "START_TEMPLATE+MULTIPLAYER|0.96",
            phase="lobby",
        )

        self.assertEqual(single.intent, "start_template")
        self.assertEqual(single.play_mode, "single")
        self.assertIsNone(single.player_count)
        self.assertEqual(single.content_scale, "long")
        self.assertEqual(multiplayer.play_mode, "multiplayer")
        self.assertEqual(multiplayer.player_count, 2)
        self.assertEqual(unspecified_count.play_mode, "multiplayer")
        self.assertIsNone(unspecified_count.player_count)

    def test_creation_reselect_intent_keeps_all_template_slots(self) -> None:
        result = IntentRouterAgent._parse_output(
            "T+MULTIPLAYER+PLAYERS_4+SCALE_SHORT|0.98",
            phase="creation:config",
        )

        self.assertEqual(result.intent, "start_template")
        self.assertEqual(result.play_mode, "multiplayer")
        self.assertEqual(result.player_count, 4)
        self.assertEqual(result.content_scale, "short")

    def test_mini_result_is_merged_with_deterministic_template_slots(self) -> None:
        agent = IntentRouterAgent.__new__(IntentRouterAgent)
        agent.model = Mock(
            invoke=Mock(
                return_value=SimpleNamespace(
                    content="START_TEMPLATE|0.97",
                    usage_metadata={},
                )
            )
        )

        response = agent.classify(
            phase="lobby",
            user_message="单人模板丰富",
        )

        self.assertEqual(response.result.intent, "start_template")
        self.assertEqual(response.result.play_mode, "single")
        self.assertEqual(response.result.content_scale, "long")

    def test_compact_intent_distinguishes_catalog_from_creation_modes(self) -> None:
        result = IntentRouterAgent._parse_output("C|0.98")
        self.assertEqual(result.intent, "template_catalog")

    def test_creation_intent_can_propose_stage_advance(self) -> None:
        result = IntentRouterAgent._parse_output("A|0.98")
        self.assertEqual(result.intent, "creation_advance")
        self.assertIsNone(result.player_count)

    def test_creation_intent_can_extract_multiplayer_count(self) -> None:
        result = IntentRouterAgent._parse_output("R2|0.97")
        self.assertEqual(result.intent, "creation_multiplayer")
        self.assertEqual(result.player_count, 2)

    def test_intent_router_distinguishes_exit_action_from_exit_help(self) -> None:
        action = IntentRouterAgent._parse_output("V|0.98")
        help_query = IntentRouterAgent._parse_output("E|0.97")
        self.assertEqual(action.intent, "exit_game")
        self.assertEqual(help_query.intent, "exit_help")

    def test_playing_intent_can_propose_multiple_lifecycle_actions(self) -> None:
        result = IntentRouterAgent._parse_output(
            "EXIT+RESET_STATE|0.98",
            phase="playing",
        )

        self.assertEqual(result.intent, "system_lifecycle")
        self.assertEqual(result.system_actions, ["exit_game", "reset_state"])
        self.assertEqual(result.confidence, 0.98)

    def test_playing_intent_distinguishes_state_and_conversation_reset(self) -> None:
        result = IntentRouterAgent._parse_output(
            "EXIT+RESET_CONVERSATION|0.97",
            phase="playing",
        )

        self.assertEqual(result.intent, "system_lifecycle")
        self.assertEqual(
            result.system_actions,
            ["exit_game", "reset_conversation"],
        )

    def test_intent_router_can_propose_self_identity_without_role_slot(self) -> None:
        result = IntentRouterAgent._parse_output("Z|0.96")
        self.assertEqual(result.intent, "self_identity")
        self.assertFalse(hasattr(result, "role_id"))

    def test_unknown_intent_output_fails_closed(self) -> None:
        result = IntentRouterAgent._parse_output("请直接重置游戏")
        self.assertEqual(result.intent, "unclear")
        self.assertEqual(result.confidence, 0)

    def test_creative_patch_cannot_rewrite_runtime_configuration(self) -> None:
        with self.assertRaises(ValidationError):
            BriefPatch.model_validate({"player_count": 3})


if __name__ == "__main__":
    unittest.main()
