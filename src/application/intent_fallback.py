from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import re
from threading import Event, Lock

from ..agents.intent_router_agent import IntentResult, IntentRouterAgent
from ..commands import (
    canonicalize_creation_vocabulary,
    looks_like_custom_world_request,
    model_identity_reply,
    parse_lifecycle_request,
    product_help_reply,
)
from ..config import Settings
from ..providers.llm import LLMUsage
from ..scene_language import is_scene_navigation_request
from .capabilities import CapabilityService
from .social_reply import render_social_fallback


@dataclass(frozen=True)
class IntentDecision:
    result: IntentResult
    usage: LLMUsage
    cache_hit: bool = False


class IntentFallbackService:
    def __init__(
        self,
        settings: Settings,
        agent: IntentRouterAgent | None = None,
        cache_size: int = 256,
    ) -> None:
        self.settings = settings
        self._agent = agent
        self.cache_size = cache_size
        self._cache: OrderedDict[str, IntentResult] = OrderedDict()
        self._inflight: dict[str, Event] = {}
        self._lock = Lock()

    @property
    def agent(self) -> IntentRouterAgent:
        with self._lock:
            if self._agent is None:
                self._agent = IntentRouterAgent(self.settings)
            return self._agent

    def classify(
        self,
        *,
        phase: str,
        user_message: str,
        recent_dialog: list[dict[str, str]] | None = None,
        decision_context: dict[str, object] | None = None,
    ) -> IntentDecision:
        routing_message = (
            canonicalize_creation_vocabulary(user_message)
            if phase == "lobby" or phase.startswith("creation:")
            else user_message
        )
        if phase == "lobby":
            recent_dialog = [
                item
                for item in (recent_dialog or [])
                if item.get("intent")
                not in {
                    "scene",
                    "exit_game",
                    "creation_advance",
                    "creation_modify",
                    "creation_cancel",
                    "creation_single",
                    "creation_multiplayer",
                }
            ]
        normalized = re.sub(
            r"[\s，,。！？!?、：:]+", "", routing_message.strip().lower()
        )[:300]
        if (
            phase == "lobby"
            and parse_lifecycle_request(routing_message) is None
            and not any(
                marker in normalized
                for marker in ("退出", "结束", "重置", "清空", "清理", "收掉")
            )
            and looks_like_custom_world_request(routing_message)
        ):
            return IntentDecision(
                result=IntentResult(intent="start_free", confidence=1.0),
                usage=LLMUsage(0, 0, 0),
                cache_hit=True,
            )
        follow_ups = {
            "那具体呢",
            "具体呢",
            "然后呢",
            "接下来呢",
            "第二种呢",
            "第一种呢",
            "这个呢",
            "那个呢",
            "为什么呢",
        }
        previous_intent = next(
            (
                item.get("intent")
                for item in reversed(recent_dialog or [])
                if item.get("role") == "assistant" and item.get("intent")
            ),
            None,
        )
        allowed_intents = set(IntentResult.model_fields["intent"].annotation.__args__)
        if (
            normalized in follow_ups
            and previous_intent in allowed_intents
            and previous_intent != "system_lifecycle"
        ):
            return IntentDecision(
                result=IntentResult(intent=previous_intent, confidence=0.99),
                usage=LLMUsage(0, 0, 0),
                cache_hit=True,
            )
        context_hint = "|".join(
            re.sub(r"\s+", "", item.get("content", ""))[-100:]
            for item in (recent_dialog or [])
        )
        decision_hint = json.dumps(
            decision_context or {},
            ensure_ascii=False,
            sort_keys=True,
        )
        cache_key = f"{phase}:{decision_hint}:{context_hint}:{normalized}"
        leader = False
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return IntentDecision(
                    result=cached,
                    usage=LLMUsage(0, 0, 0),
                    cache_hit=True,
                )
            event = self._inflight.get(cache_key)
            if event is None:
                event = Event()
                self._inflight[cache_key] = event
                leader = True

        if not leader:
            event.wait(timeout=30)
            with self._lock:
                cached = self._cache.get(cache_key)
                if cached is not None:
                    self._cache.move_to_end(cache_key)
                    return IntentDecision(
                        result=cached,
                        usage=LLMUsage(0, 0, 0),
                        cache_hit=True,
                    )
            return IntentDecision(
                result=IntentResult(intent="unclear", confidence=0),
                usage=LLMUsage(0, 0, 0),
                cache_hit=True,
            )

        try:
            generated = self.agent.classify(
                phase=phase,
                user_message=routing_message,
                recent_dialog=recent_dialog,
                decision_context=decision_context,
            )
            result = generated.result
            if result.confidence < 0.75:
                result = result.model_copy(update={"intent": "unclear"})
            if (
                phase == "lobby"
                and result.intent == "start_template"
                and looks_like_custom_world_request(routing_message)
            ):
                # A named theme/world belongs to free creation even when the Mini
                # model over-generalizes first-person "想玩" as template entry.
                result = result.model_copy(update={"intent": "start_free"})
            known_scene_names = list(
                (decision_context or {}).get("known_scene_names") or []
            )
            lifecycle_actions = set(result.system_actions)
            if (
                phase == "playing"
                and result.intent in {"exit_game", "system_lifecycle"}
                and lifecycle_actions.issubset({"exit_game"})
                and is_scene_navigation_request(user_message, known_scene_names)
            ):
                result = IntentResult(intent="scene", confidence=1.0)
            if phase.startswith("creation:"):
                stage = phase.split(":", 1)[1]
                allowed = (
                    {
                        "creation_single",
                        "creation_multiplayer",
                        "creation_question",
                        "creation_cancel",
                        "start_template",
                        "social_bridge",
                        "external",
                        "model_identity",
                        "self_identity",
                        "game_modes",
                        "template_catalog",
                        "help",
                        "join_help",
                        "exit_help",
                        "image_capability",
                        "privacy",
                        "unclear",
                    }
                    if stage == "mode_select"
                    else {
                        "creation_advance",
                        "creation_modify",
                        "creation_question",
                        "creation_cancel",
                        "start_template",
                        "social_bridge",
                        "external",
                        "model_identity",
                        "self_identity",
                        "game_modes",
                        "template_catalog",
                        "help",
                        "join_help",
                        "exit_help",
                        "image_capability",
                        "privacy",
                        "unclear",
                    }
                )
                if result.intent not in allowed:
                    result = result.model_copy(
                        update={
                            "intent": "unclear",
                            "confidence": 0,
                            "player_count": None,
                            "play_mode": None,
                            "content_scale": None,
                        }
                    )
            if result.intent == "exit_game" and phase != "playing":
                result = result.model_copy(
                    update={
                        "intent": "unclear",
                        "confidence": 0,
                        "system_actions": [],
                    }
                )
            if result.intent == "system_lifecycle" and phase != "playing":
                result = result.model_copy(
                    update={
                        "intent": "unclear",
                        "confidence": 0,
                        "system_actions": [],
                    }
                )
            if result.intent == "scene" and phase != "playing":
                result = result.model_copy(
                    update={"intent": "unclear", "confidence": 0}
                )
            with self._lock:
                self._cache[cache_key] = result
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
            return IntentDecision(result=result, usage=generated.usage)
        finally:
            with self._lock:
                completed = self._inflight.pop(cache_key, None)
                if completed is not None:
                    completed.set()


