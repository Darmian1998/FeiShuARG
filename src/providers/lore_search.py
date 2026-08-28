from __future__ import annotations

from dataclasses import dataclass
import logging
import re
import time
from typing import Any, Protocol

import httpx

from ..commands import extract_custom_world_subject
from ..config import Settings


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoreSearchResult:
    query: str
    summary: str
    sources: list[str]
    total_tokens: int = 0


class LoreSearchProvider(Protocol):
    def search(self, query: str) -> LoreSearchResult: ...


class LoreSearchNotActivatedError(RuntimeError):
    pass


class LoreSearchRateLimitedError(RuntimeError):
    pass


class LoreSearchAccountLimitError(RuntimeError):
    pass


class VolcengineLoreSearchProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, query: str) -> LoreSearchResult:
        if not self.settings.ark_web_search_enabled:
            raise RuntimeError("火山方舟联网搜索当前未开启")
        prompt = (
            "为用户创作同人游戏核对公开的原作世界观资料。不要续写剧情，不要仅凭模型记忆补全。"
            "围绕用户明确提到的作品、角色、能力、血统、宗门或组织，按以下结构输出简洁事实：\n"
            "【作品与版本】明确采用哪个原作版本；\n"
            "【已确认事实】列出直接相关的身份、关系、能力归属和世界规则；\n"
            "【不可违反的硬约束】特别核对血统或宗门专属能力能否外流、继承条件、"
            "角色所属阵营、时间线和已知限制；\n"
            "【可改编空间】只列出不与上述事实冲突的创作余地；\n"
            "【不确定或冲突】资料不足或不同版本矛盾时明确写出，不得自行选择一个结论。\n"
            "不要复述小说原文、台词或完整剧情。每项只总结事实，并优先使用多个相互独立的来源。"
            f"\n用户需求：{query[:300]}"
        )
        response = None
        max_retries = int(getattr(self.settings, "ark_web_search_max_retries", 2))
        search_model = str(
            getattr(self.settings, "ark_web_search_model", "")
            or self.settings.llm_model
        )
        max_tool_calls = int(
            getattr(self.settings, "ark_web_search_max_tool_calls", 2)
        )
        started_at = time.monotonic()
        LOGGER.info(
            "web_search.request_start model=%s query=%s max_tool_calls=%s max_retries=%s",
            search_model,
            query[:180],
            max_tool_calls,
            max_retries,
        )
        for attempt in range(max_retries + 1):
            attempt_started_at = time.monotonic()
            response = httpx.post(
                f"{self.settings.llm_base_url}/responses",
                headers={
                    "Authorization": f"Bearer {self.settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": search_model,
                    "input": prompt,
                    "tools": [{"type": "web_search"}],
                    "max_tool_calls": max_tool_calls,
                    "max_output_tokens": 500,
                    "thinking": {"type": "disabled"},
                },
                timeout=60,
            )
            LOGGER.info(
                "web_search.request_attempt model=%s attempt=%s status=%s elapsed_ms=%s",
                search_model,
                attempt + 1,
                response.status_code,
                int((time.monotonic() - attempt_started_at) * 1000),
            )
            if response.status_code != 429:
                break
            try:
                rate_payload = response.json()
            except ValueError:
                rate_payload = {}
            rate_error = rate_payload.get("error") or {}
            if rate_error.get("code") == "SetLimitExceeded":
                LOGGER.error(
                    "web_search.account_limit model=%s query=%s attempt=%s",
                    search_model,
                    query[:180],
                    attempt + 1,
                )
                raise LoreSearchAccountLimitError(
                    "豆包模型的账户推理额度已达到安全体验上限"
                )
            if attempt < max_retries:
                retry_after = response.headers.get("retry-after", "")
                try:
                    delay = float(retry_after)
                except ValueError:
                    delay = float(2**attempt)
                time.sleep(max(0.5, min(delay, 5.0)))
        assert response is not None
        if response.status_code == 429:
            LOGGER.warning(
                "web_search.rate_limited model=%s query=%s attempts=%s elapsed_ms=%s",
                search_model,
                query[:180],
                max_retries + 1,
                int((time.monotonic() - started_at) * 1000),
            )
            raise LoreSearchRateLimitedError(
                "联网搜索请求过于频繁，请稍后重试"
            )
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            error = payload.get("error") or {}
            LOGGER.error(
                "web_search.http_error model=%s status=%s code=%s query=%s",
                search_model,
                response.status_code,
                error.get("code") or "<none>",
                query[:180],
            )
            if error.get("code") == "ToolNotOpen":
                raise LoreSearchNotActivatedError(
                    "火山账号尚未开通联网搜索服务"
                )
            response.raise_for_status()
        payload = response.json()
        result = self.parse_response(query, payload)
        LOGGER.info(
            "web_search.request_complete model=%s response_id=%s sources=%s tokens=%s elapsed_ms=%s",
            search_model,
            payload.get("id") or "<none>",
            len(result.sources),
            result.total_tokens,
            int((time.monotonic() - started_at) * 1000),
        )
        return result

    def parse_response(self, query: str, payload: dict[str, Any]) -> LoreSearchResult:
        texts: list[str] = []
        sources: list[str] = []
        for item in payload.get("output", []):
            if item.get("type") != "message":
                continue
            for content in item.get("content", []):
                if content.get("text"):
                    texts.append(content["text"])
                for annotation in content.get("annotations", []):
                    url = annotation.get("url")
                    if not url and isinstance(annotation.get("url_citation"), dict):
                        url = annotation["url_citation"].get("url")
                    if url and url not in sources:
                        sources.append(url)
        summary = "\n".join(texts).strip()
        if not summary:
            raise RuntimeError("联网搜索没有返回可用资料")
        if not sources:
            raise RuntimeError("联网搜索没有返回可核对的来源链接")
        usage = payload.get("usage") or {}
        return LoreSearchResult(
            query=query,
            summary=summary[:2400],
            sources=sources[: self.settings.ark_web_search_max_sources],
            total_tokens=int(usage.get("total_tokens", 0)),
        )


def looks_like_existing_work_reference(text: str) -> bool:
    normalized = text.strip()
    custom_subject = extract_custom_world_subject(normalized)
    reference_markers = (
        "里的角色",
        "中的角色",
        "原作角色",
        "同人",
        "基于《",
        "来自《",
        "世界观",
    )
    return any(marker in normalized for marker in reference_markers) or (
        "《" in normalized and "》" in normalized
    ) or (
        custom_subject is not None
        and len(custom_subject) >= 3
        and "原创" not in normalized
    ) or bool(
        re.search(
            r"(?:想玩|玩|扮演|使用|基于).{2,30}的角色",
            normalized,
        )
    )
