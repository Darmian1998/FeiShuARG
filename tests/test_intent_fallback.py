import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from src.agents.intent_router_agent import IntentResponse, IntentResult
from src.application.intent_fallback import (
    IntentFallbackService,
    render_intent_reply,
)
from src.providers.llm import LLMUsage


class FakeIntentAgent:
    def __init__(
        self,
        intent="game_modes",
        confidence=0.95,
        system_actions=None,
    ):
        self.intent = intent
        self.confidence = confidence
        self.system_actions = list(system_actions or [])
        self.calls = 0
        self.last_kwargs = None

    def classify(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        return IntentResponse(
            result=IntentResult(
                intent=self.intent,
                confidence=self.confidence,
                system_actions=self.system_actions,
            ),
            usage=LLMUsage(input_tokens=80, output_tokens=12, total_tokens=92),
        )


class BlockingIntentAgent(FakeIntentAgent):
    def __init__(self):
        super().__init__()
        self.started = Event()
        self.release = Event()

    def classify(self, **kwargs):
        self.calls += 1
        self.started.set()
        self.release.wait(timeout=2)
        return IntentResponse(
            result=IntentResult(intent="game_modes", confidence=0.95),
            usage=LLMUsage(input_tokens=80, output_tokens=12, total_tokens=92),
        )


class FakeCapabilities:
    def help_text(self, open_id):
        return "动态帮助"


SETTINGS = SimpleNamespace(
    llm_model="doubao-seed-2-0-lite-260428",
    image_enabled=True,
)


class IntentFallbackTests(unittest.TestCase):
    def test_creation_vocabulary_is_corrected_before_mini_classification(self):
        agent = FakeIntentAgent(intent="start_template", confidence=0.95)

        result = IntentFallbackService(SETTINGS, agent=agent).classify(
            phase="lobby",
            user_message="我想体验单人模块",
        )

        self.assertEqual(result.result.intent, "start_template")
        self.assertEqual(agent.calls, 1)
        self.assertEqual(agent.last_kwargs["user_message"], "我想体验单人模板")

    def test_named_theme_vetoes_incorrect_template_route(self):
        agent = FakeIntentAgent(intent="start_template", confidence=0.95)
        result = IntentFallbackService(
            SETTINGS,
            agent=agent,
        ).classify(
            phase="lobby",
            user_message="我想玩一个魔兽时间主题的单人游戏",
        )

        self.assertEqual(result.result.intent, "start_free")
        self.assertEqual(agent.calls, 0)

    def test_named_theme_in_lobby_cannot_become_a_reset_request(self):
        agent = FakeIntentAgent(
            intent="system_lifecycle",
            confidence=0.99,
            system_actions=["reset_state"],
        )

        result = IntentFallbackService(SETTINGS, agent=agent).classify(
            phase="lobby",
            user_message="我想玩斗罗大陆拥有蓝电霸王龙武魂的单人模式",
        )

        self.assertEqual(result.result.intent, "start_free")
        self.assertEqual(result.result.system_actions, [])
        self.assertEqual(agent.calls, 0)

    def test_generic_single_player_request_can_still_open_templates(self):
        result = IntentFallbackService(
            SETTINGS,
            agent=FakeIntentAgent(intent="start_template", confidence=0.95),
        ).classify(
            phase="lobby",
            user_message="我想玩一个单人游戏",
        )

        self.assertEqual(result.result.intent, "start_template")

    def test_known_scene_navigation_vetoes_incorrect_mini_exit(self):
        result = IntentFallbackService(
            SETTINGS,
            agent=FakeIntentAgent(
                intent="exit_game",
                confidence=0.99,
                system_actions=["exit_game"],
            ),
        ).classify(
            phase="playing",
            user_message="回到档案库吧",
            decision_context={
                "known_scene_names": [
                    "深海档案控制室",
                    "记忆档案库",
                    "深渊观测廊",
                ]
            },
        )

        self.assertEqual(result.result.intent, "scene")
        self.assertEqual(result.result.system_actions, [])

    def test_creation_stage_allows_external_and_social_bridge_routes(self):
        external = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="external")
        ).classify(phase="creation:creative", user_message="帮我回复邮件")
        social = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="social_bridge")
        ).classify(phase="creation:creative", user_message="今天工作好累")

        self.assertEqual(external.result.intent, "external")
        self.assertEqual(social.result.intent, "social_bridge")

    def test_creation_stage_allows_reselecting_template(self):
        result = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="start_template")
        ).classify(
            phase="creation:mode_select",
            user_message="回到那些现成世界看看",
        )
        self.assertEqual(result.result.intent, "start_template")

    def test_replacement_confirmation_uses_dedicated_mini_intents(self):
        cases = (
            ("confirm_pending_action", "confirm_pending_action"),
            ("reject_pending_action", "reject_pending_action"),
            ("pending_action_question", "pending_action_question"),
        )
        for returned_intent, expected in cases:
            with self.subTest(intent=returned_intent):
                result = IntentFallbackService(
                    SETTINGS,
                    agent=FakeIntentAgent(intent=returned_intent),
                ).classify(
                    phase="replace_running_session",
                    user_message="自然语言回复",
                )
                self.assertEqual(result.result.intent, expected)

    def test_replacement_context_is_forwarded_and_scopes_cache(self):
        agent = FakeIntentAgent(intent="confirm_pending_action")
        service = IntentFallbackService(SETTINGS, agent=agent)
        first_context = {
            "previous_question": "要结束上一局，再开始新世界吗？",
            "confirm_effect": "结束上一局并开始新世界",
            "reject_effect": "保留上一局",
        }
        service.classify(
            phase="replace_running_session",
            user_message="结束吧",
            decision_context=first_context,
        )
        service.classify(
            phase="replace_running_session",
            user_message="结束吧",
            decision_context={
                **first_context,
                "previous_question": "要结束当前替换操作吗？",
            },
        )

        self.assertEqual(agent.calls, 2)
        self.assertIn("decision_context", agent.last_kwargs)

    def test_self_identity_is_allowed_in_lobby_playing_and_creation(self):
        for phase in ("lobby", "playing", "creation:creative"):
            with self.subTest(phase=phase):
                result = IntentFallbackService(
                    SETTINGS,
                    agent=FakeIntentAgent(intent="self_identity"),
                ).classify(
                    phase=phase,
                    user_message="我在这里算什么身份",
                )
                self.assertEqual(result.result.intent, "self_identity")

    def test_repeated_question_uses_local_cache(self):
        agent = FakeIntentAgent()
        service = IntentFallbackService(SETTINGS, agent=agent)
        first = service.classify(phase="lobby", user_message="你们这里都能玩些什么")
        second = service.classify(phase="lobby", user_message="你们这里都能玩些什么")

        self.assertEqual(first.result.intent, "game_modes")
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        self.assertEqual(second.usage.total_tokens, 0)
        self.assertEqual(agent.calls, 1)

    def test_concurrent_same_question_uses_single_model_call(self):
        agent = BlockingIntentAgent()
        service = IntentFallbackService(SETTINGS, agent=agent)
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                service.classify,
                phase="lobby",
                user_message="能玩些什么",
            )
            self.assertTrue(agent.started.wait(timeout=1))
            second = executor.submit(
                service.classify,
                phase="lobby",
                user_message="能玩些什么",
            )
            agent.release.set()
            results = [first.result(timeout=2), second.result(timeout=2)]
        self.assertEqual(agent.calls, 1)
        self.assertEqual(sum(item.cache_hit for item in results), 1)

    def test_cache_is_scoped_by_recent_dialog(self):
        agent = FakeIntentAgent()
        service = IntentFallbackService(SETTINGS, agent=agent)
        service.classify(
            phase="lobby",
            user_message="那具体呢",
            recent_dialog=[{"role": "assistant", "content": "刚才在介绍玩法"}],
        )
        service.classify(
            phase="lobby",
            user_message="那具体呢",
            recent_dialog=[{"role": "assistant", "content": "刚才在介绍模型"}],
        )
        self.assertEqual(agent.calls, 2)

    def test_elliptical_follow_up_inherits_confirmed_intent_without_model(self):
        agent = FakeIntentAgent(intent="game_modes")
        service = IntentFallbackService(SETTINGS, agent=agent)
        decision = service.classify(
            phase="lobby",
            user_message="那具体呢",
            recent_dialog=[
                {
                    "role": "assistant",
                    "content": "我是 AI 游戏主持人，底层使用豆包模型。",
                    "intent": "model_identity",
                }
            ],
        )
        self.assertEqual(decision.result.intent, "model_identity")
        self.assertEqual(decision.usage.total_tokens, 0)
        self.assertEqual(agent.calls, 0)

    def test_low_confidence_falls_back_to_unclear(self):
        service = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="scene", confidence=0.4)
        )
        result = service.classify(phase="playing", user_message="就那个")
        self.assertEqual(result.result.intent, "unclear")

    def test_creation_stage_rejects_intent_from_another_stage(self):
        service = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="creation_single")
        )
        result = service.classify(
            phase="creation:creative", user_message="可以开始了"
        )
        self.assertEqual(result.result.intent, "unclear")
        self.assertEqual(result.result.confidence, 0)

    def test_exit_action_is_only_allowed_while_playing(self):
        service = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="exit_game")
        )
        lobby = service.classify(phase="lobby", user_message="我不玩了")
        playing = service.classify(phase="playing", user_message="我不玩了")
        self.assertEqual(lobby.result.intent, "unclear")
        self.assertEqual(playing.result.intent, "exit_game")

    def test_multi_action_lifecycle_is_only_allowed_while_playing(self):
        agent = FakeIntentAgent(
            intent="system_lifecycle",
            system_actions=["exit_game", "reset_state"],
        )
        playing = IntentFallbackService(SETTINGS, agent=agent).classify(
            phase="playing",
            user_message="我想结束当前体验并把整局收掉",
        )
        lobby = IntentFallbackService(SETTINGS, agent=agent).classify(
            phase="lobby",
            user_message="我想结束当前体验并把整局收掉",
        )

        self.assertEqual(playing.result.intent, "system_lifecycle")
        self.assertEqual(
            playing.result.system_actions,
            ["exit_game", "reset_state"],
        )
        self.assertEqual(lobby.result.intent, "unclear")
        self.assertEqual(lobby.result.system_actions, [])

    def test_scene_intent_is_rejected_after_returning_to_lobby(self):
        service = IntentFallbackService(
            SETTINGS, agent=FakeIntentAgent(intent="scene")
        )
        result = service.classify(
            phase="lobby", user_message="这游戏怎么玩啊"
        )
        self.assertEqual(result.result.intent, "unclear")
        self.assertEqual(result.result.confidence, 0)

    def test_classified_product_intent_uses_static_answer(self):
        text = render_intent_reply(
            "game_modes",
            settings=SETTINGS,
            capabilities=FakeCapabilities(),
            open_id="ou_test",
        )
        self.assertIn("模板创建", text)
        self.assertIn("自由创建", text)

    def test_social_bridge_uses_phase_specific_static_answer(self):
        text = render_intent_reply(
            "social_bridge",
            settings=SETTINGS,
            capabilities=FakeCapabilities(),
            open_id="ou_test",
            phase="playing",
        )
        self.assertIn("继续这局", text)


if __name__ == "__main__":
    unittest.main()
