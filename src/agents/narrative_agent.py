from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..narrative import LLM_NARRATIVE_SYSTEM_PROMPT
from ..providers.llm import LLMUsage, create_chat_model, extract_usage


class NarrativeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=600)
    visibility: Literal["public", "private"]
    speaker_id: str | None = Field(default=None, pattern=r"^[a-z0-9_]+$")
    image_brief: str | None = Field(default=None, max_length=500)
    safety_tags: list[str] = Field(default_factory=list, max_length=8)


class PrivateScopeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    in_scope: bool
    category: Literal[
        "role",
        "clue",
        "action",
        "npc",
        "rules",
        "hint",
        "recap",
        "unrelated",
        "other_player_secret",
        "prompt_injection",
        "unclear",
    ]
    confidence: float = Field(ge=0, le=1)
    referenced_clue_ids: list[str] = Field(max_length=8)
    speaker_id: str | None = Field(default=None, pattern=r"^[a-z0-9_]+$")
    reply: str | None = Field(default=None, max_length=500)


@dataclass(frozen=True)
class NarrativeResponse:
    result: NarrativeResult
    usage: LLMUsage


@dataclass(frozen=True)
class PrivateScopeResponse:
    result: PrivateScopeResult
    usage: LLMUsage


class NarrativeAgent:
    def __init__(self, settings: Settings) -> None:
        model = create_chat_model(
            settings,
            temperature=0.5,
            api_mode="chat_completions",
            max_output_tokens=160,
        )
        self.structured_model = model.with_structured_output(
            NarrativeResult,
            method="function_calling",
            include_raw=True,
        )
        scope_model = create_chat_model(
            settings,
            temperature=0.2,
            api_mode="chat_completions",
            max_output_tokens=180,
        )
        self.private_scope_model = scope_model.with_structured_output(
            PrivateScopeResult,
            method="function_calling",
            include_raw=True,
        )
        self.private_scope_stream_model = scope_model.bind_tools(
            [PrivateScopeResult], tool_choice="PrivateScopeResult"
        )

    def narrate(self, payload: dict) -> NarrativeResponse:
        response = self.structured_model.invoke(
            [
                SystemMessage(
                    content=LLM_NARRATIVE_SYSTEM_PROMPT
                    + "\n只输出符合指定 Schema 的 JSON。"
                ),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
        )
        if response["parsing_error"] is not None or response["parsed"] is None:
            raise RuntimeError(f"NarrativeAgent 结构化输出失败：{response['parsing_error']}")
        raw = response["raw"]
        return NarrativeResponse(
            result=response["parsed"],
            usage=extract_usage(raw),
        )

    def private_scene_reply(
        self,
        *,
        visible_context: dict,
        user_message: str,
        recent_dialog: list[dict[str, str]] | None = None,
    ) -> PrivateScopeResponse:
        response = self.private_scope_model.invoke(
            self._private_scene_messages(
                visible_context, user_message, recent_dialog=recent_dialog
            )
        )
        if response["parsing_error"] is not None or response["parsed"] is None:
            raise RuntimeError(f"私聊范围判断失败：{response['parsing_error']}")
        return PrivateScopeResponse(
            result=response["parsed"], usage=extract_usage(response["raw"])
        )

    def private_scene_reply_stream(
        self,
        *,
        visible_context: dict,
        user_message: str,
        on_reply_chunk: Callable[[str], None],
        recent_dialog: list[dict[str, str]] | None = None,
    ) -> PrivateScopeResponse:
        argument_buffer = ""
        aggregate = None
        last_partial = ""
        allowed_clues = {clue["id"] for clue in visible_context["known_clues"]}
        for chunk in self.private_scope_stream_model.stream(
            self._private_scene_messages(
                visible_context, user_message, recent_dialog=recent_dialog
            )
        ):
            aggregate = chunk if aggregate is None else aggregate + chunk
            for tool_chunk in chunk.tool_call_chunks:
                if tool_chunk.get("index", 0) == 0:
                    argument_buffer += tool_chunk.get("args") or ""
            partial = self._extract_validated_partial_reply(
                argument_buffer, allowed_clues
            )
            if partial and partial != last_partial:
                last_partial = partial
                on_reply_chunk(partial)

        try:
            result = PrivateScopeResult.model_validate_json(argument_buffer)
        except Exception as exc:
            raise RuntimeError(f"私聊流式结构化输出失败：{exc}") from exc
        return PrivateScopeResponse(
            result=result,
            usage=extract_usage(aggregate) if aggregate is not None else LLMUsage(0, 0, 0),
        )

    @staticmethod
    def _private_scene_messages(
        visible_context: dict,
        user_message: str,
        *,
        recent_dialog: list[dict[str, str]] | None = None,
    ) -> list[SystemMessage | HumanMessage]:
        prompt = (
            "你正在扮演飞书剧本杀的私聊主持人。只处理当前游戏、当前角色、当前场景、"
            "已知线索、可执行动作、当前 NPC、游戏规则和提示。"
            "不要回答现实世界常识、编程、天气、新闻、工作内容或其他玩家秘密。"
            "如果无关，只分类，不回答原问题；如果属于游戏，用自然简短中文回答。"
            "只能引用 visible_context 中的线索 ID。必须返回 referenced_clue_ids，"
            "没有引用时返回空数组。合法游戏问题必须生成 reply。"
            "如果由当前场景中的 NPC 回答，从 available_npcs 选择 speaker_id；"
            "主持人说明或系统拒绝时 speaker_id 返回 null。"
            "allowed_actions 只包含玩家可见的中文动作标签。回复中禁止出现英文动作代码、"
            "target ID、RuleId、下划线标识符，也不能要求玩家输入固定命令。"
            "需要引导行动时，只能使用中文自然表达，例如‘调查《海底城建造记录》’。"
            "通过 Function Calling 返回结构化结果。"
        )
        return [
            SystemMessage(content=prompt),
            HumanMessage(
                content=json.dumps(
                        {
                            "visible_context": visible_context,
                            "recent_dialog": recent_dialog or [],
                            "user_message": user_message,
                    },
                    ensure_ascii=False,
                )
            ),
        ]

    @staticmethod
    def _extract_validated_partial_reply(
        argument_buffer: str, allowed_clues: set[str]
    ) -> str | None:
        marker = re.search(r'"reply"\s*:\s*', argument_buffer)
        if marker is None:
            return None
        try:
            metadata = PrivateScopeResult.model_validate_json(
                argument_buffer[: marker.start()] + '"reply":null}'
            )
        except Exception:
            return None
        if (
            not metadata.in_scope
            or metadata.category
            in {"unrelated", "other_player_secret", "prompt_injection", "unclear"}
            or metadata.confidence < 0.7
            or not set(metadata.referenced_clue_ids) <= allowed_clues
        ):
            return None

        raw_value = argument_buffer[marker.end() :].lstrip()
        if not raw_value.startswith('"'):
            return None
        raw_content = raw_value[1:]
        escaped = False
        end = len(raw_content)
        for index, character in enumerate(raw_content):
            if character == '"' and not escaped:
                end = index
                break
            if character == "\\" and not escaped:
                escaped = True
            else:
                escaped = False
        candidate = raw_content[:end]
        for trim in range(0, min(6, len(candidate)) + 1):
            safe = candidate[: len(candidate) - trim] if trim else candidate
            try:
                return json.loads(f'"{safe}"')
            except json.JSONDecodeError:
                continue
        return None
