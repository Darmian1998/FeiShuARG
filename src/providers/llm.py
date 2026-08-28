from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import httpx
from langchain_openai import ChatOpenAI

from ..config import Settings


class LLMConfigurationError(RuntimeError):
    pass


LLMApiMode = Literal["chat_completions", "responses"]


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class TokenizationResult:
    total_tokens: int
    per_text_tokens: tuple[int, ...]


def extract_usage(message) -> LLMUsage:
    usage = message.usage_metadata or {}
    return LLMUsage(
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        total_tokens=int(usage.get("total_tokens", 0)),
    )


def create_chat_model(
    settings: Settings,
    *,
    temperature: float,
    api_mode: LLMApiMode = "chat_completions",
    max_output_tokens: int | None = None,
    model_name: str | None = None,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
) -> ChatOpenAI:
    if not settings.llm_enabled:
        raise LLMConfigurationError("LLM 已通过 LLM_ENABLED=false 关闭")
    if settings.llm_provider != "volcengine":
        raise LLMConfigurationError(
            f"暂不支持 LLM_PROVIDER={settings.llm_provider}"
        )
    if not settings.llm_api_key:
        raise LLMConfigurationError("缺少 LLM_API_KEY")
    if api_mode not in {"chat_completions", "responses"}:
        raise LLMConfigurationError(f"不支持的模型 API 模式：{api_mode}")
    return ChatOpenAI(
        model=model_name or settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=temperature,
        timeout=(
            timeout_seconds
            if timeout_seconds is not None
            else settings.llm_timeout_seconds
        ),
        max_retries=(
            max_retries if max_retries is not None else settings.llm_max_retries
        ),
        stream_usage=True,
        max_completion_tokens=max_output_tokens or settings.llm_max_output_tokens,
        extra_body={"thinking": {"type": "disabled"}},
        # Explicitly pin the protocol. LangChain otherwise may select an endpoint
        # implicitly when model features change, which is unsafe for provider-
        # compatible APIs such as Volcengine Ark.
        use_responses_api=api_mode == "responses",
    )


def count_volcengine_tokens(
    settings: Settings,
    texts: list[str],
) -> TokenizationResult:
    if not settings.llm_enabled:
        raise LLMConfigurationError("LLM 已通过 LLM_ENABLED=false 关闭")
    if settings.llm_provider != "volcengine":
        raise LLMConfigurationError(
            f"暂不支持 LLM_PROVIDER={settings.llm_provider} 的精确分词"
        )
    if not settings.llm_api_key:
        raise LLMConfigurationError("缺少 LLM_API_KEY")
    request_kwargs = {
        "headers": {
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        },
        "json": {"model": settings.llm_model, "text": texts},
        "timeout": settings.llm_timeout_seconds,
    }
    response = None
    last_error: Exception | None = None
    for _ in range(max(0, int(settings.llm_max_retries)) + 1):
        try:
            response = httpx.post(
                settings.llm_base_url.rstrip("/") + "/tokenization",
                **request_kwargs,
            )
            response.raise_for_status()
            break
        except httpx.HTTPError as exc:
            last_error = exc
            response = None
    if response is None:
        raise LLMConfigurationError(
            f"火山分词 API 调用失败：{last_error}"
        ) from last_error
    payload = response.json()
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        raise LLMConfigurationError("火山分词 API 返回了不完整的数据")
    per_text = tuple(int(item.get("total_tokens", 0)) for item in data)
    if any(value < 0 for value in per_text):
        raise LLMConfigurationError("火山分词 API 返回了非法 token 数")
    return TokenizationResult(
        total_tokens=sum(per_text),
        per_text_tokens=per_text,
    )
