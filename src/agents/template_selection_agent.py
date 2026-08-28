from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..config import Settings
from ..providers.llm import LLMUsage, create_chat_model, extract_usage


TEMPLATE_SELECTION_PROMPT = """
你只判断用户在当前候选目录中想选择哪一个世界。

规则：
- 用户明确指向唯一候选时返回 select 和对应 preset_id；
- 用户在询问、比较或了解候选时返回 question；
- 用户明确取消选择时返回 cancel；
- 无法唯一确定时返回 unclear，不要猜测；
- preset_id 只能原样复制候选列表中的值；
- 不回答用户，不生成剧情，不执行选择；
- 只输出一行：SELECT|preset_id|置信度、QUESTION||置信度、
  CANCEL||置信度或UNCLEAR||置信度。
""".strip()


class TemplateSelectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["select", "question", "cancel", "unclear"]
    preset_id: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_]+$",
        max_length=64,
    )
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_selection(self) -> "TemplateSelectionResult":
        if self.action == "select" and not self.preset_id:
            raise ValueError("select 必须提供 preset_id")
        if self.action != "select" and self.preset_id is not None:
            raise ValueError("非 select 结果不能提供 preset_id")
        return self


@dataclass(frozen=True)
class TemplateSelectionResponse:
    result: TemplateSelectionResult
    usage: LLMUsage


class TemplateSelectionAgent:
    def __init__(self, settings: Settings, *, structured_model=None) -> None:
        if structured_model is not None:
            # Retain the injectable adapter for existing callers and tests; the
            # production path below intentionally does not use Function Calling.
            self.model = structured_model
            self._legacy_structured = True
            return
        self.model = create_chat_model(
            settings,
            temperature=0,
            api_mode="chat_completions",
            max_output_tokens=80,
            model_name=settings.llm_intent_model,
            timeout_seconds=min(8.0, settings.llm_timeout_seconds),
            max_retries=0,
        )
        self._legacy_structured = False

    def classify(
        self,
        *,
        user_message: str,
        candidates: list[dict],
    ) -> TemplateSelectionResponse:
        response = self.model.invoke(
            [
                SystemMessage(content=TEMPLATE_SELECTION_PROMPT),
                HumanMessage(
                    content=json.dumps(
                        {
                            "candidates": candidates,
                            "user_message": user_message.strip()[:300],
                        },
                        ensure_ascii=False,
                    )
                ),
            ]
        )
        if self._legacy_structured:
            if response["parsing_error"] is not None or response["parsed"] is None:
                raise RuntimeError(
                    f"模板选择结构化输出失败：{response['parsing_error']}"
                )
            return TemplateSelectionResponse(
                result=response["parsed"],
                usage=extract_usage(response["raw"]),
            )

        raw_text = response.content if isinstance(response.content, str) else ""
        return TemplateSelectionResponse(
            result=self._parse_output(
                raw_text,
                allowed_preset_ids={
                    str(item.get("preset_id") or "") for item in candidates
                },
            ),
            usage=extract_usage(response),
        )

    @staticmethod
    def _parse_output(
        raw_text: str,
        *,
        allowed_preset_ids: set[str],
    ) -> TemplateSelectionResult:
        parts = [part.strip() for part in raw_text.replace("｜", "|").split("|")]
        action_token = parts[0].upper() if parts else "UNCLEAR"
        action_map = {
            "SELECT": "select",
            "QUESTION": "question",
            "CANCEL": "cancel",
            "UNCLEAR": "unclear",
        }
        action = action_map.get(action_token, "unclear")
        preset_id = parts[1].lower() if len(parts) > 1 else ""
        confidence = 0.0
        if len(parts) > 2:
            token = parts[2].strip().rstrip("%")
            try:
                confidence = float(token)
                if "%" in parts[2]:
                    confidence /= 100
            except ValueError:
                confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        if action != "select":
            preset_id = ""
        elif preset_id not in allowed_preset_ids:
            action = "unclear"
            preset_id = ""
            confidence = 0.0
        return TemplateSelectionResult(
            action=action,
            preset_id=preset_id or None,
            confidence=confidence,
        )
