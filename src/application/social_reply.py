from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from threading import Lock

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..model_errors import (
    friendly_usage_limit_message,
    is_model_usage_limit_error,
)
from ..providers.llm import LLMUsage, create_chat_model, extract_usage


LOGGER = logging.getLogger(__name__)

SOCIAL_REPLY_PROMPT = """
你只负责对一句轻度寒暄或情绪表达作简短、自然的回应。

要求：
- 使用自然简体中文，最多两句话，不超过 60 个汉字；
- 只承接当下的语气或感受，不解决现实任务，不提供知识或专业建议；
- 可以自然表示“想继续时再说”，但不要每次都强行引导；
- 不追问私人经历，不使用问号；
- 不扮演游戏 NPC，不虚构游戏事实；
- 不声称发送、修改、创建、删除或授权了任何内容；
- 不使用“系统、模型、功能范围、当前阶段、草稿没有变化”等后台表达；
- 不复述大段用户原话，只通过 Function Calling 返回指定结构。
""".strip()

FORBIDDEN_SOCIAL_TEXT = (
    "系统",
    "模型",
    "功能范围",
    "当前阶段",
    "世界草稿",
    "草稿没有变化",
    "建议你",
    "你应该",
    "你需要",
    "http://",
    "https://",
    "```",
)


class SocialReplyResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=80)


@dataclass(frozen=True)
class SocialReplyResponse:
    text: str
    usage: LLMUsage
    mode: str
    fallback_used: bool
    generated_text: str | None = None
    usage_limited: bool = False


def social_surface(phase: str) -> str:
    if phase.startswith("creation:") or phase == "creating":
        return "creation"
    if phase in {"playing", "ended"}:
        return phase
    return "lobby"


def render_social_fallback(phase: str, user_message: str = "") -> str:
    normalized = re.sub(r"[\s，,。！？!?、：:]+", "", user_message.strip().lower())
    if normalized in {"你好", "嗨", "hello", "在吗", "你在吗"}:
        return "我在。"
    if normalized in {"谢谢", "多谢", "感谢", "谢啦"}:
        return "不客气。"
    if normalized in {"哈哈", "哈哈哈", "笑死", "有意思"}:
        return "哈哈，听起来还不错。"
    if any(marker in normalized for marker in ("累", "烦", "难受", "糟糕", "不太好")):
        return "听起来今天不太轻松。先缓一缓也好。"
    surface = social_surface(phase)
    if surface == "creation":
        return "我在。想继续时接着说就好。"
    if surface == "playing":
        return "我在。想继续这局时再叫我。"
    if surface == "ended":
        return "我在。想回顾刚才那局时再叫我。"
    return "我在。"


def validate_social_text(text: str) -> str:
    candidate = text.strip()
    if not candidate or len(candidate) > 80:
        raise ValueError("轻度闲聊回复长度不合法")
    if "?" in candidate or "？" in candidate:
        raise ValueError("轻度闲聊回复不能追问用户")
    if any(marker in candidate for marker in FORBIDDEN_SOCIAL_TEXT):
        raise ValueError("轻度闲聊回复包含越界表达")
    if re.search(r"(?:已经|刚刚).{0,8}(?:发送|修改|创建|删除|授权)", candidate):
        raise ValueError("轻度闲聊回复声称执行了外部操作")
    sentence_count = len(re.findall(r"[。！？!?]", candidate))
    if sentence_count > 2:
        raise ValueError("轻度闲聊回复超过两句话")
    return candidate


class SocialReplyService:
    def __init__(self, settings: Settings, *, structured_model=None) -> None:
        self.settings = settings
        self.mode = getattr(settings, "social_reply_mode", "template")
        self._structured_model = structured_model
        self._model_lock = Lock()

    @property
    def structured_model(self):
        if self._structured_model is None:
            with self._model_lock:
                if self._structured_model is None:
                    model = create_chat_model(
                        self.settings,
                        temperature=0.5,
                        api_mode="chat_completions",
                        max_output_tokens=80,
                        model_name=getattr(
                            self.settings,
                            "llm_social_model",
                            getattr(
                                self.settings,
                                "llm_intent_model",
                                self.settings.llm_model,
                            ),
                        ),
                        timeout_seconds=min(
                            5.0,
                            float(
                                getattr(self.settings, "llm_timeout_seconds", 5.0)
                            ),
                        ),
                        max_retries=0,
                    )
                    self._structured_model = model.with_structured_output(
                        SocialReplyResult,
                        method="function_calling",
                        include_raw=True,
                        strict=True,
                    )
        return self._structured_model

    def reply(self, *, user_message: str, phase: str) -> SocialReplyResponse:
        fallback = render_social_fallback(phase, user_message)
        zero_usage = LLMUsage(0, 0, 0)
        if self.mode == "template":
            return SocialReplyResponse(
                text=fallback,
                usage=zero_usage,
                mode=self.mode,
                fallback_used=True,
            )

        usage = zero_usage
        try:
            response = self.structured_model.invoke(
                [
                    SystemMessage(content=SOCIAL_REPLY_PROMPT),
                    HumanMessage(
                        content=json.dumps(
                            {
                                "surface": social_surface(phase),
                                "message": user_message.strip()[:200],
                                "may_gently_return": True,
                            },
                            ensure_ascii=False,
                        )
                    ),
                ]
            )
            usage = extract_usage(response["raw"])
            if response["parsing_error"] is not None or response["parsed"] is None:
                raise ValueError(
                    f"轻度闲聊结构化输出失败：{response['parsing_error']}"
                )
            generated_text = validate_social_text(response["parsed"].text)
        except Exception as exc:
            LOGGER.warning("轻度闲聊回复生成失败，使用确定性降级：%s", exc)
            usage_limited = is_model_usage_limit_error(exc)
            return SocialReplyResponse(
                text=(
                    friendly_usage_limit_message("social")
                    if usage_limited
                    else fallback
                ),
                usage=usage,
                mode=self.mode,
                fallback_used=True,
                usage_limited=usage_limited,
            )

        if self.mode == "shadow":
            return SocialReplyResponse(
                text=fallback,
                usage=usage,
                mode=self.mode,
                fallback_used=True,
                generated_text=generated_text,
            )
        return SocialReplyResponse(
            text=generated_text,
            usage=usage,
            mode=self.mode,
            fallback_used=False,
            generated_text=generated_text,
        )
