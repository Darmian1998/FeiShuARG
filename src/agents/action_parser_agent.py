from __future__ import annotations

import json
import re
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage

from ..config import Settings
from ..providers.llm import LLMUsage, create_chat_model, extract_usage


@dataclass(frozen=True)
class ActionCandidate:
    action: str
    target: str
    label: str


@dataclass(frozen=True)
class ActionProposal:
    action: str | None
    target: str | None
    confidence: float


@dataclass(frozen=True)
class ActionParserResponse:
    proposal: ActionProposal
    usage: LLMUsage


class ActionParserAgent:
    def __init__(self, settings: Settings) -> None:
        self.model = create_chat_model(
            settings,
            temperature=0,
            api_mode="chat_completions",
            max_output_tokens=48,
            model_name=settings.llm_intent_model,
            timeout_seconds=min(10.0, settings.llm_timeout_seconds),
            max_retries=0,
        )

    def parse(
        self,
        *,
        user_message: str,
        phase: str,
        current_scene: str,
        known_clue_ids: list[str],
        candidates: list[ActionCandidate],
    ) -> ActionParserResponse:
        system_prompt = (
            "只判断玩家是否正在执行一个当前候选游戏动作，不回答、不叙事、不执行。"
            "理解口语、省略和候选动作的中文名称。询问玩法、假设、否定、犹豫或普通对话返回NONE。"
            "只能从候选列表原样选择 action 和 target，格式为action:target|置信度；"
            "没有明确动作时输出NONE|置信度。"
        )
        payload = {
            "phase": phase,
            "current_scene": current_scene,
            "known_clue_ids": known_clue_ids,
            "candidates": [candidate.__dict__ for candidate in candidates],
            "user_message": user_message.strip()[:300],
        }
        response = self.model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
        )
        raw_text = response.content if isinstance(response.content, str) else ""
        return ActionParserResponse(
            proposal=self._parse_output(raw_text, candidates),
            usage=extract_usage(response),
        )

    @staticmethod
    def _parse_output(
        raw_text: str,
        candidates: list[ActionCandidate],
    ) -> ActionProposal:
        confidence_match = re.search(
            r"(0(?:\.\d+)?|1(?:\.0+)?|\d{1,3}\s*%)",
            raw_text,
        )
        confidence = 0.0
        if confidence_match:
            value = confidence_match.group(1).replace(" ", "")
            confidence = (
                float(value[:-1]) / 100 if value.endswith("%") else float(value)
            )
        if re.search(r"\bNONE\b", raw_text.upper()):
            return ActionProposal(None, None, max(0.0, min(1.0, confidence)))
        match = re.search(
            r"\b(investigate|enter|reveal|commit|choose):([a-z0-9_]+)\b",
            raw_text.lower(),
        )
        if match is None:
            return ActionProposal(None, None, 0.0)
        action, target = match.groups()
        if not any(
            candidate.action == action and candidate.target == target
            for candidate in candidates
        ):
            return ActionProposal(None, None, 0.0)
        return ActionProposal(
            action,
            target,
            max(0.0, min(1.0, confidence)),
        )
