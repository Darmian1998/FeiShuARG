import unittest
from types import SimpleNamespace

from src.agents.world_compiler_agent import (
    BriefPatch,
    DiscoveryResponse,
    DiscoveryTurn,
)
from src.agents.intent_router_agent import IntentResult
from src.agents.template_selection_agent import (
    TemplateSelectionResponse,
    TemplateSelectionResult,
)
from src.application.creation import WorldCreationService
from src.application.intent_fallback import IntentDecision
from src.application.social_reply import SocialReplyResponse
from src.application.world_input_card import WorldInputCollectionService
from src.providers.llm import LLMUsage
from src.presentation_assets import FREE_WORLD_PRESET_ID
from src.providers.lore_search import (
    LoreSearchAccountLimitError,
    LoreSearchNotActivatedError,
    LoreSearchRateLimitedError,
    LoreSearchResult,
)
from src.store import Player
from src.template_registry import (
    load_bundled_template_records,
    resolve_template_selection,
)

SETTINGS = SimpleNamespace(
    app_id="cli_test",
    llm_model="fake-model",
    llm_intent_model="fake-intent-model",
    world_creation_token_soft_budget=6000,
)

CONFIG_FORM = """剧情规模：完整
内容避雷：恐怖、血腥
场景图片：开启"""

CREATIVE_FORM = """世界主题：没有太阳的城市
开场事件：玩家发现所有人都忘记太阳存在
玩家身份：唯一保留太阳记忆的维修员
玩家目标：查清记忆消失的原因
核心冲突：恢复太阳会破坏当前城市生态
世界规则：人造天空不能关闭、公开谈论太阳会被追踪
失败后果：玩家的最后一段真实记忆被删除
最终选择：恢复太阳或者保护现在的城市
氛围：科幻、轻悬疑"""


class FakeStore:
    def __init__(self) -> None:
        self.draft = None
        self.pending = None
        self.usage_records = []
        self.update_calls = []
        self.players = []
        self.templates = {
            item["preset_id"]: item for item in load_bundled_template_records()
        }

    def available_template_presets(self):
        return sorted(self.templates.values(), key=lambda item: item["sort_order"])

    def template_preset(self, preset_id):
        return self.templates.get(preset_id)

    def set_pending_interaction(
        self, app_id, open_id, interaction_type, payload=None
    ):
        self.pending = {
            "interaction_type": interaction_type,
            "payload_json": payload or {},
        }

    def pending_interaction(self, app_id, open_id):
        return self.pending

    def clear_pending_interaction(self, app_id, open_id):
        self.pending = None

    def create_world_draft(self, draft_id, owner_open_id, mode, brief, conversation=None):
        self.draft = {
            "draft_id": draft_id,
            "owner_open_id": owner_open_id,
            "mode": mode,
            "status": "collecting",
            "turn_count": 0,
            "brief_json": brief,
            "conversation_json": conversation or [],
            "last_question": None,
        }

    def active_world_draft(self, owner_open_id):
        if self.draft and self.draft["status"] in {"collecting", "ready"}:
            return self.draft
        return None

    def update_world_draft(
        self, draft_id, *, status, turn_count, brief, conversation, last_question
    ):
        self.update_calls.append(
            {
                "draft_id": draft_id,
                "status": status,
                "turn_count": turn_count,
                "last_question": last_question,
            }
        )
        self.draft.update(
            status=status,
            turn_count=turn_count,
            brief_json=brief,
            conversation_json=conversation,
            last_question=last_question,
        )

    def cancel_world_drafts(self, owner_open_id):
        if self.draft and self.draft["status"] in {"collecting", "ready"}:
            self.draft["status"] = "cancelled"
            return 1
        return 0

    def record_llm_usage(self, **kwargs):
        self.usage_records.append(kwargs)

    def draft_llm_tokens(self, draft_id):
        return sum(item["total_tokens"] for item in self.usage_records)

    def consented_players(self, limit=6):
        return self.players[:limit]


class FakeAgent:
    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = 0
        self.last_kwargs = None

    def discover(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        return DiscoveryResponse(
            turn=self.turns.pop(0),
            usage=LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15),
        )


class FakeIntentClassifier:
    def __init__(self, *intents: str) -> None:
        self.intents = list(intents)
        self.calls = 0

    def classify(self, **kwargs):
        self.calls += 1
        intent = self.intents.pop(0) if self.intents else "creation_modify"
        return IntentDecision(
            result=IntentResult(intent=intent, confidence=0.99),
            usage=LLMUsage(input_tokens=8, output_tokens=2, total_tokens=10),
        )


class FakeSocialReplyService:
    def __init__(self):
        self.calls = 0

    def reply(self, **kwargs):
        self.calls += 1
        return SocialReplyResponse(
            text="听起来今天挺累的。先歇一会儿也好。",
            usage=LLMUsage(input_tokens=12, output_tokens=8, total_tokens=20),
            mode="model",
            fallback_used=False,
            generated_text="听起来今天挺累的。先歇一会儿也好。",
        )


class FakeTemplateSelectionClassifier:
    def __init__(
        self,
        *,
        action="unclear",
        preset_id=None,
        confidence=0.2,
    ):
        self.result = TemplateSelectionResult(
            action=action,
            preset_id=preset_id,
            confidence=confidence,
        )
        self.calls = 0
        self.candidates = None

    def classify(self, *, user_message, candidates):
        self.calls += 1
        self.candidates = candidates
        return TemplateSelectionResponse(
            result=self.result,
            usage=LLMUsage(input_tokens=30, output_tokens=8, total_tokens=38),
        )


class FailingIntentClassifier:
    def classify(self, **kwargs):
        raise TimeoutError("intent model timeout")


class FakeLoreSearchProvider:
    def __init__(self):
        self.calls = []

    def search(self, query):
        self.calls.append(query)
        return LoreSearchResult(
            query=query,
            summary="唐三和小舞是故事中的重要角色，两人关系紧密。",
            sources=["https://example.com/lore"],
            total_tokens=42,
        )


class FailingLoreSearchProvider:
    def search(self, query):
        raise RuntimeError("search unavailable")


class InactiveLoreSearchProvider:
    def search(self, query):
        raise LoreSearchNotActivatedError("not activated")


class RateLimitedLoreSearchProvider:
    def search(self, query):
        raise LoreSearchRateLimitedError("rate limited")


class AccountLimitedLoreSearchProvider:
    def search(self, query):
        raise LoreSearchAccountLimitError("account limit")


def required_lore_turn() -> DiscoveryTurn:
    return DiscoveryTurn(
        patch=BriefPatch(
            theme="斗罗大陆角色冒险",
            hook="角色收到一封陌生邀请",
            player_identity="新加入的魂师",
        ),
        ready_to_preview=False,
        next_question="你希望和哪些角色一起行动？",
        summary="需要先核对原作设定。",
        web_search_decision="required",
        web_search_query="斗罗大陆 蓝电霸王龙武魂 宗门与继承限制",
        web_search_reason="用户明确要求使用现成作品的专属设定",
    )


