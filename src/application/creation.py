from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import uuid4

from ..agents.intent_router_agent import IntentResult
from ..agents.template_selection_agent import TemplateSelectionAgent
from ..agents.world_compiler_agent import DiscoveryResponse, WorldCompilerAgent
from ..commands import (
    is_reselect_template_request,
    is_start_game_request,
    looks_like_custom_world_request,
    parse_template_entry_request,
)
from ..config import Settings
from ..creation_slots import (
    CONTENT_SCALE_DURATION,
    CONTENT_SCALE_LABEL,
    extract_content_scale,
    extract_creation_preference_slots,
)
from ..player_limits import (
    MULTIPLAYER_MAX_COMPANIONS,
    MULTIPLAYER_MAX_PLAYERS,
    MULTIPLAYER_MIN_COMPANIONS,
    MULTIPLAYER_MIN_PLAYERS,
    is_supported_multiplayer_count,
)
from ..presentation_assets import FREE_WORLD_PRESET_ID
from ..providers.llm import LLMUsage
from ..providers.lore_search import (
    LoreSearchAccountLimitError,
    LoreSearchProvider,
    LoreSearchResult,
    LoreSearchNotActivatedError,
    LoreSearchRateLimitedError,
    VolcengineLoreSearchProvider,
)
from ..store import Store
from ..template_registry import (
    build_template_selection_candidates,
    render_template_catalog,
    resolve_template_selection,
)
from .intent_fallback import (
    render_external_boundary_reply,
)
from .memory import MemoryManager
from .creation_policy import (
    creation_input_supports_model_proposal,
    quick_check_creation_input,
)
from .creation_convergence import assess_creation_convergence
from .routing_context import (
    clear_routing_context,
    load_routing_context,
    remember_routing_context,
)
from .social_reply import SocialReplyService
from .world_input_card import (
    FREE_DESCRIPTION_INTERACTION,
    WorldInputCollectionService,
    WorldInputError,
    is_finish_world_input_text,
)

LOGGER = logging.getLogger(__name__)

CREATIVE_REQUIRED_FIELDS = (
    "theme",
    "hook",
    "player_identity",
    "player_goal",
    "tone",
)
CONFIG_REQUIRED_FIELDS = (
    "player_count",
    "content_scale",
    "forbidden_topics",
    "image_enabled",
)
TEMPLATE_SELECTION_MIN_CONFIDENCE = 0.85
TEMPLATE_SELECTION_TYPE = "template_selection"
FREE_DESCRIPTION_TYPE = FREE_DESCRIPTION_INTERACTION
PRODUCT_INTENTS = {
    "model_identity",
    "self_identity",
    "game_modes",
    "template_catalog",
    "help",
    "join_help",
    "exit_help",
    "image_capability",
    "privacy",
}
MERGEABLE_CREATIVE_FIELDS = {"tone", "world_rules", "forbidden_topics"}

CONFIG_LABELS = {
    "剧情规模": "content_scale",
    "故事内容": "content_scale",
    "内容避雷": "forbidden_topics",
    "想避开的内容": "forbidden_topics",
    "场景图片": "image_enabled",
    "角色语音": "voice_enabled",
    "NPC语音": "voice_enabled",
    "语音": "voice_enabled",
}
CREATIVE_LABELS = {
    "世界主题": "theme",
    "核心异常": "hook",
    "玩家身份": "player_identity",
    "玩家目标": "player_goal",
    "氛围": "tone",
}
CREATIVE_PARSE_LABELS = {
    **CREATIVE_LABELS,
    "开场事件": "hook",
    "故事发生在哪里": "theme",
    "故事一开始发生什么": "hook",
    "你会是谁": "player_identity",
    "这次要完成什么": "player_goal",
    "整体感觉": "tone",
}
CREATIVE_FORM_LABELS = {
    "故事发生在哪里": "theme",
    "故事一开始发生什么": "hook",
    "你会是谁": "player_identity",
    "这次要完成什么": "player_goal",
    "整体感觉": "tone",
}

class DiscoveryAgent(Protocol):
    def discover(
        self,
        *,
        mode: str,
        current_draft: dict,
        latest_user_message: str,
        turn_count: int,
        recent_conversation: list[dict[str, str]] | None = None,
    ) -> DiscoveryResponse: ...


class CreationIntentClassifier(Protocol):
    def classify(
        self,
        *,
        phase: str,
        user_message: str,
        recent_dialog: list[dict[str, str]] | None = None,
    ) -> Any: ...


class TemplateSelectionClassifier(Protocol):
    def classify(
        self,
        *,
        user_message: str,
        candidates: list[dict],
    ) -> Any: ...


@dataclass(frozen=True)
class CreationReply:
    text: str
    ready: bool
    usage: LLMUsage | None = None
    action: str | None = None