def render_intent_reply(
    intent: str,
    *,
    settings: Settings,
    capabilities: CapabilityService,
    open_id: str,
    phase: str = "lobby",
) -> str:
    if intent == "model_identity":
        return model_identity_reply(settings.llm_model)
    if intent == "game_modes":
        return product_help_reply("有什么游戏模式") or "目前可以模板创建或自由创建。"
    if intent == "help":
        return capabilities.help_text(open_id)
    if intent == "join_help":
        return product_help_reply("怎么加入游戏") or "发送“加入游戏 我的代号”。"
    if intent == "exit_help":
        return product_help_reply("怎么退出游戏") or "发送“退出当前游戏”。"
    if intent == "image_capability":
        return product_help_reply(
            "支持生图吗", image_enabled=settings.image_enabled
        ) or "支持场景图片。"
    if intent == "privacy":
        return product_help_reply("会用我的工作数据吗") or "不会读取真实工作内容。"
    if intent == "creation_question":
        return (
            "你现在仍在创建世界。可以继续补充剧情，也可以问我当前还需要确认什么。"
        )
    if intent == "social_bridge":
        return render_social_fallback(phase)
    if intent == "external":
        return render_external_boundary_reply(phase)
    return "我还没判断准你想了解哪一部分。可以说“有什么玩法”，或者把游戏行动说具体一点。"


def render_external_boundary_reply(phase: str) -> str:
    if phase.startswith("creation:") or phase == "creating":
        return "这个我帮不上。想继续刚才那个世界时，接着说就好。"
    if phase == "playing":
        return "这个我帮不上。想继续这局时，告诉我你准备做什么。"
    if phase == "ended":
        return "这个我帮不上。想回顾刚才那局时再叫我。"
    return "这个我帮不上。想玩一局时再叫我。"


render_social_bridge_reply = render_social_fallback