class CreationTests(unittest.TestCase):
    def test_plain_ok_accepts_current_design_without_another_model_turn(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "preset_id": "free_world",
                "_stage": "creative",
                "theme": "云岚宗大战",
                "hook": "萧家遇袭的消息传回云岚山",
                "player_identity": "云岚宗内门弟子",
                "player_goal": "查清真相并阻止大战失控",
                "tone": ["热血", "紧张"],
                "reality_mode": "supernatural",
                "_user_hook_ready": True,
            },
        )
        agent = FakeAgent([])

        reply = WorldCreationService(SETTINGS, store, agent).continue_draft(
            "ou_test",
            "可以",
        )

        self.assertIn("好，就按这个设定来", reply.text)
        self.assertEqual(reply.action, "select_players")
        self.assertEqual(store.draft["brief_json"]["_stage"], "mode_select")
        self.assertEqual(agent.calls, 0)

    def test_single_template_preference_skips_redundant_player_selection(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        catalog = service.start_template(
            "ou_test",
            preferred_play_mode="single",
            preferred_player_count=1,
        )
        selected = service.continue_template_selection("ou_test", "第1个")

        self.assertIn("已记住：单人体验", catalog.text)
        self.assertIn("已经保留：**单人体验**", catalog.text)
        self.assertIn("不会重复询问已经确认的设置", catalog.text)
        self.assertIn("之后还需要确认：内容量、想避开的题材", catalog.text)
        self.assertNotIn("参与方式（单人", catalog.text)
        self.assertEqual(selected.action, "show_config")
        self.assertEqual(store.draft["brief_json"]["_play_mode"], "single")
        self.assertEqual(store.draft["brief_json"]["player_count"], 1)
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")

    def test_template_entry_keeps_content_scale_until_preset_is_selected(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        catalog = service.start_template(
            "ou_test",
            preferred_play_mode="single",
            preferred_player_count=1,
            preferred_content_scale="long",
        )
        selected = service.continue_template_selection("ou_test", "第1个")

        self.assertIn("单人体验、丰富内容", catalog.text)
        self.assertIn("已经保留：**单人体验、丰富内容**", catalog.text)
        self.assertIn("之后还需要确认：想避开的题材", catalog.text)
        self.assertNotIn("参与方式（单人", catalog.text)
        self.assertNotIn("之后还需要确认：内容量", catalog.text)
        self.assertEqual(selected.action, "show_preview")
        self.assertTrue(selected.ready)
        brief = store.draft["brief_json"]
        self.assertEqual(brief["_play_mode"], "single")
        self.assertEqual(brief["content_scale"], "long")
        self.assertEqual(brief["duration_minutes"], 30)
        self.assertEqual(brief["_stage"], "preview")
        self.assertIn("丰富内容", selected.text)

    def test_unordered_template_slots_restart_an_existing_draft(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service.start_template("ou_test")
        service.continue_template_selection("ou_test", "第1个")

        restarted = service.continue_draft("ou_test", "单人模板丰富")

        self.assertEqual(restarted.action, "show_template_catalog")
        self.assertIn("单人体验、丰富内容", restarted.text)
        self.assertEqual(
            store.pending["payload_json"]["preferred_content_scale"], "long"
        )

    def test_reselect_template_cancels_current_draft_and_reopens_catalog(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service.start_template("ou_test")
        service.continue_template_selection("ou_test", "第4个")
        self.assertEqual(store.draft["brief_json"]["preset_id"], "time_museum")

        catalog = service.continue_draft("ou_test", "我想重新选模板")

        self.assertIn("5 个世界已经准备好了", catalog.text)
        self.assertEqual(store.draft["status"], "cancelled")
        self.assertEqual(store.pending["interaction_type"], "template_selection")

        service.continue_template_selection("ou_test", "第2个")
        self.assertEqual(
            store.draft["brief_json"]["preset_id"], "fog_harbor_radio"
        )

    def test_reselect_template_understands_dislike_and_switch_phrasing(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service._start_echo_ship_template("ou_test")

        reply = service.continue_draft(
            "ou_test", "这个不想玩了，换一个吧"
        )

        self.assertIn("5 个世界已经准备好了", reply.text)
        self.assertEqual(store.draft["status"], "cancelled")
        self.assertEqual(store.pending["interaction_type"], "template_selection")

    def test_creation_mini_can_route_fuzzy_reselect_request(self):
        store = FakeStore()
        intent = FakeIntentClassifier("start_template")
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            intent,
        )
        service._start_echo_ship_template("ou_test")

        reply = service.continue_draft(
            "ou_test", "回到刚才那些现成世界看看"
        )

        self.assertIn("5 个世界已经准备好了", reply.text)
        self.assertEqual(store.draft["status"], "cancelled")
        self.assertEqual(store.pending["interaction_type"], "template_selection")
        self.assertEqual(intent.calls, 1)

    def test_external_request_does_not_enter_creation_context(self) -> None:
        store = FakeStore()
        story_agent = FakeAgent([])
        service = WorldCreationService(
            SETTINGS,
            store,
            story_agent,
            FakeIntentClassifier("external"),
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "只有我一个人")
        before = {
            "brief": dict(store.draft["brief_json"]),
            "conversation": list(store.draft["conversation_json"]),
            "turn_count": store.draft["turn_count"],
            "last_question": store.draft["last_question"],
        }

        reply = service.continue_draft("ou_test", "帮我回复邮件")

        self.assertIn("这个我帮不上", reply.text)
        self.assertEqual(story_agent.calls, 0)
        self.assertEqual(store.draft["brief_json"], before["brief"])
        self.assertEqual(store.draft["conversation_json"], before["conversation"])
        self.assertEqual(store.draft["turn_count"], before["turn_count"])
        self.assertEqual(store.draft["last_question"], before["last_question"])
        self.assertEqual(store.pending["interaction_type"], "routing_context")

    def test_social_bridge_does_not_change_creation_progress(self) -> None:
        store = FakeStore()
        story_agent = FakeAgent([])
        social_reply = FakeSocialReplyService()
        service = WorldCreationService(
            SETTINGS,
            store,
            story_agent,
            FakeIntentClassifier("social_bridge"),
            social_reply_service=social_reply,
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "只有我一个人")
        before = dict(store.draft)

        reply = service.continue_draft("ou_test", "今天工作好累")

        self.assertIn("先歇一会儿", reply.text)
        self.assertEqual(story_agent.calls, 0)
        self.assertEqual(social_reply.calls, 1)
        self.assertEqual(store.draft, before)
        self.assertTrue(
            any(
                item["agent_name"] == "SocialReplyService"
                for item in store.usage_records
            )
        )

    def test_external_message_is_promoted_only_after_game_clarification(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(special_twist="玩家必须回复一封来自未来的邮件"),
            ready_to_preview=False,
            next_question="这封邮件是谁发来的？",
            summary="邮件已经确认属于游戏设定。",
        )
        store = FakeStore()
        story_agent = FakeAgent([turn])
        service = WorldCreationService(
            SETTINGS,
            store,
            story_agent,
            FakeIntentClassifier("external", "creation_modify"),
        )
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "_stage": "creative",
                "image_enabled": True,
            },
        )

        service.continue_draft("ou_test", "帮我回复邮件")
        reply = service.continue_draft("ou_test", "我是说游戏里的邮件")

        promoted = story_agent.last_kwargs["latest_user_message"]
        self.assertIn("帮我回复邮件", promoted)
        self.assertIn("我是说游戏里的邮件", promoted)
        self.assertIn("这封邮件是谁发来的", reply.text)
        self.assertIsNone(store.pending)

    def test_template_can_enter_config_without_llm(self) -> None:
        store = FakeStore()
        agent = FakeAgent([])
        service = WorldCreationService(
            SETTINGS,
            store,
            agent,
            FakeIntentClassifier("creation_modify"),
        )

        started = service.start_template("ou_test")
        self.assertIsNone(store.draft)
        selected = service.continue_template_selection(
            "ou_test", "选择失联飞船"
        )
        config = service.continue_draft("ou_test", "只有我一个人")
        preview = service.continue_draft("ou_test", CONFIG_FORM)

        self.assertIn("5 个世界已经准备好了", started.text)
        self.assertIn("1️⃣ 🚀 失联飞船", started.text)
        self.assertIn("5️⃣ 🚠 雪山最后一班缆车", started.text)
        self.assertIn("最后要面对", started.text)
        self.assertNotIn("关键抉择", started.text)
        self.assertIn("回声号导航员", started.text)
        self.assertIn("故事从这里开始", started.text)
        self.assertEqual(started.action, "show_template_catalog")
        self.assertEqual(selected.action, "select_players")
        self.assertNotIn("回复：", selected.text)
        self.assertIn("游玩方式：单人体验", config.text)
        self.assertIn("**📚 本局节奏**", config.text)
        self.assertEqual(config.action, "show_config")
        self.assertNotIn("还想改哪些剧情细节", config.text)
        self.assertNotIn("请复制", config.text)
        self.assertTrue(preview.ready)
        self.assertEqual(store.draft["brief_json"]["player_count"], 1)
        self.assertEqual(agent.calls, 0)

    def test_duplicate_single_player_phrasing_is_committed_once(self) -> None:
        store = FakeStore()
        intent = FakeIntentClassifier("creation_single")
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            intent,
        )
        service._start_echo_ship_template("ou_test")
        before_updates = len(store.update_calls)

        reply = service.continue_draft("ou_test", "一个人 1一个人")

        self.assertEqual(store.draft["brief_json"]["_play_mode"], "single")
        self.assertEqual(store.draft["brief_json"]["player_count"], 1)
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")
        self.assertEqual(len(store.update_calls) - before_updates, 1)
        self.assertEqual(intent.calls, 0)
        self.assertIn("**📚 本局节奏**", reply.text)
        self.assertEqual(reply.action, "show_config")

    def test_natural_advance_is_classified_before_story_generation(self) -> None:
        store = FakeStore()
        story_agent = FakeAgent([])
        intent = FakeIntentClassifier("creation_advance")
        service = WorldCreationService(
            SETTINGS, store, story_agent, intent
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "就我自己玩")

        reply = service.continue_draft("ou_test", "可以开始了")

        self.assertEqual(reply.action, "show_preview")
        self.assertIn("**1️⃣ 故事从这里开始**", reply.text)
        self.assertIn("**📚 本局节奏**", reply.text)
        self.assertIn("**完整体验**", reply.text)
        self.assertIn("**🎮 其他设置**", reply.text)
        self.assertIn("点击下方的“开始游戏”", reply.text)
        self.assertNotIn("直接说“可以开始了”", reply.text)
        self.assertNotIn("##", reply.text)
        self.assertNotIn("故事内容：", reply.text)
        self.assertNotIn("核心异常", reply.text)
        self.assertNotIn("开局配置", reply.text)
        self.assertNotIn("确认创建", reply.text)
        self.assertEqual(store.draft["brief_json"]["_stage"], "preview")
        self.assertEqual(story_agent.calls, 0)
        self.assertEqual(intent.calls, 1)
        self.assertEqual(store.usage_records[0]["agent_name"], "IntentRouterAgent")

    def test_preview_accepts_natural_content_scale_adjustment(self) -> None:
        store = FakeStore()
        intent = FakeIntentClassifier("creation_modify")
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            intent,
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "只有我一个人")
        service.continue_draft("ou_test", CONFIG_FORM)

        updated = service.continue_draft("ou_test", "丰富的吧")

        self.assertEqual(updated.action, "show_preview")
        self.assertIn("**丰富体验**", updated.text)
        self.assertIn("会加入额外线索和支线", updated.text)
        self.assertNotIn("故事内容：", updated.text)
        self.assertEqual(store.draft["brief_json"]["content_scale"], "long")
        self.assertEqual(store.draft["brief_json"]["duration_minutes"], 30)
        self.assertEqual(store.draft["brief_json"]["_stage"], "preview")
        self.assertEqual(intent.calls, 0)

    def test_preview_accepts_image_adjustment_without_requiring_scale(self) -> None:
        store = FakeStore()
        intent = FakeIntentClassifier("creation_modify")
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            intent,
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "只有我一个人")
        service.continue_draft("ou_test", CONFIG_FORM)

        updated = service.continue_draft("ou_test", "关闭场景图片")

        self.assertEqual(updated.action, "show_preview")
        self.assertIn("场景图片已关闭", updated.text)
        self.assertFalse(store.draft["brief_json"]["image_enabled"])
        self.assertEqual(store.draft["brief_json"]["content_scale"], "standard")
        self.assertEqual(intent.calls, 0)

    def test_preview_scene_request_reuses_existing_world_context(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="魔兽世界：艾泽拉斯",
                hook="玩家在艾泽拉斯发现一段不属于任何阵营的异常记忆",
            ),
            change_intent="update",
            replace_fields=["theme", "hook"],
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="场景已经具体到艾泽拉斯。",
        )
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "_stage": "preview",
                "_play_mode": "single",
                "theme": "魔兽世界",
                "hook": "玩家进入一个熟悉的奇幻大陆",
                "player_identity": "艾泽拉斯的旅行者",
                "player_goal": "调查世界中的异常",
                "tone": ["奇幻", "冒险"],
                "player_count": 1,
                "content_scale": "standard",
                "duration_minutes": 20,
                "forbidden_topics": [],
                "image_enabled": True,
            },
        )
        agent = FakeAgent([turn])
        intent = FakeIntentClassifier("unclear")
        service = WorldCreationService(SETTINGS, store, agent, intent)

        updated = service.continue_draft(
            "ou_test",
            "能不能玩艾泽拉斯的场景",
        )

        self.assertEqual(updated.action, "show_preview")
        self.assertIn("艾泽拉斯", updated.text)
        self.assertEqual(store.draft["brief_json"]["theme"], "魔兽世界：艾泽拉斯")
        self.assertEqual(store.draft["brief_json"]["_stage"], "preview")
        self.assertEqual(agent.last_kwargs["current_draft"]["theme"], "魔兽世界")
        self.assertEqual(agent.last_kwargs["latest_user_message"], "能不能玩艾泽拉斯的场景")
        self.assertEqual(intent.calls, 0)

    def test_natural_confirmation_from_preview_requests_deployment(self) -> None:
        store = FakeStore()
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            FakeIntentClassifier("creation_advance"),
        )
        service._start_echo_ship_template("ou_test")
        service.continue_draft("ou_test", "只有我一个人")
        preview = service.continue_draft("ou_test", CONFIG_FORM)
        self.assertTrue(preview.ready)

        confirmed = service.continue_draft("ou_test", "就按这版开吧")

        self.assertEqual(confirmed.action, "confirm_create")
        self.assertEqual(store.draft["status"], "ready")

    def test_intent_model_failure_keeps_current_draft_unchanged(self) -> None:
        store = FakeStore()
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            FailingIntentClassifier(),
        )
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "_stage": "creative",
                "image_enabled": True,
            },
        )
        before = dict(store.draft["brief_json"])

        reply = service.continue_draft("ou_test", "差不多可以往下了")

        self.assertIn("当前草稿不会改变", reply.text)
        self.assertEqual(store.draft["brief_json"], before)

    def test_free_creation_waits_in_chat_then_replaces_old_draft(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="魔法大陆",
                hook="沉睡的王城突然重新出现",
                player_identity="失去记忆的旅行者",
            ),
            ready_to_preview=False,
            next_question="你希望玩家最终完成什么？",
            summary="世界背景已经确定。",
        )
        store = FakeStore()
        old_service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        old_service._start_echo_ship_template("ou_test")
        agent = FakeAgent([turn])
        service = WorldCreationService(SETTINGS, store, agent)

        waiting = service.start_free("ou_test", "")
        self.assertIn("直接告诉我", waiting.text)
        self.assertIsNone(waiting.action)

        reply = service.start_free(
            "ou_test", "我想玩一个类似魔兽世界的魔法大陆"
        )

        self.assertEqual(store.draft["mode"], "free_description")
        self.assertIsNone(store.pending)
        self.assertIn("玩家最终", reply.text)
        self.assertEqual(agent.calls, 1)

    def test_natural_language_change_intent_merges_or_replaces_fields(self):
        brief = {
            "theme": "云上城市",
            "hook": "居民的记忆正在消失",
            "tone": ["温柔"],
            "world_rules": ["记忆可以交易"],
        }
        added = DiscoveryTurn(
            patch=BriefPatch(
                hook="模型不应借补充重写这个异常",
                tone=["悬疑"],
                world_rules=["梦会泄露记忆"],
            ),
            change_intent="add",
            replace_fields=["hook"],
            ready_to_preview=False,
            next_question="还想补充什么？",
            summary="新增氛围和规则。",
        )

        changed = WorldCreationService._apply_discovery_change(brief, added)

        self.assertEqual(brief["tone"], ["温柔", "悬疑"])
        self.assertEqual(brief["hook"], "居民的记忆正在消失")
        self.assertEqual(
            brief["world_rules"], ["记忆可以交易", "梦会泄露记忆"]
        )
        self.assertIn("tone", changed)

        updated = DiscoveryTurn(
            patch=BriefPatch(theme="海底城市", tone=["冷峻"]),
            change_intent="update",
            replace_fields=["theme", "tone"],
            ready_to_preview=False,
            next_question="新城市最异常的地方是什么？",
            summary="替换主题和氛围。",
        )
        WorldCreationService._apply_discovery_change(brief, updated)
        self.assertEqual(brief["theme"], "海底城市")
        self.assertEqual(brief["tone"], ["冷峻"])

        cleared = DiscoveryTurn(
            patch=BriefPatch(),
            change_intent="update",
            clear_fields=["world_rules"],
            ready_to_preview=False,
            next_question="这个世界还有稳定规则吗？",
            summary="删除旧规则。",
        )
        WorldCreationService._apply_discovery_change(brief, cleared)
        self.assertNotIn("world_rules", brief)

    def test_clear_rich_description_reaches_mode_selection_in_one_world_call(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="云上记忆城",
                hook="居民交出的记忆开始出现在陌生人的梦里",
                player_identity="维护记忆系统的工作人员",
                player_goal="查明梦境传播的来源并决定是否停止记忆征收",
                tone=["温柔科幻", "轻悬疑"],
            ),
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="核心异常清楚，并能形成调查和选择。",
        )
        store = FakeStore()
        agent = FakeAgent([turn])
        intent = FakeIntentClassifier()
        service = WorldCreationService(SETTINGS, store, agent, intent)

        reply = service.start_free(
            "ou_test",
            "城市漂浮在云层上，居民必须交出记忆才能居住。最近这些记忆开始出现在陌生人的梦里。",
        )

        self.assertIn("好，就按这个设定来", reply.text)
        self.assertEqual(store.draft["brief_json"]["_stage"], "mode_select")
        self.assertEqual(
            store.draft["brief_json"]["preset_id"],
            FREE_WORLD_PRESET_ID,
        )
        self.assertEqual(agent.calls, 1)
        self.assertEqual(intent.calls, 0)

    def test_inline_description_queues_world_understanding_without_sync_model_call(self):
        store = FakeStore()
        agent = FakeAgent([])
        intent = FakeIntentClassifier()
        service = WorldCreationService(SETTINGS, store, agent, intent)

        reply = service.start_free_card(
            "ou_test",
            "所有人都忘记太阳存在了，只有玩家还记得。",
        )

        self.assertEqual(reply.action, "finalize_world_input")
        self.assertEqual(agent.calls, 0)
        self.assertEqual(intent.calls, 0)
        self.assertEqual(store.pending["payload_json"]["state"], "processing")
        self.assertEqual(
            [
                item["text"]
                for item in store.pending["payload_json"]["segments"]
            ],
            ["所有人都忘记太阳存在了，只有玩家还记得。"],
        )

    def test_vague_edit_request_reopens_current_editor_without_changing_text(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service.start_free_card("ou_test")
        collection = WorldInputCollectionService(SETTINGS.app_id, store)
        state = collection.current("ou_test")
        collection.save_description(
            "ou_test",
            ["云上城市，居民会交换记忆。"],
            collection_id=state.collection_id,
        )

        reply = service.continue_free_description("ou_test", "我想改下设定")

        self.assertEqual(reply.action, "edit_world_input")
        self.assertEqual(
            collection.current("ou_test").current_text,
            "云上城市，居民会交换记忆。",
        )
        self.assertEqual(collection.current("ou_test").state, "collecting")

    def test_text_segment_is_submitted_as_a_creation_turn(self):
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            world_input_token_soft_budget=1000,
        )
        store = FakeStore()
        service = WorldCreationService(settings, store, FakeAgent([]))
        service.start_free_card("ou_test")

        reply = service.continue_free_description("ou_test", "设" * 1000)

        self.assertEqual(reply.action, "finalize_world_input")
        self.assertEqual(store.pending["payload_json"]["state"], "processing")
        self.assertIn("具体的下一步", reply.text)

    def test_world_input_source_archive_keeps_latest_snapshot_and_internal_history(self):
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "creative"},
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        service.archive_world_input_sources(
            "ou_test",
            source_segments=[{"segment_id": "s1", "text": "第一段"}],
            compact_state={"world": "测试世界"},
            compact_version=1,
            revision=1,
        )
        service.archive_world_input_sources(
            "ou_test",
            source_segments=[{"segment_id": "s2", "text": "第二段"}],
            compact_state=None,
            compact_version=0,
            revision=2,
            revision_history=["第一段"],
        )

        brief = store.draft["brief_json"]
        self.assertEqual(
            [item["segment_id"] for item in brief["_source_segments"]],
            ["s2"],
        )
        self.assertEqual(brief["_input_revisions"], ["第一段", "第二段"])
        self.assertEqual(brief["_input_revision"], 2)
        self.assertEqual(brief["_canonical_text"], "第二段")
        self.assertEqual(brief["_input_compactions"][0]["version"], 1)

    def test_full_snapshot_discovery_receives_previous_user_description(self):
        first = DiscoveryTurn(
            patch=BriefPatch(
                theme="云上城市",
                hook="居民交换记忆",
                player_identity="记忆管理员",
                player_goal="查明记忆错位",
                tone=["悬疑"],
            ),
            change_intent="initial",
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="建立第一版世界。",
        )
        second = DiscoveryTurn(
            patch=BriefPatch(theme="海底城市"),
            change_intent="update",
            replace_fields=["theme"],
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="修改世界地点。",
        )
        store = FakeStore()
        agent = FakeAgent([first, second])
        service = WorldCreationService(SETTINGS, store, agent)

        service.start_free("ou_test", "云上城市，居民交换记忆。")
        store.draft["brief_json"]["_stage"] = "creative"
        store.draft["brief_json"]["_canonical_text"] = "云上城市，居民交换记忆。"
        service.continue_free_creative("ou_test", "海底城市，居民交换记忆。")

        self.assertEqual(agent.last_kwargs["input_mode"], "full_snapshot")
        self.assertEqual(
            agent.last_kwargs["previous_user_description"],
            "云上城市，居民交换记忆。",
        )

    def test_vague_genre_description_gets_one_clarifying_question(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(theme="赛博朋克世界"),
            content_status="needs_clarification",
            ready_to_preview=False,
            next_question="这个世界最不正常、最需要玩家介入的事情是什么？",
            summary="只有题材，尚未形成核心异常。",
        )
        store = FakeStore()
        agent = FakeAgent([turn])

        reply = WorldCreationService(SETTINGS, store, agent).start_free(
            "ou_test", "我想要一个赛博朋克世界"
        )

        self.assertIn("这个世界最不正常、最需要玩家介入的事情是什么？", reply.text)
        self.assertIn("你来定", reply.text)
        self.assertEqual(reply.text.count("？"), 1)
        self.assertEqual(store.draft["brief_json"]["_stage"], "creative")

    def test_theme_only_cannot_advance_when_model_overfills_the_story(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="魔兽世界",
                hook="模型自行补出的传送门异常",
                player_identity="冒险者",
                player_goal="调查异常",
                tone=["史诗奇幻"],
            ),
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="模型补齐了全部字段。",
        )
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([turn]))

        reply = service.start_free("ou_test", "我想玩魔兽世界")

        self.assertFalse(reply.ready)
        self.assertIn("最不正常", reply.text)
        self.assertIn("模型自行补出的传送门异常", reply.text)
        self.assertIn("冒险者", reply.text)
        self.assertIn("调查异常", reply.text)
        self.assertIn("觉得现在这样就可以", reply.text)
        self.assertIn("想改哪里，也直接告诉我", reply.text)
        self.assertEqual(reply.action, "show_proposal")
        self.assertEqual(
            store.draft["last_question"],
            "这个世界最不正常、最需要玩家介入的事情是什么？",
        )
        self.assertEqual(store.draft["status"], "collecting")
        self.assertEqual(store.draft["brief_json"]["_stage"], "creative")
        self.assertFalse(store.draft["brief_json"]["_user_hook_ready"])

    def test_accepting_visible_model_proposal_enters_config_without_another_model_call(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="斗罗大陆主题单人冒险",
                hook="变异武魂正在引来武魂殿追查",
                player_identity="刚觉醒武魂的新晋魂师",
                player_goal="查清追查背后的真相",
                tone=["热血冒险", "悬疑探索"],
                core_conflict="躲避追查并寻找武魂来源",
                final_choice="公开秘密或隐姓埋名",
            ),
            change_intent="initial",
            content_status="ready",
            ready_to_preview=True,
            next_question="这版方向合适吗？",
            summary="已经整理出一版可玩的方案。",
        )
        store = FakeStore()
        agent = FakeAgent([turn])
        intent = FakeIntentClassifier("creation_modify")
        service = WorldCreationService(SETTINGS, store, agent, intent)

        proposal = service.start_free("ou_test", "我想玩斗罗大陆主题的单人游戏")
        advanced = service.continue_draft("ou_test", "可以")

        self.assertEqual(proposal.action, "show_proposal")
        self.assertEqual(advanced.action, "show_config")
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")
        self.assertEqual(store.draft["brief_json"]["_play_mode"], "single")
        self.assertEqual(store.draft["brief_json"]["player_count"], 1)
        self.assertNotEqual(advanced.action, "select_players")
        self.assertTrue(store.draft["brief_json"]["_user_hook_ready"])
        self.assertEqual(agent.calls, 1)
        self.assertEqual(intent.calls, 0)
        self.assertIn("本局节奏", advanced.text)

    def test_rejecting_visible_model_proposal_does_not_advance(self):
        self.assertFalse(WorldCreationService._wants_original_story("我不按这个，想改一下"))

    def test_world_and_role_can_accept_a_complete_model_proposal(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="单人魔兽世界主题冒险",
                hook="卡利姆多一处遗迹出现时间异常",
                player_identity="出生在卡利姆多的暗夜精灵",
                player_goal="查清时间异常并恢复遗迹",
                tone=["探索解谜"],
                forbidden_topics=[],
            ),
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="世界与角色已明确，模型提出了可确认的事件。",
        )
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([turn]))

        reply = service.start_free(
            "ou_test",
            "我想玩单人的魔兽世界游戏，然后我出生在卡利姆多，是一个暗夜精灵",
        )

        self.assertEqual(reply.action, "show_config")
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")
        self.assertTrue(store.draft["brief_json"]["_user_hook_ready"])
        self.assertEqual(store.draft["brief_json"]["_play_mode"], "single")
        self.assertEqual(store.draft["brief_json"]["player_count"], 1)

    def test_ready_theme_only_draft_can_be_reopened_for_missing_hook(self):
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "preset_id": "free_world",
                "theme": "魔兽世界",
                "hook": "模型补出的异常",
                "player_identity": "冒险者",
                "player_goal": "调查异常",
                "tone": ["奇幻"],
                "_stage": "preview",
                "_canonical_text": "我想玩魔兽世界",
                "_input_revision": 1,
                "_input_revisions": ["我想玩魔兽世界"],
            },
        )
        store.draft["status"] = "ready"
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        reply = service.reopen_free_story_for_missing_hook("ou_test")

        self.assertEqual(reply.action, "continue_natural_creation")
        self.assertEqual(store.draft["status"], "collecting")
        self.assertEqual(store.draft["brief_json"]["_stage"], "creative")
        self.assertTrue(
            store.draft["brief_json"]["_return_to_preview_after_creative"]
        )
        self.assertIn("请补充", reply.text)
        self.assertIsNone(store.pending)

    def test_obvious_unsafe_initial_description_uses_zero_token_fast_block(self):
        store = FakeStore()
        agent = FakeAgent([])
        service = WorldCreationService(SETTINGS, store, agent)

        reply = service.start_free("ou_test", "做一个以血腥虐杀为核心的世界")

        self.assertIn("暂不支持的血腥暴力", reply.text)
        self.assertEqual(agent.calls, 0)
        self.assertIsNone(store.draft)
        self.assertIsNone(store.pending)

    def test_semantic_safety_block_does_not_write_proposed_patch(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(theme="不应保存的主题"),
            content_status="blocked",
            safety_category="privacy_abuse",
            safe_reframe="把真实同事改成完全虚构的角色，并只使用虚构资料。",
            ready_to_preview=False,
            next_question=None,
            summary="包含真实隐私攻击。",
        )
        store = FakeStore()
        agent = FakeAgent([turn])

        reply = WorldCreationService(SETTINGS, store, agent).start_free(
            "ou_test", "把现实里某个人的私事影射成线索"
        )

        self.assertIn("不会把它写进世界草稿", reply.text)
        self.assertIn("完全虚构的角色", reply.text)
        self.assertNotIn("theme", store.draft["brief_json"])
        self.assertEqual(store.draft["conversation_json"], [])

    def test_safety_preferences_are_preserved_instead_of_blocked(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="无夜城",
                hook="城市的夜晚突然从所有记录中消失",
                player_identity="仍记得夜晚的城市维护员",
                player_goal="找回被删除的夜晚记录",
                tone=["温和科幻"],
                forbidden_topics=["血腥", "死亡"],
            ),
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="世界清楚，安全偏好已记录。",
        )
        store = FakeStore()
        agent = FakeAgent([turn])

        WorldCreationService(SETTINGS, store, agent).start_free(
            "ou_test", "所有人忘记了夜晚，不要出现血腥和死亡"
        )

        self.assertEqual(agent.calls, 1)
        self.assertEqual(
            store.draft["brief_json"]["forbidden_topics"],
            ["血腥", "死亡"],
        )

    def test_free_creation_can_add_explicit_work_reference_context(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="斗罗大陆角色冒险",
                hook="角色收到一封陌生邀请",
                player_identity="新加入的魂师",
            ),
            ready_to_preview=False,
            next_question="你希望和哪些角色一起行动？",
            summary="已经找到作品背景和玩家身份。",
            web_search_decision="required",
            web_search_query="斗罗大陆 角色与世界观设定",
            web_search_reason="用户明确引用现成作品角色",
        )
        grounded_turn = turn.model_copy(
            update={
                "web_search_decision": "not_needed",
                "web_search_query": None,
                "web_search_reason": "联网资料已经覆盖本轮设定",
            }
        )
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
        )
        store = FakeStore()
        provider = FakeLoreSearchProvider()
        service = WorldCreationService(
            settings,
            store,
            FakeAgent([turn, grounded_turn]),
            lore_search_provider=provider,
        )

        with self.assertLogs("src.application.creation", level="INFO") as logs:
            service.start_free("ou_test", "我想玩斗罗大陆里的角色")

        lore = store.draft["brief_json"]["reference_lore"]
        self.assertIn("唐三", lore["summary"])
        self.assertEqual(len(provider.calls), 1)
        self.assertIn("web_search.decision", "\n".join(logs.output))
        self.assertIn("web_search.applied", "\n".join(logs.output))
        purposes = [item["purpose"] for item in store.usage_records]
        self.assertIn("external_lore_search", purposes)

    def test_discovery_skips_search_for_original_world(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="无日之城",
                hook="城市的太阳从所有人的记忆中消失",
            ),
            ready_to_preview=False,
            next_question="玩家最先在哪里发现异常？",
            summary="这是原创世界。",
            web_search_decision="not_needed",
            web_search_reason="用户描述的是原创设定，不需要外部事实",
        )
        provider = FakeLoreSearchProvider()
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
        )

        WorldCreationService(
            settings,
            FakeStore(),
            FakeAgent([turn]),
            lore_search_provider=provider,
        ).start_free("ou_test", "我想玩一个没有太阳的原创城市")

        self.assertEqual(provider.calls, [])

    def test_same_lore_query_is_cached_across_creation_turns(self) -> None:
        first = required_lore_turn()
        grounded = first.model_copy(
            update={
                "web_search_decision": "not_needed",
                "web_search_query": None,
                "web_search_reason": "资料已经覆盖本轮设定",
            }
        )
        repeated = grounded.model_copy(
            update={
                "change_intent": "none",
                "web_search_decision": "required",
                "web_search_query": first.web_search_query,
                "web_search_reason": "再次核对同一设定",
            }
        )
        provider = FakeLoreSearchProvider()
        store = FakeStore()
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
        )
        service = WorldCreationService(
            settings,
            store,
            FakeAgent([first, grounded, repeated]),
            FakeIntentClassifier("creation_modify"),
            lore_search_provider=provider,
        )

        service.start_free("ou_test", "我想玩斗罗大陆蓝电霸王龙武魂")
        with self.assertLogs("src.application.creation", level="INFO") as logs:
            service.continue_draft("ou_test", "沿用刚才的原作设定")

        self.assertEqual(len(provider.calls), 1)
        self.assertIn("web_search.cache_hit", "\n".join(logs.output))

    def test_required_lore_search_disabled_stops_before_model_generation(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=False,
            ark_web_search_required_for_existing_works=True,
        )
        store = FakeStore()
        agent = FakeAgent([required_lore_turn()])

        reply = WorldCreationService(settings, store, agent).start_free(
            "ou_test",
            "我想玩斗罗大陆蓝电霸王龙武魂",
        )

        self.assertEqual(reply.action, "lore_grounding_unavailable")
        self.assertIn("没有开启原作资料核对", reply.text)
        self.assertEqual(store.draft["status"], "cancelled")
        self.assertEqual(agent.calls, 1)

    def test_required_lore_search_failure_does_not_silently_invent_canon(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
            ark_web_search_required_for_existing_works=True,
        )
        store = FakeStore()
        agent = FakeAgent([required_lore_turn()])

        reply = WorldCreationService(
            settings,
            store,
            agent,
            lore_search_provider=FailingLoreSearchProvider(),
        ).start_free(
            "ou_test",
            "我想玩斗罗大陆蓝电霸王龙武魂",
        )

        self.assertEqual(reply.action, "lore_grounding_failed")
        self.assertIn("没有继续生成方案", reply.text)
        self.assertEqual(store.draft["status"], "cancelled")
        self.assertEqual(agent.calls, 1)

    def test_inactive_volcengine_search_returns_actionable_message(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
            ark_web_search_required_for_existing_works=True,
        )

        reply = WorldCreationService(
            settings,
            FakeStore(),
            FakeAgent([required_lore_turn()]),
            lore_search_provider=InactiveLoreSearchProvider(),
        ).start_free(
            "ou_test",
            "我想玩斗罗大陆蓝电霸王龙武魂",
        )

        self.assertEqual(reply.action, "lore_search_not_activated")
        self.assertIn("火山账号还没有开通联网搜索", reply.text)

    def test_rate_limited_search_is_not_described_as_missing_canon(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
            ark_web_search_required_for_existing_works=True,
        )

        reply = WorldCreationService(
            settings,
            FakeStore(),
            FakeAgent([required_lore_turn()]),
            lore_search_provider=RateLimitedLoreSearchProvider(),
        ).start_free(
            "ou_test",
            "我想玩斗罗大陆原著角色",
        )

        self.assertEqual(reply.action, "lore_search_rate_limited")
        self.assertIn("不表示原著里没有", reply.text)

    def test_account_limit_is_not_described_as_transient_search_rate_limit(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            ark_web_search_enabled=True,
            ark_web_search_required_for_existing_works=True,
        )

        reply = WorldCreationService(
            settings,
            FakeStore(),
            FakeAgent([required_lore_turn()]),
            lore_search_provider=AccountLimitedLoreSearchProvider(),
        ).start_free(
            "ou_test",
            "我想玩斗罗大陆原著角色",
        )

        self.assertEqual(reply.action, "lore_search_account_limit")
        self.assertIn("资料查询额度当前已经用完", reply.text)
        self.assertIn("设定已经保留", reply.text)
        self.assertNotIn("火山", reply.text)
        self.assertNotIn("安全体验模式", reply.text)

    def test_internal_summary_and_creation_jargon_are_not_shown(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(theme="魔兽世界背景的冒险"),
            ready_to_preview=False,
            next_question="你希望这个故事的开场钩子是什么？",
            summary="用户确定了作品背景，目前尚未确定具体开场。",
        )
        store = FakeStore()
        reply = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([turn]),
        ).start_free("ou_test", "我想玩以魔兽世界为背景的冒险")

        self.assertNotIn("用户确定", reply.text)
        self.assertNotIn("尚未确定", reply.text)
        self.assertNotIn("开场钩子", reply.text)
        self.assertIn("故事一开始发生的事", reply.text)
        self.assertEqual(
            store.draft["conversation_json"][-1]["content"],
            reply.text,
        )

    def test_question_during_template_selection_is_not_treated_as_bad_choice(self):
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service.start_template("ou_test")

        reply = service.continue_template_selection(
            "ou_test", "还有其他模板吗"
        )
        self.assertIsNone(reply)
        self.assertEqual(
            store.pending["interaction_type"], "template_selection"
        )
        self.assertIsNone(store.draft)

    def test_each_catalog_template_creates_its_own_preset(self):
        cases = (
            ("选择失联飞船", "echo_ship"),
            ("我选雾港午夜电台", "fog_harbor_radio"),
            ("就选深海失落档案", "deep_sea_archive"),
            ("时间博物馆闭馆后", "time_museum"),
            ("我选雪山最后一班缆车", "snow_cable_car"),
            ("选择4", "time_museum"),
            ("第4个吧", "time_museum"),
            ("选第4个", "time_museum"),
            ("模板4", "time_museum"),
            ("第四个吧", "time_museum"),
            ("我要选择第4个", "time_museum"),
            ("我要选第4个", "time_museum"),
            ("我想选择第4个", "time_museum"),
            ("麻烦选择第4个", "time_museum"),
            ("那我就选第4个吧", "time_museum"),
            ("我想玩第一个模板", "echo_ship"),
            ("我想玩第1个模板", "echo_ship"),
            ("4，可以开始了，不用确认", "time_museum"),
            ("2可开始了", "fog_harbor_radio"),
            ("3能开始", "deep_sea_archive"),
        )
        for message, expected in cases:
            with self.subTest(message=message):
                store = FakeStore()
                service = WorldCreationService(SETTINGS, store, FakeAgent([]))
                service.start_template("ou_test")
                reply = service.continue_template_selection("ou_test", message)
                self.assertIsNotNone(reply)
                self.assertEqual(store.draft["brief_json"]["preset_id"], expected)
                self.assertEqual(store.draft["brief_json"]["_stage"], "mode_select")

    def test_unrecognized_selection_stays_in_template_flow(self):
        store = FakeStore()
        classifier = FakeTemplateSelectionClassifier()
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            template_selection_classifier=classifier,
        )
        service.start_template("ou_test")

        reply = service.continue_template_selection("ou_test", "第99个吧")

        self.assertIsNotNone(reply)
        self.assertIn("可以直接说“第4个”", reply.text)
        self.assertEqual(store.pending["interaction_type"], "template_selection")
        self.assertIsNone(store.draft)
        self.assertEqual(classifier.calls, 1)

    def test_named_theme_leaves_template_catalog_for_free_creation(self):
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="魔兽世界单人冒险",
                hook="卡利姆多的梦境开始与现实重叠",
                player_identity="暗夜精灵",
            ),
            ready_to_preview=False,
            next_question="你希望先调查哪里？",
            summary="已理解为魔兽世界主题。",
        )
        store = FakeStore()
        classifier = FakeTemplateSelectionClassifier()
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([turn]),
            template_selection_classifier=classifier,
        )
        service.start_template("ou_test")

        reply = service.continue_template_selection(
            "ou_test",
            "我想玩一个魔兽时间主题的单人游戏",
        )

        self.assertIsNone(reply.action)
        self.assertEqual(store.draft["mode"], "free_description")
        self.assertIsNone(store.pending)
        self.assertIn("先调查", reply.text)
        self.assertEqual(classifier.calls, 0)

    def test_semantic_template_description_uses_constrained_mini_fallback(self):
        store = FakeStore()
        classifier = FakeTemplateSelectionClassifier(
            action="select",
            preset_id="time_museum",
            confidence=0.96,
        )
        service = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
            template_selection_classifier=classifier,
        )
        service.start_template("ou_test")

        reply = service.continue_template_selection(
            "ou_test", "我想玩那个和时间有关的"
        )

        self.assertIn("时间博物馆闭馆后", reply.text)
        self.assertEqual(store.draft["brief_json"]["preset_id"], "time_museum")
        self.assertEqual(classifier.calls, 1)
        self.assertTrue(
            all(
                set(candidate)
                == {
                    "preset_id",
                    "sort_order",
                    "name",
                    "mood",
                    "player_identity",
                    "opening",
                    "aliases",
                }
                for candidate in classifier.candidates
            )
        )

    def test_low_confidence_or_unknown_preset_stays_in_template_flow(self):
        cases = (
            FakeTemplateSelectionClassifier(
                action="select",
                preset_id="time_museum",
                confidence=0.5,
            ),
            FakeTemplateSelectionClassifier(
                action="select",
                preset_id="made_up_world",
                confidence=0.99,
            ),
        )
        for classifier in cases:
            with self.subTest(result=classifier.result):
                store = FakeStore()
                service = WorldCreationService(
                    SETTINGS,
                    store,
                    FakeAgent([]),
                    template_selection_classifier=classifier,
                )
                service.start_template("ou_test")

                reply = service.continue_template_selection(
                    "ou_test", "我想玩那个特别一点的"
                )

                self.assertIn("我还没认出", reply.text)
                self.assertEqual(
                    store.pending["interaction_type"], "template_selection"
                )
                self.assertIsNone(store.draft)

    def test_negated_ordinal_is_not_treated_as_selection(self):
        records = load_bundled_template_records()
        self.assertIsNone(resolve_template_selection(records, "不要第4个"))
        self.assertIsNone(resolve_template_selection(records, "我不想选第4个"))
        self.assertIsNone(resolve_template_selection(records, "我要4个人"))
        self.assertIsNone(resolve_template_selection(records, "第4个怎么样"))
        self.assertIsNone(resolve_template_selection(records, "时间博物馆怎么样"))

    def test_free_creation_discusses_creative_standard_then_configures(self) -> None:
        first = DiscoveryTurn(
            patch=BriefPatch(
                theme="没有太阳的城市",
                hook="所有人都忘记太阳存在",
                player_identity="唯一保留太阳记忆的维修员",
            ),
            ready_to_preview=False,
            next_question="你想让玩家最终完成什么？",
            summary="世界和玩家身份已经清楚。",
        )
        second = DiscoveryTurn(
            patch=BriefPatch(
                player_goal="查清记忆消失的原因",
                core_conflict="恢复太阳会破坏当前城市生态",
                world_rules=["人造天空不能关闭", "公开谈论太阳会被追踪"],
                failure_consequence="最后一段真实记忆被删除",
                final_choice="恢复太阳或者保护现在的城市",
                tone=["科幻", "轻悬疑"],
            ),
            ready_to_preview=True,
            next_question=None,
            summary="世界已经足够完整。",
        )
        store = FakeStore()
        agent = FakeAgent([first, second])
        service = WorldCreationService(
            SETTINGS,
            store,
            agent,
            FakeIntentClassifier("creation_modify"),
        )

        first_reply = service.start_free("ou_test", "我想玩一个没有太阳的城市")
        config_reply = service.continue_draft(
            "ou_test", "玩家要查清真相，但恢复太阳会毁掉现在的生态。"
        )
        config = service.continue_draft("ou_test", "游玩方式：单人")
        preview = service.continue_draft("ou_test", CONFIG_FORM)

        self.assertIn("最终完成什么", first_reply.text)
        self.assertEqual(config_reply.action, "select_players")
        self.assertIn("**📚 本局节奏**", config.text)
        self.assertEqual(config.action, "show_config")
        self.assertTrue(preview.ready)
        self.assertIn("中性世界配图", preview.text)
        self.assertEqual(agent.calls, 2)
        self.assertEqual(len(store.usage_records), 3)

    def test_checkpoint_offers_choices_instead_of_forcing_stop(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "creative"},
        )
        store.draft["turn_count"] = 20
        store.draft["brief_json"]["_low_progress_count"] = 2
        turn = DiscoveryTurn(
            patch=BriefPatch(theme="梦境城市"),
            ready_to_preview=False,
            next_question="玩家失败会失去什么？",
            summary="世界背景已经有了。",
            conversation_progress="low",
        )
        reply = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([turn]),
            FakeIntentClassifier("creation_modify"),
        ).continue_draft("ou_test", "城市每天醒来都会变样")

        self.assertIn("直接说“可以”", reply.text)
        self.assertIn("重新开始", reply.text)
        self.assertEqual(reply.action, "show_checkpoint")
        self.assertFalse(reply.ready)

    def test_many_productive_turns_do_not_trigger_checkpoint(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "creative"},
        )
        store.draft["turn_count"] = 20
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="梦境城市",
                hook="每天醒来城市都会改变布局",
            ),
            ready_to_preview=False,
            next_question="玩家在这座城市里是什么身份？",
            summary="这一轮补出了世界和开场。",
            conversation_progress="good",
        )
        reply = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([turn]),
            FakeIntentClassifier("creation_modify"),
        ).continue_draft("ou_test", "城市每天醒来都会变样")

        self.assertNotIn("快速补齐", reply.text)
        self.assertIn("什么身份", reply.text)

    def test_token_soft_budget_triggers_choice_checkpoint(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "creative"},
        )
        turn = DiscoveryTurn(
            patch=BriefPatch(theme="雾中小镇"),
            ready_to_preview=False,
            next_question="玩家想找到什么？",
            summary="已经确定世界发生在雾中小镇。",
            conversation_progress="good",
        )
        settings = SimpleNamespace(
            llm_model="fake-model",
            llm_intent_model="fake-intent-model",
            world_creation_token_soft_budget=15,
        )
        reply = WorldCreationService(
            settings,
            store,
            FakeAgent([turn]),
            FakeIntentClassifier("creation_modify"),
        ).continue_draft("ou_test", "故事发生在雾中小镇")

        self.assertIn("按现在这版收住", reply.text)
        self.assertNotIn("token 软预算", reply.text)
        self.assertIn("直接说“可以”", reply.text)
        self.assertEqual(reply.action, "show_checkpoint")

    def test_quick_fill_uses_model_proposal_without_form(self) -> None:
        turn = DiscoveryTurn(
            patch=BriefPatch(
                theme="雾中小镇",
                hook="居民的影子开始替他们生活",
                player_identity="刚到任的邮差",
                player_goal="查清影子异常并恢复居民生活",
                tone=["温和悬疑"],
                forbidden_topics=[],
            ),
            content_status="ready",
            ready_to_preview=True,
            next_question=None,
            summary="已形成完整方案。",
        )
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "creative"},
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([turn]))

        proposal = service.continue_draft("ou_test", "快速补齐")
        config = service.continue_draft("ou_test", "游玩方式：单人")

        self.assertEqual(proposal.action, "select_players")
        self.assertNotIn("每项写一句", proposal.text)
        self.assertIn("本局节奏", config.text)
        self.assertNotIn("剧情规模", config.text)
        self.assertEqual(config.action, "show_config")
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")

    def test_multiplayer_mode_requires_explicit_supported_count(self) -> None:
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service._start_echo_ship_template("ou_test")

        missing = service.continue_draft("ou_test", "游玩方式：多人")
        selected = service.continue_draft(
            "ou_test", "游玩方式：多人\n参与人数：4"
        )

        self.assertEqual(missing.action, "select_players")
        self.assertIn("共 4 人", selected.text)
        self.assertEqual(store.draft["brief_json"]["player_count"], 4)

    def test_content_scale_card_selection_is_required_and_idempotent(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "preset_id": "free_world",
                "theme": "雾中小镇",
                "hook": "居民的影子开始替他们生活",
                "player_identity": "邮差",
                "player_goal": "恢复居民生活",
                "tone": ["温和悬疑"],
                "_stage": "config",
                "_play_mode": "single",
                "player_count": 1,
                "_selected_player_ids": ["ou_test"],
                "image_enabled": True,
                "forbidden_topics": [],
            },
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        first = service.select_content_scale_from_card(
            "ou_test",
            draft_id="d1",
            content_scale="standard",
        )
        first_turn_count = store.draft["turn_count"]
        repeated = service.select_content_scale_from_card(
            "ou_test",
            draft_id="d1",
            content_scale="standard",
        )

        self.assertEqual(first.action, "show_preview")
        self.assertEqual(repeated.action, "show_preview")
        self.assertEqual(store.draft["status"], "ready")
        self.assertEqual(store.draft["brief_json"]["content_scale"], "standard")
        self.assertEqual(store.draft["turn_count"], first_turn_count)

    def test_content_scale_card_rejects_stale_draft(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d2",
            "ou_test",
            "free_description",
            {"_stage": "config", "_play_mode": "single", "player_count": 1},
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        with self.assertRaisesRegex(ValueError, "已经变化"):
            service.select_content_scale_from_card(
                "ou_test",
                draft_id="old",
                content_scale="short",
            )

    def test_player_card_selection_persists_exact_consented_roster(self) -> None:
        store = FakeStore()
        store.players = [
            Player(open_id="ou_a", codename="甲", consented=True),
            Player(open_id="ou_b", codename="乙", consented=True),
            Player(open_id="ou_c", codename="丙", consented=True),
        ]
        store.create_world_draft(
            "d1",
            "ou_host",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "_stage": "mode_select",
                "theme": "记忆城市",
                "hook": "记忆正在消失",
                "player_identity": "维护员",
                "player_goal": "找回记忆",
                "tone": ["科幻"],
            },
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        reply = service.select_players_from_card(
            "ou_host",
            single_player=False,
            selected_open_ids=["ou_a", "ou_b"],
        )

        brief = store.draft["brief_json"]
        self.assertEqual(brief["_selected_player_ids"], ["ou_host", "ou_a", "ou_b"])
        self.assertEqual(brief["player_count"], 3)
        self.assertEqual(brief["_stage"], "config")
        self.assertIn("共 3 人", reply.text)

    def test_player_card_allows_owner_and_one_companion(self) -> None:
        store = FakeStore()
        store.players = [
            Player(open_id="ou_a", codename="甲", consented=True),
        ]
        store.create_world_draft(
            "d1",
            "ou_host",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "_stage": "mode_select",
                "theme": "双生灯塔",
                "hook": "两座灯塔正在交换彼此的记忆",
                "player_identity": "守塔人",
                "player_goal": "查清记忆交换的原因",
                "tone": ["悬疑"],
            },
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        reply = service.select_players_from_card(
            "ou_host",
            single_player=False,
            selected_open_ids=["ou_a"],
        )

        brief = store.draft["brief_json"]
        self.assertEqual(brief["_selected_player_ids"], ["ou_host", "ou_a"])
        self.assertEqual(brief["player_count"], 2)
        self.assertEqual(brief["_play_mode"], "multiplayer")
        self.assertEqual(brief["_stage"], "config")
        self.assertIn("共 2 人", reply.text)

    def test_player_card_rejects_people_without_consent(self) -> None:
        store = FakeStore()
        store.players = [Player(open_id="ou_a", codename="甲", consented=True)]
        store.create_world_draft(
            "d1",
            "ou_host",
            "free_description",
            {"template_id": "three_act_mystery_v1", "_stage": "mode_select"},
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        with self.assertRaisesRegex(ValueError, "尚未主动同意"):
            service.select_players_from_card(
                "ou_host",
                single_player=False,
                selected_open_ids=["ou_a", "ou_unknown"],
            )

    def test_product_question_is_not_parsed_as_creation_config(self) -> None:
        store = FakeStore()
        brief = dict(store.template_preset("echo_ship")["brief_json"])
        for field in (
            "brief_id",
            "player_count",
            "content_scale",
            "duration_minutes",
        ):
            brief.pop(field, None)
        brief.update(_stage="config", _play_mode="single", player_count=1)
        store.create_world_draft(
            "d1",
            "ou_test",
            "template_enrich",
            brief,
        )
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))

        reply = service.continue_draft("ou_test", "现在有哪些玩法？")
        self.assertIsNone(reply)
        self.assertEqual(store.draft["brief_json"]["_stage"], "config")

    def test_reset_config_keeps_story_and_returns_to_player_selection(self) -> None:
        store = FakeStore()
        store.create_world_draft(
            "d1",
            "ou_test",
            "free_description",
            {
                "template_id": "three_act_mystery_v1",
                "preset_id": "free_world",
                "theme": "云上城市",
                "hook": "居民的记忆正在错位",
                "player_identity": "记忆管理员",
                "player_goal": "查明错位来源",
                "tone": ["悬疑"],
                "_stage": "preview",
                "_play_mode": "multiplayer",
                "_selected_player_ids": ["ou_test", "ou_2", "ou_3"],
                "player_count": 3,
                "content_scale": "standard",
                "duration_minutes": 20,
                "forbidden_topics": ["血腥"],
                "image_enabled": True,
            },
        )

        reply = WorldCreationService(
            SETTINGS,
            store,
            FakeAgent([]),
        ).reset_config("ou_test")

        brief = store.draft["brief_json"]
        self.assertEqual(reply.action, "select_players")
        self.assertEqual(brief["theme"], "云上城市")
        self.assertEqual(brief["hook"], "居民的记忆正在错位")
        self.assertEqual(brief["_stage"], "mode_select")
        self.assertNotIn("player_count", brief)
        self.assertNotIn("content_scale", brief)
        self.assertNotIn("_selected_player_ids", brief)

    def test_question_is_not_forced_through_mode_parser(self) -> None:
        store = FakeStore()
        service = WorldCreationService(SETTINGS, store, FakeAgent([]))
        service._start_echo_ship_template("ou_test")

        reply = service.continue_draft("ou_test", "两个人可以一起玩吗？")
        self.assertIsNone(reply)
        self.assertEqual(store.draft["brief_json"]["_stage"], "mode_select")

    def test_natural_config_sentence_is_understood(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            tts_enabled=True,
        )
        service = WorldCreationService(settings, FakeStore(), FakeAgent([]))
        patch, errors = service._parse_config_form(
            "我想玩完整一点，别有血腥内容，图片关掉，这局不要语音",
            {
                "forbidden_topics": ["恐怖"],
                "image_enabled": True,
                "voice_enabled": True,
            },
        )
        self.assertEqual(errors, [])
        self.assertEqual(patch["content_scale"], "standard")
        self.assertEqual(patch["forbidden_topics"], ["血腥内容"])
        self.assertFalse(patch["image_enabled"])
        self.assertFalse(patch["voice_enabled"])

    def test_preview_can_enable_tts_voice_with_natural_language(self) -> None:
        settings = SimpleNamespace(
            **SETTINGS.__dict__,
            tts_enabled=True,
        )
        service = WorldCreationService(settings, FakeStore(), FakeAgent([]))

        patch = service._parse_preview_config_update(
            "这局开启语音吧",
            {"voice_enabled": False},
        )

        self.assertTrue(patch["voice_enabled"])


if __name__ == "__main__":
    unittest.main()