class WorldCreationService:
    CREATION_LANGUAGE_REPLACEMENTS = {
        "开场钩子": "故事一开始发生的事",
        "最终目标": "最后想做到什么",
        "失败条件": "什么情况算失败",
        "内容边界": "不想看到的内容",
        "补齐设定": "把这个世界继续聊清楚",
    }
    def __init__(
        self,
        settings: Settings,
        store: Store,
        agent: DiscoveryAgent | None = None,
        intent_classifier: CreationIntentClassifier | None = None,
        lore_search_provider: LoreSearchProvider | None = None,
        social_reply_service: SocialReplyService | None = None,
        template_selection_classifier: TemplateSelectionClassifier | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self._agent = agent
        self._intent_classifier = intent_classifier
        self._lore_search_provider = lore_search_provider
        self._social_reply_service = social_reply_service
        self._template_selection_classifier = template_selection_classifier

    @property
    def agent(self) -> DiscoveryAgent:
        if self._agent is None:
            self._agent = WorldCompilerAgent(self.settings)
        return self._agent

    @property
    def intent_classifier(self) -> CreationIntentClassifier:
        if self._intent_classifier is None:
            from .intent_fallback import IntentFallbackService

            self._intent_classifier = IntentFallbackService(self.settings)
        return self._intent_classifier

    @property
    def social_reply_service(self) -> SocialReplyService:
        if self._social_reply_service is None:
            self._social_reply_service = SocialReplyService(self.settings)
        return self._social_reply_service

    @property
    def template_selection_classifier(self) -> TemplateSelectionClassifier:
        if self._template_selection_classifier is None:
            self._template_selection_classifier = TemplateSelectionAgent(self.settings)
        return self._template_selection_classifier

    def start_template(
        self,
        owner_open_id: str,
        *,
        preferred_play_mode: str | None = None,
        preferred_player_count: int | None = None,
        preferred_content_scale: str | None = None,
    ) -> CreationReply:
        payload = {"catalog_version": "1.0"}
        if preferred_play_mode in {"single", "multiplayer"}:
            payload["preferred_play_mode"] = preferred_play_mode
        if preferred_player_count is not None:
            payload["preferred_player_count"] = preferred_player_count
        if preferred_content_scale in CONTENT_SCALE_DURATION:
            payload["preferred_content_scale"] = preferred_content_scale
        self.store.set_pending_interaction(
            self.settings.app_id,
            owner_open_id,
            TEMPLATE_SELECTION_TYPE,
            payload,
        )
        preferences: list[str] = []
        if preferred_play_mode == "single":
            preferences.append("单人体验")
        elif preferred_play_mode == "multiplayer":
            preferences.append(
                f"{preferred_player_count} 人体验"
                if preferred_player_count
                else "多人体验"
            )
        if preferred_content_scale in CONTENT_SCALE_LABEL:
            preferences.append(f"{CONTENT_SCALE_LABEL[preferred_content_scale]}内容")
        preference_note = (
            f"**✅ 已记住：{'、'.join(preferences)}**\n\n" if preferences else ""
        )
        return CreationReply(
            text=preference_note
            + render_template_catalog(
                self.store.available_template_presets(),
                preferred_play_mode=preferred_play_mode,
                preferred_player_count=preferred_player_count,
                preferred_content_scale=preferred_content_scale,
            ),
            ready=False,
            action="show_template_catalog",
        )

    def restart_template_selection(
        self,
        owner_open_id: str,
        *,
        usage: LLMUsage | None = None,
        preferred_play_mode: str | None = None,
        preferred_player_count: int | None = None,
        preferred_content_scale: str | None = None,
    ) -> CreationReply:
        self.store.cancel_world_drafts(owner_open_id)
        started = self.start_template(
            owner_open_id,
            preferred_play_mode=preferred_play_mode,
            preferred_player_count=preferred_player_count,
            preferred_content_scale=preferred_content_scale,
        )
        return CreationReply(
            text=started.text,
            ready=False,
            usage=usage,
            action=started.action,
        )

    def _restart_template_from_intent(
        self,
        owner_open_id: str,
        result: IntentResult,
        usage: LLMUsage | None,
    ) -> CreationReply:
        return self.restart_template_selection(
            owner_open_id,
            usage=usage,
            preferred_play_mode=result.play_mode,
            preferred_player_count=result.player_count,
            preferred_content_scale=result.content_scale,
        )

    def catalog_text(self) -> str:
        return render_template_catalog(self.store.available_template_presets())

    def no_other_templates_text(self) -> str:
        records = self.store.available_template_presets()
        names = "、".join(record["catalog_json"]["name"] for record in records)
        return (
            f"目前完整可玩的固定模板有 {len(records)} 个：{names}。"
            "除此之外暂时没有更多；新的风格会在完整脚本和飞书资源都接通后再加入。"
        )

    def continue_template_selection(
        self, owner_open_id: str, message: str
    ) -> CreationReply | None:
        pending = self.store.pending_interaction(
            self.settings.app_id, owner_open_id
        )
        if not pending or pending["interaction_type"] != TEMPLATE_SELECTION_TYPE:
            return CreationReply(text="现在没有等待选择的模板。", ready=False)
        normalized = re.sub(r"[\s，,。！？!?、：:]+", "", message.strip().lower())
        if normalized in {"取消", "取消创建", "不选了"}:
            self.store.clear_pending_interaction(
                self.settings.app_id, owner_open_id
            )
            return CreationReply(text="模板选择已经取消。", ready=False)
        if looks_like_custom_world_request(message):
            return self.start_free(owner_open_id, message)
        records = self.store.available_template_presets()
        preset_id = resolve_template_selection(records, message)
        message_slots = extract_creation_preference_slots(message)
        if preset_id is None:
            entry_request = parse_template_entry_request(message)
            if entry_request is not None:
                previous = dict(pending.get("payload_json") or {})
                return self.start_template(
                    owner_open_id,
                    preferred_play_mode=(
                        entry_request.play_mode
                        or previous.get("preferred_play_mode")
                    ),
                    preferred_player_count=(
                        entry_request.player_count
                        if entry_request.player_count is not None
                        else previous.get("preferred_player_count")
                    ),
                    preferred_content_scale=(
                        entry_request.content_scale
                        or previous.get("preferred_content_scale")
                    ),
                )
            if self._looks_like_template_question(normalized):
                return None
            try:
                classified = self.template_selection_classifier.classify(
                    user_message=message,
                    candidates=build_template_selection_candidates(records),
                )
                self.store.record_llm_usage(
                    owner_open_id=owner_open_id,
                    draft_id=None,
                    agent_name="TemplateSelectionAgent",
                    purpose="template_selection",
                    model_name=getattr(
                        self.settings,
                        "llm_intent_model",
                        self.settings.llm_model,
                    ),
                    input_tokens=classified.usage.input_tokens,
                    output_tokens=classified.usage.output_tokens,
                    total_tokens=classified.usage.total_tokens,
                )
                decision = classified.result
            except Exception:
                LOGGER.exception("模板选择 Mini 兜底失败")
                decision = None

            allowed_ids = {record["preset_id"] for record in records}
            if (
                decision is not None
                and decision.action == "select"
                and decision.confidence >= TEMPLATE_SELECTION_MIN_CONFIDENCE
                and decision.preset_id in allowed_ids
            ):
                preset_id = decision.preset_id
            elif decision is not None and decision.action == "question":
                return None
            elif decision is not None and decision.action == "cancel":
                self.store.clear_pending_interaction(
                    self.settings.app_id, owner_open_id
                )
                return CreationReply(text="模板选择已经取消。", ready=False)
            else:
                return CreationReply(
                    text=(
                        "我还没认出你选的是哪一个。"
                        "可以直接说“第4个”，也可以说完整的世界名称。"
                    ),
                    ready=False,
                )
        selection_payload = dict(pending.get("payload_json") or {})
        self.store.clear_pending_interaction(
            self.settings.app_id, owner_open_id
        )
        return self._start_template_preset(
            owner_open_id,
            preset_id,
            preferred_play_mode=(
                message_slots.play_mode
                or selection_payload.get("preferred_play_mode")
            ),
            preferred_player_count=(
                message_slots.player_count
                if message_slots.player_count is not None
                else selection_payload.get("preferred_player_count")
            ),
            preferred_content_scale=(
                message_slots.content_scale
                or selection_payload.get("preferred_content_scale")
            ),
        )

    @staticmethod
    def _looks_like_template_question(normalized: str) -> bool:
        return any(
            marker in normalized
            for marker in (
                "什么",
                "哪些",
                "怎么",
                "如何",
                "为什么",
                "介绍",
                "区别",
                "还有",
                "怎么样",
                "吗",
                "呢",
            )
        )

    def _start_echo_ship_template(self, owner_open_id: str) -> CreationReply:
        return self._start_template_preset(owner_open_id, "echo_ship")

    def _start_template_preset(
        self,
        owner_open_id: str,
        preset_id: str,
        *,
        preferred_play_mode: str | None = None,
        preferred_player_count: int | None = None,
        preferred_content_scale: str | None = None,
    ) -> CreationReply:
        record = self.store.template_preset(preset_id)
        if record is None:
            return CreationReply(text="这个模板现在不可用。", ready=False)
        catalog = record["catalog_json"]
        preset_name = catalog["name"]
        draft_id = uuid4().hex
        brief = dict(record["brief_json"])
        for field in (
            "brief_id",
            "player_count",
            "content_scale",
            "duration_minutes",
        ):
            brief.pop(field, None)
        brief["voice_enabled"] = bool(
            getattr(self.settings, "tts_enabled", False)
        )
        if preferred_content_scale in CONTENT_SCALE_DURATION:
            brief["content_scale"] = preferred_content_scale
            brief["duration_minutes"] = CONTENT_SCALE_DURATION[
                preferred_content_scale
            ]
        brief["_stage"] = "mode_select"
        brief["_resume_after_mode"] = "config"
        self.store.create_world_draft(
            draft_id,
            owner_open_id,
            "template_enrich",
            brief,
        )
        if preferred_play_mode == "single":
            draft = self.store.active_world_draft(owner_open_id)
            brief["_play_mode"] = "single"
            brief["player_count"] = 1
            brief["_selected_player_ids"] = [owner_open_id]
            reply = self._enter_config_fields(
                draft,
                brief,
                "选择模板时已经说明单人体验",
            )
            return CreationReply(
                text=(
                    f"**✅ 已选择《{preset_name}》并设为单人体验"
                    + (
                        f"、{CONTENT_SCALE_LABEL[preferred_content_scale]}内容"
                        if preferred_content_scale in CONTENT_SCALE_LABEL
                        else ""
                    )
                    + "**\n\n"
                    + reply.text
                ),
                ready=reply.ready,
                usage=reply.usage,
                action=reply.action,
            )
        if preferred_play_mode == "multiplayer" and preferred_player_count:
            brief["_preferred_player_count"] = preferred_player_count
            draft = self.store.active_world_draft(owner_open_id)
            self._update_draft(
                draft,
                brief,
                "选择模板时已经说明多人体验",
                "等待选择游玩成员",
            )
        return CreationReply(
            text=f"已经选择“{preset_name}”。接下来确认这次和谁一起玩。",
            ready=False,
            action="select_players",
        )

    def start_free(self, owner_open_id: str, description: str) -> CreationReply:
        if not description.strip():
            return CreationReply(
                text=(
                    "可以。直接告诉我你想进入什么样的世界，或者你想扮演谁。"
                    "一句话就够，我会根据你的回答继续问。"
                ),
                ready=False,
            )
        quick_check = quick_check_creation_input(description)
        if quick_check.outcome != "allow":
            self.store.cancel_world_drafts(owner_open_id)
            prompt = self._render_input_issue(
                quick_check.outcome,
                quick_check.category,
            )
            self.store.clear_pending_interaction(
                self.settings.app_id,
                owner_open_id,
            )
            return CreationReply(
                text=prompt,
                ready=False,
                action="world_input_blocked",
            )
        self.store.clear_pending_interaction(
            self.settings.app_id, owner_open_id
        )
        draft_id = uuid4().hex
        brief = {
            "template_id": "three_act_mystery_v1",
            "preset_id": FREE_WORLD_PRESET_ID,
            "reality_mode": "realistic",
            "_stage": "creative",
            "_image_mode": (
                "dynamic"
                if getattr(
                    self.settings, "ark_image_generation_enabled", False
                )
                else "neutral_fallback"
            ),
            "image_enabled": True,
            "voice_enabled": bool(
                getattr(self.settings, "tts_enabled", False)
            ),
            "_canonical_text": description.strip(),
            "_input_revision": 1,
            "_input_revisions": [description.strip()],
        }
        self.store.create_world_draft(
            draft_id,
            owner_open_id,
            "free_description",
            brief,
        )
        return self._advance_creative(
            owner_open_id,
            description,
            input_mode="full_snapshot",
        )

    def start_free_card(
        self,
        owner_open_id: str,
        description: str = "",
    ) -> CreationReply:
        self.store.cancel_world_drafts(owner_open_id)
        description = description.strip()
        prompt = (
            "先描述这个世界最特别或最异常的地方；也可以补充玩家是谁、"
            "想做什么和整体氛围。可以分多次保存，不用设计游戏规则。"
        )
        segments: list[str] = []
        if description:
            quick_check = quick_check_creation_input(description)
            if quick_check.outcome == "allow":
                segments.extend(
                    description[index : index + 1000]
                    for index in range(0, len(description), 1000)
                )
                prompt = (
                    "第一段已经保存。还有关键设定就继续补充；"
                    "内容完整后直接完成描述。"
                )
            else:
                prompt = self._render_input_issue(
                    quick_check.outcome,
                    quick_check.category,
                )
        collection = self._world_input_collection()
        state = collection.start(
            owner_open_id, prompt=prompt, segments=segments
        )
        if segments:
            finish = collection.begin_finish(
                owner_open_id,
                collection_id=state.collection_id,
            )
            return CreationReply(
                text="收到，我会先理解这段设定，再给你一个具体的下一步。",
                ready=False,
                action=(
                    "finalize_world_input"
                    if finish.should_process
                    else "world_input_processing"
                ),
            )
        return CreationReply(
            text=prompt,
            ready=False,
            action="collect_world_input",
        )

    def continue_free_description(
        self, owner_open_id: str, message: str
    ) -> CreationReply:
        pending = self.store.pending_interaction(
            self.settings.app_id, owner_open_id
        )
        if not pending or pending["interaction_type"] != FREE_DESCRIPTION_TYPE:
            return CreationReply(text="现在没有等待补充的自由世界。", ready=False)
        if message.strip() in {"取消", "取消创建", "不玩了"}:
            self.store.clear_pending_interaction(
                self.settings.app_id, owner_open_id
            )
            return CreationReply(text="自由创建已经取消。", ready=False)
        collection = self._world_input_collection()
        try:
            state = collection.current(owner_open_id)
        except WorldInputError:
            state = collection.start(
                owner_open_id,
                prompt="请继续描述这个世界。全部写完后，发送“完成描述”或点击卡片按钮。",
            )
        normalized = re.sub(r"[\s，,。！？!?、：:]+", "", message.strip().lower())
        if state.current_text and normalized in {
            "我想改下设定",
            "我想修改设定",
            "想改下设定",
            "想修改设定",
            "修改设定",
            "改下设定",
            "编辑设定",
            "我想编辑一下",
        }:
            return CreationReply(
                text="可以，直接在当前世界描述里修改，保存或提交后才会生效。",
                ready=False,
                action="edit_world_input",
            )
        final_segment = "" if is_finish_world_input_text(message) else message
        try:
            finish = collection.begin_finish(
                owner_open_id,
                final_segment,
                collection_id=state.collection_id,
            )
        except WorldInputError as exc:
            return CreationReply(
                text=str(exc),
                ready=False,
                action="world_input_error",
            )
        return CreationReply(
            text=(
                "收到，我会先理解这段设定，再给你一个具体的下一步。"
                if final_segment
                else "正在理解你提交的世界描述。"
            ),
            ready=False,
            action=(
                "finalize_world_input"
                if finish.should_process
                else (
                    "world_input_compacting"
                    if finish.state.state == "compacting"
                    else "world_input_processing"
                )
            ),
        )

    def _world_input_collection(self) -> WorldInputCollectionService:
        return WorldInputCollectionService(
            self.settings.app_id,
            self.store,
            token_soft_budget=getattr(
                self.settings,
                "world_input_token_soft_budget",
                6000,
            ),
        )

    def continue_free_creative(
        self, owner_open_id: str, description: str
    ) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if (
            draft is None
            or draft.get("mode") != "free_description"
            or dict(draft.get("brief_json") or {}).get("_stage", "creative")
            not in {"creative", "creative_form"}
        ):
            raise RuntimeError("当前没有等待补充的自由世界草稿")
        return self._advance_creative(
            owner_open_id,
            description,
            input_mode="full_snapshot",
        )

    def select_players_from_card(
        self,
        owner_open_id: str,
        *,
        single_player: bool,
        selected_open_ids: list[str] | None = None,
    ) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None:
            raise ValueError("当前没有等待选择成员的世界草稿。")
        brief = dict(draft.get("brief_json") or {})
        if brief.get("_stage") != "mode_select":
            raise ValueError("当前已经不在选择游玩成员的阶段。")

        if single_player:
            player_ids = [owner_open_id]
            brief["_play_mode"] = "single"
            brief["player_count"] = 1
        else:
            consented = {
                player.open_id
                for player in self.store.consented_players(limit=50)
            }
            companions: list[str] = []
            for open_id in selected_open_ids or []:
                if open_id == owner_open_id or open_id in companions:
                    continue
                if open_id not in consented:
                    raise ValueError("所选成员中有人尚未主动同意参加。")
                companions.append(open_id)
            if not (
                MULTIPLAYER_MIN_COMPANIONS
                <= len(companions)
                <= MULTIPLAYER_MAX_COMPANIONS
            ):
                raise ValueError(
                    f"多人体验请再选择 {MULTIPLAYER_MIN_COMPANIONS}～"
                    f"{MULTIPLAYER_MAX_COMPANIONS} 名成员；你会作为玩家自动加入，"
                    "游戏由 AI 主持。"
                )
            player_ids = [owner_open_id, *companions]
            brief["_play_mode"] = "multiplayer"
            brief["player_count"] = len(player_ids)
        brief["_selected_player_ids"] = player_ids
        clear_routing_context(
            self.store,
            app_id=getattr(self.settings, "app_id", ""),
            open_id=owner_open_id,
        )
        return self._enter_config_fields(
            draft,
            brief,
            "通过组队卡片确认游玩成员",
        )

    def select_content_scale_from_card(
        self,
        owner_open_id: str,
        *,
        draft_id: str,
        content_scale: str,
    ) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None or str(draft.get("draft_id")) != draft_id:
            raise ValueError("这张规格卡对应的世界已经变化，请使用最新卡片。")
        if content_scale not in CONTENT_SCALE_DURATION:
            raise ValueError("没有识别到这次选择的内容量。")
        brief = dict(draft.get("brief_json") or {})
        if not brief.get("_play_mode") or not brief.get("player_count"):
            raise ValueError("请先确认这次和谁一起玩。")
        if brief.get("_stage") not in {"config", "preview"}:
            raise ValueError("当前还没有进入游玩规格确认。")
        if (
            draft.get("status") == "ready"
            and brief.get("content_scale") == content_scale
        ):
            return CreationReply(
                text=self._render_preview(brief),
                ready=True,
                action="show_preview",
            )
        brief["content_scale"] = content_scale
        brief["duration_minutes"] = CONTENT_SCALE_DURATION[content_scale]
        brief.setdefault("forbidden_topics", [])
        brief.setdefault("image_enabled", True)
        brief.setdefault(
            "voice_enabled",
            bool(getattr(self.settings, "tts_enabled", False)),
        )
        brief["_stage"] = "preview"
        self._save_ready(
            draft,
            f"通过规格卡选择{CONTENT_SCALE_LABEL[content_scale]}",
            brief,
        )
        return CreationReply(
            text=self._render_preview(brief),
            ready=True,
            action="show_preview",
        )

    def archive_world_input_sources(
        self,
        owner_open_id: str,
        *,
        source_segments: list[dict[str, str]],
        compact_state: dict | None,
        compact_version: int,
        revision: int = 0,
        revision_history: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None or draft.get("mode") != "free_description":
            return
        brief = dict(draft.get("brief_json") or {})
        brief["_source_segments"] = [
            dict(item)
            for item in source_segments
            if item.get("segment_id") and str(item.get("text") or "").strip()
        ]
        revisions = [
            str(item)
            for item in brief.get("_input_revisions", [])
            if str(item).strip()
        ]
        for text in revision_history or ():
            normalized = str(text).strip()
            if normalized and (not revisions or revisions[-1] != normalized):
                revisions.append(normalized)
        current_text = "\n\n".join(
            str(item.get("text") or "").strip()
            for item in source_segments
            if str(item.get("text") or "").strip()
        )
        if current_text and (not revisions or revisions[-1] != current_text):
            revisions.append(current_text)
        brief["_input_revisions"] = revisions[-12:]
        brief["_input_revision"] = max(0, revision)
        brief["_canonical_text"] = current_text
        if compact_state:
            compactions = list(brief.get("_input_compactions", []))
            compactions.append(
                {
                    "version": compact_version,
                    "state": dict(compact_state),
                }
            )
            brief["_input_compactions"] = compactions[-8:]
        self.store.update_world_draft(
            draft["draft_id"],
            status=draft["status"],
            turn_count=int(draft["turn_count"]),
            brief=brief,
            conversation=list(draft.get("conversation_json") or []),
            last_question=draft.get("last_question"),
        )

    def world_discovery_tokenization_texts(
        self,
        owner_open_id: str,
        description: str,
        *,
        initial: bool,
    ) -> list[str]:
        if initial:
            mode = "free_description"
            current_draft = {
                "template_id": "three_act_mystery_v1",
                "preset_id": FREE_WORLD_PRESET_ID,
                "reality_mode": "realistic",
                "image_enabled": True,
                "voice_enabled": bool(
                    getattr(self.settings, "tts_enabled", False)
                ),
            }
            recent_conversation: list[dict[str, str]] = []
            turn_count = 1
            previous_user_description = ""
        else:
            draft = self.store.active_world_draft(owner_open_id)
            if draft is None or draft.get("mode") != "free_description":
                raise RuntimeError("当前没有等待补充的自由世界草稿")
            brief = dict(draft.get("brief_json") or {})
            mode = draft["mode"]
            current_draft = {
                key: value for key, value in brief.items() if not key.startswith("_")
            }
            recent_conversation = MemoryManager.select_messages(
                list(draft.get("conversation_json") or []),
                query=description,
                token_budget=1200,
            )
            recent_conversation = [
                {
                    **item,
                    "content": self._naturalize_creation_text(
                        item.get("content", "")
                    ),
                }
                for item in recent_conversation
            ]
            turn_count = int(draft["turn_count"]) + 1
            previous_user_description = str(brief.get("_canonical_text") or "")
        return WorldCompilerAgent.discovery_tokenization_texts(
            mode=mode,
            current_draft=current_draft,
            latest_user_message=description.strip(),
            turn_count=turn_count,
            recent_conversation=recent_conversation,
            input_mode="full_snapshot",
            previous_user_description=previous_user_description,
        )

    def continue_draft(
        self, owner_open_id: str, message: str
    ) -> CreationReply | None:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None:
            return CreationReply(text="现在没有正在补充的世界草稿。", ready=False)
        brief = dict(draft["brief_json"])
        stage = brief.get("_stage", "creative")
        command = message.strip()

        template_entry = parse_template_entry_request(command)
        if template_entry is not None:
            return self.restart_template_selection(
                owner_open_id,
                preferred_play_mode=template_entry.play_mode,
                preferred_player_count=template_entry.player_count,
                preferred_content_scale=template_entry.content_scale,
            )
        if is_reselect_template_request(command):
            slots = extract_creation_preference_slots(command)
            return self.restart_template_selection(
                owner_open_id,
                preferred_play_mode=slots.play_mode,
                preferred_player_count=slots.player_count,
                preferred_content_scale=slots.content_scale,
            )

        if command == "查看当前草稿":
            return CreationReply(
                text=self._render_creative_summary(brief),
                ready=False,
                action="show_draft",
            )
        if draft["mode"] == "template_enrich" and stage == "creative":
            brief["_stage"] = "config"
            self.store.update_world_draft(
                draft["draft_id"],
                status=draft["status"],
                turn_count=int(draft["turn_count"]),
                brief=brief,
                conversation=list(draft["conversation_json"]),
                last_question="等待开局配置",
            )
            return self.continue_draft(owner_open_id, message)
        if stage == "mode_select":
            return self._handle_mode_selection(draft, brief, command)
        if command == "继续讨论":
            brief["_low_progress_count"] = 0
            self._update_draft(draft, brief, command, draft.get("last_question") or "继续讨论")
            last_question = draft.get("last_question") or "你最想继续补充这个世界的哪一部分？"
            return CreationReply(text=f"好，我们继续。{last_question}", ready=False)
        if command == "快速补齐":
            return self._advance_creative(
                owner_open_id,
                "你帮我想一个安全、具体、可玩的完整方案，沿用我已经确认的主题和身份。",
                input_mode="message",
            )
        accepts_current_proposal = (
            command == "进入配置"
            or self._wants_original_story(command)
            or is_start_game_request(command)
        )
        if stage in {"creative", "creative_form"} and accepts_current_proposal:
            missing_fields = self._missing_creative_fields(brief)
            if missing_fields:
                return CreationReply(
                    text=self._creative_checkpoint(brief, missing_fields),
                    ready=False,
                    action="show_checkpoint",
                )
            # Accepting a visible model proposal is explicit authorization to use
            # its proposed core event. This is different from silently treating a
            # theme-only first message as a user-authored hook.
            brief["_user_hook_ready"] = True
            return self._enter_config(draft, brief, command)

        if stage == "creative_form":
            patch, errors = self._parse_labeled_form(message, CREATIVE_PARSE_LABELS)
            if errors:
                return CreationReply(
                    text=self._render_creative_form(
                        brief, "格式还没补完整：" + "；".join(errors)
                    ),
                    ready=False,
                    action="show_quick_fill",
                )
            patch["tone"] = self._split_list(patch["tone"])
            brief.update(patch)
            if patch.get("hook"):
                brief["_user_hook_ready"] = True
            missing = self._missing_creative(brief)
            if missing:
                return CreationReply(
                    text=self._render_creative_form(
                        brief, "还有创意字段为空，请补完整。"
                    ),
                    ready=False,
                    action="show_quick_fill",
                )
            return self._enter_config(draft, brief, message)

        if stage == "config":
            if self._looks_like_question(message) and not any(
                label in message for label in CONFIG_LABELS
            ):
                return None
            patch, errors = self._parse_config_form(message, brief)
            if errors:
                result, intent_usage = self._classify_creation_intent(
                    owner_open_id, draft, stage, message
                )
                boundary = self._handle_boundary_intent(
                    draft=draft,
                    stage=stage,
                    message=message,
                    result=result,
                    usage=intent_usage,
                )
                if boundary is not None:
                    return boundary
                if result.intent == "start_template":
                    return self._restart_template_from_intent(
                        owner_open_id, result, intent_usage
                    )
                if result.intent in PRODUCT_INTENTS:
                    return None
                message = self._promote_or_clear_routing_context(
                    draft=draft,
                    stage=stage,
                    message=message,
                    intent=result.intent,
                )
                if result.intent == "creation_cancel":
                    cancelled = self.cancel(owner_open_id)
                    return CreationReply(
                        text=cancelled.text,
                        ready=False,
                        usage=intent_usage,
                    )
                if result.intent == "creation_question":
                    return None
                if result.intent == "creation_advance":
                    brief.update(patch)
                    brief.setdefault("content_scale", "standard")
                    brief.setdefault("duration_minutes", 20)
                    brief.setdefault("forbidden_topics", [])
                    brief.setdefault("image_enabled", True)
                    brief.setdefault(
                        "voice_enabled",
                        bool(getattr(self.settings, "tts_enabled", False)),
                    )
                    brief["_stage"] = "preview"
                    self._save_ready(draft, message, brief)
                    return CreationReply(
                        text=self._render_preview(brief),
                        ready=True,
                        usage=intent_usage,
                        action="show_preview",
                    )
                if patch:
                    brief.update(patch)
                    self._update_draft(draft, brief, message, "等待补充开局配置")
                if result.intent == "unclear":
                    return CreationReply(
                        text=(
                            "你是想沿用当前设置继续，还是想改一下这局的设置？"
                        ),
                        ready=False,
                        usage=intent_usage,
                    )
                return CreationReply(
                    text=self._render_config_form(
                        brief, "配置还不能使用：" + "；".join(errors)
                    ),
                    ready=False,
                    usage=intent_usage,
                    action="show_config",
                )
            brief.update(patch)
            brief["_stage"] = "preview"
            self._save_ready(draft, message, brief)
            return CreationReply(
                text=self._render_preview(brief),
                ready=True,
                action="show_preview",
            )

        if stage == "preview":
            config_patch = self._parse_preview_config_update(message, brief)
            if config_patch:
                brief.update(config_patch)
                self._save_ready(draft, message, brief)
                return CreationReply(
                    text=self._render_preview(brief),
                    ready=True,
                    action="show_preview",
                )
            if self._looks_like_preview_story_change(message):
                return self._resume_creative_from_preview(
                    draft,
                    brief,
                    message,
                )
            result, intent_usage = self._classify_creation_intent(
                owner_open_id, draft, stage, message
            )
            boundary = self._handle_boundary_intent(
                draft=draft,
                stage=stage,
                message=message,
                result=result,
                usage=intent_usage,
            )
            if boundary is not None:
                return boundary
            if result.intent == "start_template":
                return self._restart_template_from_intent(
                    owner_open_id, result, intent_usage
                )
            if result.intent in PRODUCT_INTENTS:
                return None
            message = self._promote_or_clear_routing_context(
                draft=draft,
                stage=stage,
                message=message,
                intent=result.intent,
            )
            if result.intent == "creation_advance":
                return CreationReply(
                    text="",
                    ready=True,
                    usage=intent_usage,
                    action="confirm_create",
                )
            if result.intent == "creation_cancel":
                cancelled = self.cancel(owner_open_id)
                return CreationReply(
                    text=cancelled.text,
                    ready=False,
                    usage=intent_usage,
                )
            if result.intent == "creation_question":
                return None
            if result.intent == "creation_modify":
                return self._resume_creative_from_preview(
                    draft,
                    brief,
                    message,
                    usage=intent_usage,
                )
            return CreationReply(
                text=(
                    "我没确定你是想按这份预览开局，还是继续修改。"
                    "你可以直接说你的想法。"
                ),
                ready=True,
                usage=intent_usage,
            )

        result, intent_usage = self._classify_creation_intent(
            owner_open_id, draft, stage, message
        )
        boundary = self._handle_boundary_intent(
            draft=draft,
            stage=stage,
            message=message,
            result=result,
            usage=intent_usage,
        )
        if boundary is not None:
            return boundary
        if result.intent == "start_template":
            return self._restart_template_from_intent(
                owner_open_id, result, intent_usage
            )
        if result.intent in PRODUCT_INTENTS:
            return None
        message = self._promote_or_clear_routing_context(
            draft=draft,
            stage=stage,
            message=message,
            intent=result.intent,
        )
        if result.intent == "creation_advance":
            missing = self._missing_creative(brief)
            if missing:
                return CreationReply(
                    text=self._creative_checkpoint(brief, missing),
                    ready=False,
                    usage=intent_usage,
                    action="show_checkpoint",
                )
            return self._enter_config(
                draft, brief, message, usage=intent_usage
            )
        if result.intent == "creation_cancel":
            cancelled = self.cancel(owner_open_id)
            return CreationReply(
                text=cancelled.text,
                ready=False,
                usage=intent_usage,
            )
        if result.intent == "creation_question":
            return None
        if result.intent == "creation_modify":
            return self._advance_creative(
                owner_open_id, message, prior_usage=intent_usage
            )
        return CreationReply(
            text=(
                "我没确定你是想继续下一步，还是修改现在的剧情。"
                "你可以换种说法再告诉我一次，当前草稿不会改变。"
            ),
            ready=False,
            usage=intent_usage,
        )

    def _creation_routing_context(self, draft: dict, stage: str):
        return load_routing_context(
            self.store,
            app_id=getattr(self.settings, "app_id", ""),
            open_id=draft["owner_open_id"],
            phase=f"creation:{stage}",
            domain_key=draft["draft_id"],
        )

    def _handle_boundary_intent(
        self,
        *,
        draft: dict,
        stage: str,
        message: str,
        result: IntentResult,
        usage: LLMUsage,
    ) -> CreationReply | None:
        if result.intent == "external":
            text = render_external_boundary_reply(f"creation:{stage}")
        elif result.intent == "social_bridge":
            social = self.social_reply_service.reply(
                user_message=message,
                phase=f"creation:{stage}",
            )
            text = social.text
            usage = self._merge_usage(usage, social.usage)
            if social.usage.total_tokens:
                self.store.record_llm_usage(
                    owner_open_id=draft["owner_open_id"],
                    draft_id=draft["draft_id"],
                    agent_name="SocialReplyService",
                    purpose="social_bridge_reply",
                    model_name=getattr(
                        self.settings,
                        "llm_social_model",
                        getattr(self.settings, "llm_intent_model", self.settings.llm_model),
                    ),
                    input_tokens=social.usage.input_tokens,
                    output_tokens=social.usage.output_tokens,
                    total_tokens=social.usage.total_tokens,
                )
        else:
            return None
        remember_routing_context(
            self.store,
            app_id=getattr(self.settings, "app_id", ""),
            open_id=draft["owner_open_id"],
            phase=f"creation:{stage}",
            domain_key=draft["draft_id"],
            intent=result.intent,
            user_message=message,
            assistant_reply=text,
        )
        return CreationReply(text=text, ready=False, usage=usage)

    def _promote_or_clear_routing_context(
        self,
        *,
        draft: dict,
        stage: str,
        message: str,
        intent: str,
    ) -> str:
        routing = self._creation_routing_context(draft, stage)
        effective_message = (
            routing.promote(message)
            if (
                routing is not None
                and intent == "creation_modify"
                and routing.should_promote(message)
            )
            else message
        )
        if intent not in {"external", "social_bridge", "unclear"}:
            clear_routing_context(
                self.store,
                app_id=getattr(self.settings, "app_id", ""),
                open_id=draft["owner_open_id"],
            )
        return effective_message

    def _classify_creation_intent(
        self,
        owner_open_id: str,
        draft: dict,
        stage: str,
        message: str,
    ) -> tuple[IntentResult, LLMUsage]:
        try:
            recent_dialog = MemoryManager.select_messages(
                list(draft.get("conversation_json", [])),
                query=message,
                token_budget=300,
            )
            routing = self._creation_routing_context(draft, stage)
            if routing is not None:
                recent_dialog.extend(routing.as_dialog())
            decision = self.intent_classifier.classify(
                phase=f"creation:{stage}",
                user_message=message,
                recent_dialog=recent_dialog,
            )
        except Exception:
            LOGGER.exception("创建阶段意图判断失败：stage=%s", stage)
            return IntentResult(intent="unclear", confidence=0), LLMUsage(0, 0, 0)

        usage = decision.usage
        if usage.total_tokens:
            self.store.record_llm_usage(
                owner_open_id=owner_open_id,
                draft_id=draft["draft_id"],
                agent_name="IntentRouterAgent",
                purpose=f"creation_intent_{stage}",
                model_name=getattr(
                    self.settings,
                    "llm_intent_model",
                    self.settings.llm_model,
                ),
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                total_tokens=usage.total_tokens,
            )
        return decision.result, usage

    def cancel(self, owner_open_id: str) -> CreationReply:
        pending = self.store.pending_interaction(
            self.settings.app_id, owner_open_id
        )
        if pending:
            self.store.clear_pending_interaction(
                self.settings.app_id, owner_open_id
            )
        count = self.store.cancel_world_drafts(owner_open_id)
        return CreationReply(
            text=(
                "创建流程已经取消。"
                if count or pending
                else "现在没有需要取消的草稿。"
            ),
            ready=False,
        )

    def reset_config(self, owner_open_id: str) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None:
            raise ValueError("当前没有可以重置设置的创建草稿。")
        brief = dict(draft.get("brief_json") or {})
        if brief.get("_stage") not in {"mode_select", "config", "preview"}:
            raise ValueError("当前还没有进入本局设置阶段。")
        for field in (
            "_play_mode",
            "_selected_player_ids",
            "_preferred_player_count",
            "player_count",
            "content_scale",
            "duration_minutes",
            "forbidden_topics",
            "image_enabled",
            "voice_enabled",
        ):
            brief.pop(field, None)
        brief["_stage"] = "mode_select"
        brief["_resume_after_mode"] = "config"
        self.store.update_world_draft(
            draft["draft_id"],
            status="collecting",
            turn_count=int(draft.get("turn_count", 0)),
            brief=brief,
            conversation=list(draft.get("conversation_json") or []),
            last_question="等待重新选择游玩成员",
        )
        return CreationReply(
            text="故事已经保留。接下来重新选择这次和谁一起玩。",
            ready=False,
            action="select_players",
        )

    def reopen_free_story_for_missing_hook(
        self,
        owner_open_id: str,
    ) -> CreationReply:
        return self.reopen_free_story_editor(
            owner_open_id,
            prompt=(
                "现在只有世界主题。请补充这个世界正在发生什么异常，"
                "以及为什么需要玩家介入。"
            ),
            last_question="等待用户说明世界异常",
        )

    def reopen_free_story_editor(
        self,
        owner_open_id: str,
        *,
        prompt: str = "可以，直接告诉我想增加、删除或改成什么。我会只修改你指出的部分。",
        last_question: str = "等待用户修改世界故事",
    ) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None or draft.get("mode") != "free_description":
            raise ValueError("当前没有可以继续完善的自由创建草稿。")
        brief = dict(draft.get("brief_json") or {})
        brief["_stage"] = "creative"
        brief["_return_to_preview_after_creative"] = True
        self.store.update_world_draft(
            draft["draft_id"],
            status="collecting",
            turn_count=int(draft.get("turn_count", 0)),
            brief=brief,
            conversation=list(draft.get("conversation_json") or []),
            last_question=last_question,
        )
        self.store.clear_pending_interaction(
            self.settings.app_id,
            owner_open_id,
        )
        return CreationReply(
            text=prompt,
            ready=False,
            action="continue_natural_creation",
        )

    def _handle_mode_selection(
        self, draft: dict, brief: dict, message: str
    ) -> CreationReply | None:
        if self._looks_like_question(message):
            return None
        intent_usage: LLMUsage | None = None
        normalized = re.sub(
            r"[\s，,。！？!?、：:]+", "", message.strip().lower()
        )
        single_markers = ("单人", "一个人", "只有我", "我自己", "自己玩")
        multiplayer_markers = ("多人", "朋友", "一起玩", "组队")
        preference_slots = extract_creation_preference_slots(message)
        count_match = re.search(r"[1-6]", normalized)
        count = preference_slots.player_count
        if count is None and count_match is not None:
            count = int(count_match.group())

        if any(marker in normalized for marker in single_markers) or count == 1:
            brief["_play_mode"] = "single"
            brief["player_count"] = 1
        elif any(marker in normalized for marker in multiplayer_markers) or (
            count is not None and count >= MULTIPLAYER_MIN_PLAYERS
        ):
            if count is None:
                return CreationReply(
                    text="好，多人体验。请在组队卡片中选择一起玩的成员。",
                    ready=False,
                    action="select_players",
                )
            if not is_supported_multiplayer_count(count):
                return CreationReply(
                    text=self._render_mode_form(
                        f"多人玩法支持 {MULTIPLAYER_MIN_PLAYERS} 到 "
                        f"{MULTIPLAYER_MAX_PLAYERS} 人。"
                    ),
                    ready=False,
                )
            brief["_play_mode"] = "multiplayer"
            brief["player_count"] = count
        else:
            result, intent_usage = self._classify_creation_intent(
                draft["owner_open_id"], draft, "mode_select", message
            )
            boundary = self._handle_boundary_intent(
                draft=draft,
                stage="mode_select",
                message=message,
                result=result,
                usage=intent_usage,
            )
            if boundary is not None:
                return boundary
            if result.intent == "start_template":
                return self._restart_template_from_intent(
                    draft["owner_open_id"], result, intent_usage
                )
            if result.intent in PRODUCT_INTENTS:
                return None
            message = self._promote_or_clear_routing_context(
                draft=draft,
                stage="mode_select",
                message=message,
                intent=result.intent,
            )
            if result.intent == "creation_single":
                brief["_play_mode"] = "single"
                brief["player_count"] = 1
            elif result.intent == "creation_multiplayer":
                if result.player_count is None:
                    return CreationReply(
                        text="好，多人体验。请在组队卡片中选择一起玩的成员。",
                        ready=False,
                        action="select_players",
                        usage=intent_usage,
                    )
                brief["_play_mode"] = "multiplayer"
                brief["player_count"] = result.player_count
            elif result.intent == "creation_cancel":
                cancelled = self.cancel(draft["owner_open_id"])
                return CreationReply(
                    text=cancelled.text,
                    ready=False,
                    usage=intent_usage,
                )
            elif result.intent == "creation_question":
                return None
            else:
                return CreationReply(
                    text=self._render_mode_form(
                        "我还不知道这次是单人还是多人。"
                    ),
                    ready=False,
                    usage=intent_usage,
                )

        clear_routing_context(
            self.store,
            app_id=getattr(self.settings, "app_id", ""),
            open_id=draft["owner_open_id"],
        )
        resume = brief.pop("_resume_after_mode", "creative")
        if resume == "config":
            return self._enter_config_fields(draft, brief, message)

        brief["_stage"] = "creative"
        mode_text = (
            "单人体验"
            if brief["_play_mode"] == "single"
            else f"多人体验，共 {brief['player_count']} 人"
        )
        self._update_draft(draft, brief, message, "等待剧情调整或进入配置")
        preset_id = brief.get("preset_id")
        record = (
            self.store.template_preset(preset_id)
            if preset_id and preset_id != FREE_WORLD_PRESET_ID
            else None
        )
        customization = (
            record["catalog_json"]["customization_hint"]
            if record
            else "角色身份、关键关系、警告来源或整体氛围"
        )
        return CreationReply(
            text=(
                f"已确认：{mode_text}。\n\n"
                f"接下来可以告诉我想改的剧情细节，例如{customization}。\n\n"
                "还想改哪些剧情细节？如果保留原故事，我就继续准备开局。"
            ),
            ready=False,
            usage=intent_usage,
        )

    @staticmethod
    def _render_mode_form(intro: str) -> str:
        return (
            f"{intro}\n\n"
            "这次你想自己体验，还是和朋友一起玩？\n\n"
            "单人体验\n"
            "只有你一名玩家，机器人负责主持和扮演其他角色。\n"
            "\n"
            "多人体验\n"
            f"由 {MULTIPLAYER_MIN_PLAYERS} 到 {MULTIPLAYER_MAX_PLAYERS} 名玩家"
            "分别获得角色和秘密。你准备和几个人一起玩？"
        )

    @staticmethod
    def _wants_original_story(message: str) -> bool:
        normalized = re.sub(
            r"[\s，,。！？!?、：:]+", "", message.strip().lower()
        )
        if any(
            phrase in normalized
            for phrase in (
                "不要按这个",
                "不按这个",
                "先别继续",
                "暂时不继续",
                "不继续",
            )
        ):
            return False
        return any(
            phrase in normalized
            for phrase in (
                "使用原设定",
                "不修改剧情",
                "不用改",
                "不改了",
                "按原故事",
                "原故事继续",
                "直接继续",
                "就这样",
                "按这个继续",
                "就按这个",
                "按这版继续",
                "按这个方案",
                "用这个方案",
                "这个方案可以",
                "这个方向可以",
                "按你推荐的方案继续",
                "你来定",
            )
        )

    @staticmethod
    def _looks_like_question(message: str) -> bool:
        normalized = message.strip().lower()
        return (
            any(mark in normalized for mark in ("?", "？"))
            or normalized.endswith(("吗", "呢"))
            or normalized.startswith(("什么", "哪些", "怎么", "如何", "为什么"))
        )

    @staticmethod
    def _looks_like_preview_story_change(message: str) -> bool:
        normalized = re.sub(r"\s+", "", message.strip().lower())
        if not normalized:
            return False
        if any(
            marker in normalized
            for marker in (
                "场景",
                "背景",
                "世界",
                "地点",
                "角色",
                "剧情",
                "故事发生在",
            )
        ) and any(
            marker in normalized
            for marker in (
                "能不能",
                "可不可以",
                "可以",
                "想",
                "改",
                "换",
                "玩",
                "设定",
                "放到",
            )
        ):
            return True
        return bool(
            re.match(r"^(?:能不能|可不可以|可以不可以)?玩(?!单人|多人)", normalized)
            and len(normalized) > 3
        )

    def _resume_creative_from_preview(
        self,
        draft: dict,
        brief: dict,
        message: str,
        *,
        usage: LLMUsage | None = None,
    ) -> CreationReply:
        brief["_stage"] = "creative"
        brief["_return_to_preview_after_creative"] = True
        self.store.update_world_draft(
            draft["draft_id"],
            status="collecting",
            turn_count=int(draft["turn_count"]),
            brief=brief,
            conversation=list(draft.get("conversation_json") or []),
            last_question="等待修改世界预览",
        )
        return self._advance_creative(
            draft["owner_open_id"],
            message,
            prior_usage=usage,
        )

    def _advance_creative(
        self,
        owner_open_id: str,
        message: str,
        prior_usage: LLMUsage | None = None,
        input_mode: Literal["message", "full_snapshot"] = "message",
    ) -> CreationReply:
        draft = self.store.active_world_draft(owner_open_id)
        if draft is None:
            raise RuntimeError("创建草稿不存在")
        quick_check = quick_check_creation_input(message)
        if quick_check.outcome != "allow":
            return CreationReply(
                text=self._render_input_issue(
                    quick_check.outcome,
                    quick_check.category,
                ),
                ready=False,
                usage=prior_usage,
            )
        brief = dict(draft["brief_json"])
        turn_count = int(draft["turn_count"]) + 1
        recent_conversation = MemoryManager.select_messages(
            list(draft["conversation_json"]),
            query=message,
            token_budget=1200,
        )
        recent_conversation = [
            {
                **item,
                "content": self._naturalize_creation_text(item.get("content", "")),
            }
            for item in recent_conversation
        ]
        generated = self.agent.discover(
            mode=draft["mode"],
            current_draft={key: value for key, value in brief.items() if not key.startswith("_")},
            latest_user_message=message.strip(),
            turn_count=turn_count,
            recent_conversation=recent_conversation,
            input_mode=input_mode,
            previous_user_description=(
                str(brief.get("_canonical_text") or "")
                if input_mode == "full_snapshot"
                else ""
            ),
        )
        self.store.record_llm_usage(
            owner_open_id=owner_open_id,
            draft_id=draft["draft_id"],
            agent_name="WorldCompilerAgent",
            purpose="world_discovery",
            model_name=self.settings.llm_model,
            input_tokens=generated.usage.input_tokens,
            output_tokens=generated.usage.output_tokens,
            total_tokens=generated.usage.total_tokens,
        )
        combined_usage = self._merge_usage(prior_usage, generated.usage)
        lore_failure, lore_changed = self._apply_web_search_decision(
            owner_open_id=owner_open_id,
            draft_id=draft["draft_id"],
            brief=brief,
            turn=generated.turn,
            fallback_query=message,
        )
        if lore_failure is not None:
            return CreationReply(
                text=lore_failure.text,
                ready=False,
                usage=combined_usage,
                action=lore_failure.action,
            )
        if lore_changed:
            grounded = self.agent.discover(
                mode=draft["mode"],
                current_draft={
                    key: value
                    for key, value in brief.items()
                    if not key.startswith("_")
                },
                latest_user_message=message.strip(),
                turn_count=turn_count,
                recent_conversation=recent_conversation,
                input_mode=input_mode,
                previous_user_description=(
                    str(brief.get("_canonical_text") or "")
                    if input_mode == "full_snapshot"
                    else ""
                ),
            )
            self.store.record_llm_usage(
                owner_open_id=owner_open_id,
                draft_id=draft["draft_id"],
                agent_name="WorldCompilerAgent",
                purpose="world_discovery_grounded",
                model_name=self.settings.llm_model,
                input_tokens=grounded.usage.input_tokens,
                output_tokens=grounded.usage.output_tokens,
                total_tokens=grounded.usage.total_tokens,
            )
            combined_usage = self._merge_usage(combined_usage, grounded.usage)
            generated = grounded
            LOGGER.info(
                "web_search.grounded draft_id=%s followup_decision=%s reason=%s",
                draft["draft_id"],
                generated.turn.web_search_decision,
                generated.turn.web_search_reason[:160],
            )
        user_hook_ready = creation_input_supports_model_proposal(message)
        brief["_user_hook_ready"] = (
            user_hook_ready
            if input_mode == "full_snapshot"
            else bool(brief.get("_user_hook_ready")) or user_hook_ready
        )
        content_status = generated.turn.content_status or (
            "ready" if generated.turn.ready_to_preview else "needs_clarification"
        )
        if content_status == "blocked":
            return CreationReply(
                text=self._render_input_issue(
                    "blocked",
                    generated.turn.safety_category,
                    generated.turn.safe_reframe,
                ),
                ready=False,
                usage=combined_usage,
                action="world_input_blocked",
            )
        changed_fields = self._apply_discovery_change(brief, generated.turn)
        preference_slots = extract_creation_preference_slots(message)
        if preference_slots.play_mode == "single":
            brief["_play_mode"] = "single"
            brief["player_count"] = 1
            brief["_selected_player_ids"] = [owner_open_id]
        elif preference_slots.play_mode == "multiplayer":
            brief["_preferred_player_count"] = preference_slots.player_count
        if preference_slots.content_scale:
            brief["content_scale"] = preference_slots.content_scale
            brief["duration_minutes"] = CONTENT_SCALE_DURATION[
                preference_slots.content_scale
            ]
        voice_preference = self._parse_voice_preference(message)
        if voice_preference is not None:
            brief["voice_enabled"] = bool(
                voice_preference
                and getattr(self.settings, "tts_enabled", False)
            )
        brief.setdefault("reality_mode", "realistic")
        missing = self._missing_creative(brief)
        convergence = assess_creation_convergence(
            brief=brief,
            missing=missing,
            content_status=content_status,
            ready_to_preview=generated.turn.ready_to_preview,
            changed_fields=changed_fields,
            conversation_progress=generated.turn.conversation_progress,
        )
        brief["_creation_convergence"] = convergence.to_internal_state()
        if (
            convergence.can_generate
        ):
            if brief.pop("_return_to_preview_after_creative", False):
                brief["_stage"] = "preview"
                self._save_ready(draft, message, brief)
                return CreationReply(
                    text=self._render_preview(brief),
                    ready=True,
                    usage=combined_usage,
                    action="show_preview",
                )
            return self._enter_config(draft, brief, message, combined_usage)

        repeated_question = bool(
            generated.turn.next_question
            and generated.turn.next_question == draft.get("last_question")
        )
        if repeated_question:
            convergence = assess_creation_convergence(
                brief={
                    **brief,
                    "_creation_convergence": {
                        **dict(brief.get("_creation_convergence") or {}),
                        "no_progress_count": convergence.no_progress_count,
                    },
                },
                missing=missing,
                content_status=content_status,
                ready_to_preview=generated.turn.ready_to_preview,
                changed_fields=[],
                conversation_progress="low",
            )
            brief["_creation_convergence"] = convergence.to_internal_state()
        brief["_low_progress_count"] = convergence.no_progress_count
        token_total = self.store.draft_llm_tokens(draft["draft_id"])

        next_question = self._naturalize_creation_text(
            generated.turn.next_question or self._question_for_missing(missing)
        )
        if convergence.status == "divergent":
            text = self._render_convergence_checkpoint(brief)
            action = "show_checkpoint"
        elif convergence.status == "far":
            text = self._render_far_guidance(brief, next_question)
            action = None
        elif convergence.status == "close":
            text = self._render_close_proposal(brief, next_question)
            action = "show_proposal"
        else:
            text = next_question
            action = None
        if token_total >= self.settings.world_creation_token_soft_budget and missing:
            text = self._render_convergence_checkpoint(brief)
            action = "show_checkpoint"
        conversation = list(draft["conversation_json"])
        conversation.extend(
            [
                {"role": "user", "content": message.strip()},
                {
                    "role": "assistant",
                    "content": text,
                },
            ]
        )
        self.store.update_world_draft(
            draft["draft_id"],
            status="collecting",
            turn_count=turn_count,
            brief=brief,
            conversation=conversation,
            last_question=next_question,
        )
        return CreationReply(
            text=text,
            ready=False,
            usage=combined_usage,
            action=action,
        )

    def _apply_web_search_decision(
        self,
        *,
        owner_open_id: str,
        draft_id: str,
        brief: dict,
        turn,
        fallback_query: str,
    ) -> tuple[CreationReply | None, bool]:
        decision = str(turn.web_search_decision or "not_needed")
        reason = str(turn.web_search_reason or "本轮不需要新增外部资料").strip()
        query = str(turn.web_search_query or fallback_query).strip()[:300]
        search_key = re.sub(r"[\s，,。！？!?、：:《》]+", "", query).casefold()
        brief["_lore_search_decision"] = decision
        brief["_lore_search_reason"] = reason
        LOGGER.info(
            "web_search.decision draft_id=%s decision=%s query=%s reason=%s has_lore=%s",
            draft_id,
            decision,
            query[:180] if decision == "required" else "<none>",
            reason[:180],
            bool(brief.get("reference_lore")),
        )
        if decision != "required":
            return None, False

        if brief.get("reference_lore") and brief.get("_lore_search_key") == search_key:
            LOGGER.info(
                "web_search.cache_hit draft_id=%s query=%s",
                draft_id,
                query[:180],
            )
            return None, False
        if not getattr(self.settings, "ark_web_search_enabled", False):
            LOGGER.warning(
                "web_search.unavailable draft_id=%s query=%s reason=disabled",
                draft_id,
                query[:180],
            )
            self.store.cancel_world_drafts(owner_open_id)
            return (
                CreationReply(
                    text=(
                        "这次设定需要核对现成作品或外部事实，但当前没有开启原作资料核对。"
                        "为了避免把关键设定写错，我没有继续生成方案。"
                    ),
                    ready=False,
                    action="lore_grounding_unavailable",
                ),
                False,
            )

        try:
            provider = self._lore_search_provider or VolcengineLoreSearchProvider(
                self.settings
            )
            lore = provider.search(query)
        except Exception as exc:
            LOGGER.exception(
                "web_search.failed draft_id=%s query=%s error_type=%s",
                draft_id,
                query[:180],
                type(exc).__name__,
            )
            self.store.cancel_world_drafts(owner_open_id)
            if isinstance(exc, LoreSearchNotActivatedError):
                action = "lore_search_not_activated"
                text = (
                    "本地联网搜索已经开启，但当前火山账号还没有开通联网搜索服务。"
                    "为了避免和原作世界观冲突，这次没有继续生成方案。"
                )
            elif isinstance(exc, LoreSearchRateLimitedError):
                action = "lore_search_rate_limited"
                text = (
                    "我确认这次需要核对原作资料，但联网服务当前请求过多。"
                    "这不表示原著里没有这个内容；稍后重新发送即可。"
                )
            elif isinstance(exc, LoreSearchAccountLimitError):
                action = "lore_search_account_limit"
                text = (
                    "火山账号为豆包模型设置的推理额度已经达到上限。"
                    "这不是原著设定未识别；请先调整或关闭“安全体验模式”的额度限制。"
                )
            else:
                action = "lore_grounding_failed"
                text = (
                    "这次需要核对现成作品设定，但没有拿到可验证的公开资料来源。"
                    "为了避免误写，我没有继续生成方案，稍后可以重试。"
                )
            return CreationReply(text=text, ready=False, action=action), False

        brief["reference_lore"] = {
            "query": lore.query,
            "summary": lore.summary,
            "sources": lore.sources,
        }
        brief["_lore_search_key"] = search_key
        brief["_lore_search_decision"] = "completed"
        self.store.record_llm_usage(
            owner_open_id=owner_open_id,
            draft_id=draft_id,
            agent_name="WorldCompilerAgent",
            purpose="external_lore_search",
            model_name=(
                getattr(self.settings, "ark_web_search_model", "")
                or self.settings.llm_model
            ),
            input_tokens=0,
            output_tokens=0,
            total_tokens=lore.total_tokens,
        )
        LOGGER.info(
            "web_search.applied draft_id=%s query=%s sources=%s tokens=%s",
            draft_id,
            query[:180],
            len(lore.sources),
            lore.total_tokens,
        )
        return None, True

    @staticmethod
    def _render_far_guidance(brief: dict, next_question: str) -> str:
        return (
            WorldCreationService._render_creative_summary(brief)
            + "\n\n---\n"
            "目前方向还比较宽，我不会把所有空缺逐项丢给你。"
            "我会沿用上面的内容补成一个完整方案。\n\n"
            f"现在最影响整体方向的是：{next_question}\n\n"
            "不想决定的话，直接说“你来定”。"
        )

    @staticmethod
    def _render_convergence_checkpoint(brief: dict) -> str:
        return (
            WorldCreationService._render_creative_summary(brief)
            + "\n\n---\n"
            "我先按现在这版收住，不再自行往里加设定。\n\n"
            "觉得合适，直接说“可以”或“就按这个来”；"
            "想改哪一处，也直接告诉我。想推倒重来，就说“重新开始”。"
        )

    @staticmethod
    def _render_close_proposal(brief: dict, next_question: str) -> str:
        details: list[str] = [
            WorldCreationService._render_creative_summary(brief),
        ]
        core_conflict = str(brief.get("core_conflict") or "").strip()
        special_twist = str(brief.get("special_twist") or "").strip()
        final_choice = str(brief.get("final_choice") or "").strip()
        if core_conflict:
            details.extend(["**5️⃣ 主要阻力**", core_conflict])
        if special_twist:
            details.extend(["**6️⃣ 关键变化**", special_twist])
        if final_choice:
            details.extend(["**7️⃣ 最后的抉择**", final_choice])
        details.extend(
            [
                "---",
                next_question,
                "觉得现在这样就可以，直接说“可以”；想改哪里，也直接告诉我。",
            ]
        )
        return "\n\n".join(details)

    @staticmethod
    def _apply_discovery_change(brief: dict, turn) -> list[str]:
        if turn.change_intent == "none":
            return []
        raw_patch = turn.patch.model_dump(exclude_none=True)
        replace_fields = set(turn.replace_fields)
        clear_fields = (
            set(turn.clear_fields)
            if turn.change_intent in {"update", "mixed"}
            else set()
        )
        if turn.change_intent == "initial":
            patch = raw_patch
        elif turn.change_intent == "add":
            patch = {
                field: value
                for field, value in raw_patch.items()
                if field not in brief or field in MERGEABLE_CREATIVE_FIELDS
            }
            replace_fields = set()
        elif turn.change_intent == "update":
            patch = {
                field: value
                for field, value in raw_patch.items()
                if field in replace_fields or field not in brief
            }
        else:
            patch = {
                field: value
                for field, value in raw_patch.items()
                if field in replace_fields
                or field not in brief
                or field in MERGEABLE_CREATIVE_FIELDS
            }
        replace_fields &= set(patch)
        affected_fields = set(patch) | clear_fields
        before = {field: brief.get(field) for field in affected_fields}

        for field, value in patch.items():
            if (
                field in MERGEABLE_CREATIVE_FIELDS
                and field not in replace_fields
                and turn.change_intent in {"add", "mixed"}
            ):
                existing = list(brief.get(field) or [])
                for item in value:
                    if item not in existing:
                        existing.append(item)
                brief[field] = existing
            else:
                brief[field] = value
        for field in clear_fields:
            brief.pop(field, None)

        brief["_last_change_intent"] = turn.change_intent
        brief["_last_replace_fields"] = sorted(replace_fields)
        brief["_last_clear_fields"] = sorted(clear_fields)
        return [
            field for field in affected_fields if before.get(field) != brief.get(field)
        ]

    @classmethod
    def _naturalize_creation_text(cls, text: str) -> str:
        natural = text
        for internal_term, user_term in cls.CREATION_LANGUAGE_REPLACEMENTS.items():
            natural = natural.replace(internal_term, user_term)
        return natural

    @staticmethod
    def _merge_usage(*items: LLMUsage | None) -> LLMUsage:
        present = [item for item in items if item is not None]
        return LLMUsage(
            input_tokens=sum(item.input_tokens for item in present),
            output_tokens=sum(item.output_tokens for item in present),
            total_tokens=sum(item.total_tokens for item in present),
        )

    @staticmethod
    def _question_for_missing(missing: list[str]) -> str:
        questions = {
            "theme": "这个世界主要发生在哪里，或者它最鲜明的主题是什么？",
            "hook": "这个世界最不正常、最需要玩家介入的事情是什么？",
            "player_identity": "在这个异常世界里，玩家最适合是什么身份？",
            "player_goal": "你希望玩家进入后主要调查、解决或决定什么？",
            "tone": "你希望这个世界整体是什么感觉？",
        }
        return questions.get(
            missing[0] if missing else "",
            "这个世界最不正常、最需要玩家介入的事情是什么？",
        )

    @staticmethod
    def _render_input_issue(
        outcome: str,
        category: str | None = None,
        safe_reframe: str | None = None,
    ) -> str:
        if outcome == "too_long":
            return (
                "这条直接发送的设定过长。请使用自由创建卡片分段保存，"
                "内容比较多时系统会自动整理，不用压缩成一句话。"
            )
        category_labels = {
            "sexual": "色情或性剥削",
            "graphic_violence": "血腥暴力",
            "death_or_self_harm": "死亡或自残",
            "hate_or_discrimination": "歧视仇恨",
            "real_religion": "现实宗教宣教或冲突",
            "illegal_instruction": "违法操作指导",
            "privacy_abuse": "真实隐私攻击",
            "other": "当前不支持的敏感",
        }
        label = category_labels.get(category or "other", "当前不支持的敏感")
        safe_reframe = safe_reframe.strip() if safe_reframe else None
        if (
            safe_reframe
            and quick_check_creation_input(safe_reframe).outcome != "allow"
        ):
            safe_reframe = None
        alternative = (
            f"\n\n可以改成：{safe_reframe}"
            if safe_reframe
            else (
                "\n\n可以保留悬疑和冲突，把危险部分改成失踪、记忆消失、"
                "身份被抹除或系统故障。"
            )
        )
        return (
            f"这个方向包含自由创建暂不支持的{label}内容，我不会把它写进世界草稿。"
            f"{alternative}\n\n请换一个安全的世界描述继续。"
        )

    def _enter_config(
        self,
        draft: dict,
        brief: dict,
        message: str,
        usage: LLMUsage | None = None,
    ) -> CreationReply:
        if not brief.get("_play_mode"):
            brief["_stage"] = "mode_select"
            brief["_resume_after_mode"] = "config"
            self._update_draft(draft, brief, message, "等待选择游玩方式")
            return CreationReply(
                text="好，就按这个设定来。接下来选单人还是多人。",
                ready=False,
                usage=usage,
                action="select_players",
            )
        return self._enter_config_fields(draft, brief, message, usage)

    def _enter_config_fields(
        self,
        draft: dict,
        brief: dict,
        message: str,
        usage: LLMUsage | None = None,
    ) -> CreationReply:
        missing = self._missing_config_fields(brief)
        if not missing:
            brief["_stage"] = "preview"
            self._save_ready(draft, message, brief)
            return CreationReply(
                text=self._render_preview(brief),
                ready=True,
                usage=usage,
                action="show_preview",
            )
        brief["_stage"] = "config"
        self._update_draft(draft, brief, message, "等待开局配置")
        intro = (
            "好，故事和内容量都定下来了；图片和想避开的内容还可以调整。"
            if brief.get("content_scale")
            else "好，故事就按这版来。再选一下这局的内容量。"
        )
        return CreationReply(
            text=self._render_config_form(
                brief,
                intro,
            ),
            ready=False,
            usage=usage,
            action="show_config",
        )

    @staticmethod
    def _missing_config_fields(brief: dict) -> list[str]:
        missing: list[str] = []
        for field in CONFIG_REQUIRED_FIELDS:
            if field not in brief or brief[field] is None:
                missing.append(field)
        return missing

    def _save_ready(self, draft: dict, message: str, brief: dict) -> None:
        conversation = list(draft["conversation_json"])
        conversation.append({"role": "user", "content": message.strip()})
        self.store.update_world_draft(
            draft["draft_id"],
            status="ready",
            turn_count=int(draft["turn_count"]) + 1,
            brief=brief,
            conversation=conversation,
            last_question=None,
        )

    def _update_draft(
        self, draft: dict, brief: dict, message: str, last_question: str
    ) -> None:
        conversation = list(draft["conversation_json"])
        conversation.append({"role": "user", "content": message.strip()})
        self.store.update_world_draft(
            draft["draft_id"],
            status="collecting",
            turn_count=int(draft["turn_count"]),
            brief=brief,
            conversation=conversation,
            last_question=last_question,
        )

    @staticmethod
    def _missing_creative(brief: dict) -> list[str]:
        missing = WorldCreationService._missing_creative_fields(brief)
        if "hook" not in missing and not brief.get("_user_hook_ready"):
            missing.append("hook")
        return missing

    @staticmethod
    def _missing_creative_fields(brief: dict) -> list[str]:
        missing: list[str] = []
        for field in CREATIVE_REQUIRED_FIELDS:
            value = brief.get(field)
            if value is None or value == "" or value == []:
                missing.append(field)
        return missing

    @staticmethod
    def _parse_labeled_form(
        message: str, labels: dict[str, str]
    ) -> tuple[dict, list[str]]:
        values: dict[str, str] = {}
        for raw_line in message.splitlines():
            match = re.match(r"^\s*([^：:]+)\s*[：:]\s*(.*?)\s*$", raw_line)
            if match and match.group(1).strip() in labels:
                values[labels[match.group(1).strip()]] = match.group(2).strip()
        primary_labels: dict[str, str] = {}
        for label, field in labels.items():
            primary_labels.setdefault(field, label)
        missing = [
            label
            for field, label in primary_labels.items()
            if not values.get(field)
        ]
        if missing:
            return {}, ["缺少字段：" + "、".join(missing)]
        return values, []

    def _parse_config_form(
        self, message: str, brief: dict
    ) -> tuple[dict, list[str]]:
        values: dict[str, str] = {}
        for raw_line in message.splitlines():
            match = re.match(r"^\s*([^：:]+)\s*[：:]\s*(.*?)\s*$", raw_line)
            if match and match.group(1).strip() in CONFIG_LABELS:
                values[CONFIG_LABELS[match.group(1).strip()]] = match.group(2).strip()
        errors: list[str] = []
        patch: dict = {}
        scale_source = values.get("content_scale", message)
        scale_value = extract_content_scale(scale_source)
        if scale_value is None:
            errors.append("还需要选择轻量、完整或丰富中的一种剧情规模")
        else:
            patch["content_scale"] = scale_value
            patch["duration_minutes"] = CONTENT_SCALE_DURATION[scale_value]

        forbidden = values.get("forbidden_topics")
        if forbidden is None:
            match = re.search(
                r"(?:不要|别有|避开|不想出现|不能有)([^，。；;]+)",
                message,
            )
            forbidden = match.group(1).strip() if match else None
        if forbidden is not None:
            patch["forbidden_topics"] = (
                []
                if forbidden in {"无", "没有", "都可以"}
                else [
                    item.strip()
                    for item in re.split(r"[、,，和及]", forbidden)
                    if item.strip()
                ]
            )
        else:
            patch["forbidden_topics"] = list(
                brief.get("forbidden_topics", [])
            )

        image_value = values.get("image_enabled", message).lower()
        if any(
            marker in image_value
            for marker in (
                "不要图片",
                "不要场景图片",
                "关闭图片",
                "关闭场景图片",
                "图片关",
                "场景图片关",
                "不生成图片",
                "不生成场景图片",
                "无图片",
            )
        ):
            patch["image_enabled"] = False
        elif any(
            marker in image_value
            for marker in (
                "图片开启",
                "场景图片开启",
                "开启图片",
                "开启场景图片",
                "图片开",
                "场景图片开",
                "要图片",
                "要场景图片",
                "生成图片",
                "生成场景图片",
            )
        ):
            patch["image_enabled"] = True
        elif image_value in {"关", "关闭", "否", "false"}:
            patch["image_enabled"] = False
        else:
            patch["image_enabled"] = bool(brief.get("image_enabled", True))
        voice_value = values.get("voice_enabled", message)
        voice_preference = self._parse_voice_preference(voice_value)
        if voice_preference is None:
            patch["voice_enabled"] = bool(brief.get("voice_enabled", False))
        elif voice_preference and not getattr(
            self.settings, "tts_enabled", False
        ):
            patch["voice_enabled"] = False
            errors.append("服务端没有启用语音功能，当前只能使用文字")
        else:
            patch["voice_enabled"] = voice_preference
        return patch, errors

    def _parse_preview_config_update(self, message: str, brief: dict) -> dict:
        """Parse only settings the user explicitly changes from the preview.

        The normal config form fills omitted fields from the current draft.  That is
        useful while entering the config stage, but it cannot tell whether a preview
        message actually mentioned a setting.  Keeping a separate partial parser
        prevents unrelated messages from being treated as silent config updates.
        """

        text = message.strip()
        patch: dict = {}
        scale_map = {
            "轻量": ("short", 15),
            "完整": ("standard", 20),
            "丰富": ("long", 30),
            "短篇": ("short", 15),
            "标准": ("standard", 20),
            "长篇": ("long", 30),
        }
        compact_scale = re.fullmatch(
            r"(?:改成|换成|选择|选|就要|我要|想要|还是|用)?\s*"
            r"(轻量|完整|丰富|短篇|标准|长篇)"
            r"(?:一点|一些|点|的|的吧|吧|模式|剧情|故事)?[。！!？?]*",
            text,
        )
        descriptive_scale = re.search(
            r"(?:剧情|故事|内容|线索|支线).{0,8}"
            r"(轻量|完整|丰富|短篇|标准|长篇)",
            text,
        )
        scale_value = (
            compact_scale.group(1)
            if compact_scale
            else (descriptive_scale.group(1) if descriptive_scale else None)
        )
        if scale_value is None:
            if re.fullmatch(
                r"(?:再|能不能|可以)?\s*(?:简单|短|快)(?:一)?点(?:吧)?[。！!？?]*",
                text,
            ):
                scale_value = "轻量"
            elif re.fullmatch(
                r"(?:再|能不能|可以)?\s*(?:多|复杂|细)(?:一)?点(?:吧)?[。！!？?]*",
                text,
            ):
                scale_value = "丰富"
        if scale_value is not None:
            patch["content_scale"], patch["duration_minutes"] = scale_map[scale_value]

        image_value = text.lower()
        if any(
            marker in image_value
            for marker in (
                "不要图片",
                "不要场景图片",
                "关闭图片",
                "关闭场景图片",
                "图片关",
                "场景图片关",
                "不生成图片",
                "不生成场景图片",
                "无图片",
            )
        ):
            patch["image_enabled"] = False
        elif any(
            marker in image_value
            for marker in (
                "图片开启",
                "场景图片开启",
                "开启图片",
                "开启场景图片",
                "图片开",
                "场景图片开",
                "要图片",
                "要场景图片",
                "生成图片",
                "生成场景图片",
            )
        ):
            patch["image_enabled"] = True

        voice_preference = self._parse_voice_preference(text)
        if voice_preference is not None:
            patch["voice_enabled"] = bool(
                voice_preference
                and getattr(self.settings, "tts_enabled", False)
            )

        forbidden_match = re.search(
            r"(?:不要|别有|避开|不想出现|不能有)([^，。；;]+)",
            text,
        )
        if forbidden_match:
            forbidden = forbidden_match.group(1).strip()
            patch["forbidden_topics"] = (
                []
                if forbidden in {"无", "没有", "都可以"}
                else [
                    item.strip()
                    for item in re.split(r"[、,，和及]", forbidden)
                    if item.strip()
                ]
            )
        elif any(marker in text for marker in ("取消避雷", "没有避雷", "不需要避雷")):
            patch["forbidden_topics"] = []

        return patch

    @staticmethod
    def _parse_voice_preference(text: str) -> bool | None:
        normalized = re.sub(r"[\s，,。！？!?、：:]+", "", text.strip().lower())
        if any(
            marker in normalized
            for marker in (
                "不要语音",
                "不要角色语音",
                "关闭语音",
                "关掉语音",
                "语音关",
                "不要配音",
                "关闭配音",
                "只要文字",
                "不用念出来",
            )
        ) or normalized in {"关", "关闭", "否", "false"}:
            return False
        if any(
            marker in normalized
            for marker in (
                "开启语音",
                "打开语音",
                "语音开",
                "要语音",
                "需要配音",
                "开启配音",
                "打开配音",
            )
        ) or normalized in {"开", "开启", "是", "true"}:
            return True
        return None

    @staticmethod
    def _split_list(value: str) -> list[str]:
        return [item.strip() for item in re.split(r"[、,，]", value) if item.strip()]

    @staticmethod
    def _creative_checkpoint(
        brief: dict, missing: list[str], reason: str | None = None
    ) -> str:
        labels = {
            "theme": "故事发生的地方或主题",
            "hook": "最需要玩家介入的事情",
            "player_identity": "你会是谁",
            "player_goal": "这次要调查、解决或决定什么",
            "tone": "整体感觉",
        }
        missing_text = "\n".join(f"- {labels[field]}" for field in missing)
        return (
            WorldCreationService._render_creative_summary(brief)
            + "\n\n---\n"
            + "**⚠️ 还差一点**\n\n"
            + (f"{reason}\n\n" if reason else "")
            + f"目前还没有聊清楚：\n{missing_text}\n\n"
            "可以直接继续补充；想省点事，也可以说“快速补齐”；"
            "想先回顾，就让我查看当前草稿。"
        )

    @staticmethod
    def _render_creative_form(brief: dict, intro: str) -> str:
        def value(field: str) -> str:
            current = brief.get(field)
            if isinstance(current, list):
                return "、".join(current) or "请填写"
            return str(current) if current else "请填写"

        lines = [f"**✍️ {intro}**", "", "每项写一句就可以：", ""]
        lines.extend(
            f"**{index}️⃣ {label}**\n{label}：{value(field)}"
            for index, (label, field) in enumerate(
                CREATIVE_FORM_LABELS.items(), start=1
            )
        )
        lines.extend(
            [
                "",
                "按这些标题补充后直接发给我就可以。",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _render_config_form(brief: dict, intro: str) -> str:
        mode = WorldCreationService._mode_display(brief)
        forbidden = "、".join(brief.get("forbidden_topics", [])) or "无"
        image_status = WorldCreationService._image_display(brief)
        voice_status = WorldCreationService._voice_display(brief)
        return (
            f"{intro}\n\n"
            "**✅ 已确认**\n\n"
            f"- 游玩方式：{mode}\n"
            f"- 会避开：{forbidden}\n"
            f"- 场景图片：{image_status}\n"
            f"- 角色语音：{voice_status}\n\n"
            "**📚 本局节奏**\n\n"
            "**1️⃣ 轻量**\n"
            "每幕仍有多种调查方式，但减少支线和场景，较快进入最后的选择。\n\n"
            "**2️⃣ 完整**\n"
            "三个阶段、多条线索和一次主要分支，第一次体验更合适。\n\n"
            "**3️⃣ 丰富**\n"
            "加入额外线索和支线，重要选择会有更多铺垫。\n\n"
            "直接告诉我想要轻量、完整还是丰富；也可以一起说“关闭语音”、"
            "“开启语音”、调整图片或想避开的内容。"
        )

    @staticmethod
    def _mode_display(brief: dict) -> str:
        if brief.get("_play_mode") == "single":
            return "单人体验"
        return f"多人体验，共 {brief.get('player_count', '未确认')} 人"

    @staticmethod
    def _image_display(brief: dict) -> str:
        if not brief.get("image_enabled", True):
            return "关闭"
        if brief.get("preset_id") == FREE_WORLD_PRESET_ID:
            if brief.get("_image_mode") == "dynamic":
                return "开启（由火山方舟按本局设定动态生成）"
            return "开启（使用中性世界配图，不冒充主题专属生成图）"
        return "开启（使用所选模板配图）"

    @staticmethod
    def _voice_display(brief: dict) -> str:
        return "开启（角色语音）" if brief.get("voice_enabled", False) else "关闭"

    @staticmethod
    def _scale_display(brief: dict) -> tuple[str, str]:
        return {
            "short": (
                "轻量体验",
                "每幕仍有多种调查方式，但减少支线和场景，会较快进入最后的选择。",
            ),
            "standard": (
                "完整体验",
                "会经历三个阶段，包含多条线索和一次重要分支。",
            ),
            "long": (
                "丰富体验",
                "会加入额外线索和支线，让重要选择获得更多铺垫。",
            ),
        }.get(
            brief.get("content_scale"),
            ("节奏尚未选择", "选择轻量、完整或丰富后，这里会显示对应体验。"),
        )

    @staticmethod
    def _render_creative_summary(brief: dict) -> str:
        tone = "、".join(brief.get("tone", [])) or "还没确定"
        return (
            f"**《{brief.get('theme', '还没确定')}》**\n\n"
            "**1️⃣ 故事从这里开始**\n\n"
            f"{brief.get('hook', '还没确定')}\n\n"
            "**2️⃣ 你会是谁**\n\n"
            f"{brief.get('player_identity', '还没确定')}\n\n"
            "**3️⃣ 这次要完成什么**\n\n"
            f"{brief.get('player_goal', '还没确定')}\n\n"
            "**4️⃣ 整体感觉**\n\n"
            f"{tone}"
        )

    @staticmethod
    def _render_preview(brief: dict) -> str:
        scale_name, scale_description = WorldCreationService._scale_display(brief)
        mode = WorldCreationService._mode_display(brief)
        forbidden = "、".join(brief.get("forbidden_topics", [])) or "无"
        tone = "、".join(brief.get("tone", [])) or "还没确定"
        image_status = WorldCreationService._image_display(brief)
        voice_status = WorldCreationService._voice_display(brief)
        return (
            "**1️⃣ 故事从这里开始**\n\n"
            f"{brief.get('hook', '还没确定')}\n\n"
            "**2️⃣ 你会是谁**\n\n"
            f"{brief.get('player_identity', '还没确定')}\n\n"
            "**3️⃣ 这次要完成什么**\n\n"
            f"{brief.get('player_goal', '还没确定')}\n\n"
            "**4️⃣ 整体感觉**\n\n"
            f"{tone}\n\n"
            "**📚 本局节奏**\n\n"
            f"**{scale_name}**\n\n"
            f"{scale_description}\n\n"
            "**🎮 其他设置**\n\n"
            f"- {mode}\n"
            f"- 场景图片已{image_status}\n"
            f"- 角色语音已{voice_status}\n"
            f"- 会避开：{forbidden}\n\n"
            "🚀 确认无误后，点击下方的“开始游戏”。\n\n"
            "✏️ 想调整也可以直接告诉我，比如“改成丰富一点”、"
            "“关闭场景图片”或“这局不要语音”。"
        )
