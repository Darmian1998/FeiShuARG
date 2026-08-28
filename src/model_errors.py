from __future__ import annotations

from collections.abc import Iterator
import json


USAGE_LIMIT_MARKERS = (
    "setlimitexceeded",
    "quotaexceeded",
    "insufficient_quota",
    "accountarrears",
    "billingnot enough",
    "billingnotenough",
    "reached the set inference limit",
    "reached your usage limit",
    "usage limit has been reached",
    "账户推理额度",
    "使用额度已经到上限",
    "额度已达到上限",
    "安全体验上限",
    "账户欠费",
    "余额不足",
)


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    current: BaseException | None = exc
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _exception_evidence(exc: BaseException) -> str:
    parts: list[str] = []
    for current in _exception_chain(exc):
        parts.extend([current.__class__.__name__, str(current)])
        for attribute in ("code", "body", "message"):
            value = getattr(current, attribute, None)
            if value:
                parts.append(str(value))
        response = getattr(current, "response", None)
        if response is None:
            continue
        try:
            payload = response.json()
        except Exception:
            payload = None
        if payload:
            try:
                parts.append(json.dumps(payload, ensure_ascii=False))
            except (TypeError, ValueError):
                parts.append(str(payload))
    return "\n".join(parts).casefold()


def is_model_usage_limit_error(exc: BaseException) -> bool:
    evidence = _exception_evidence(exc)
    return any(marker in evidence for marker in USAGE_LIMIT_MARKERS)


def friendly_usage_limit_message(surface: str) -> str:
    messages = {
        "world_input": (
            "这份设定我已经收好了，不过负责整理世界的创作额度当前已经用完，"
            "暂时无法继续生成。内容不会丢，额度恢复后重新提交这版就可以接着来。"
        ),
        "world_compilation": (
            "⚠️ **这次先停在开局前**\n\n"
            "负责搭建世界的创作额度当前已经用完。草稿和设定都已完整保留，"
            "额度恢复后点击“重新编译”就可以继续。"
        ),
        "intent": (
            "我收到了，不过负责理解自由表达的额度当前已经用完。游戏状态没有变化；"
            "可以先使用卡片上的按钮，或者等额度恢复后再说一次。"
        ),
        "narrative": (
            "这一轮的即兴回应暂时没有生成，因为叙事额度当前已经用完。"
            "游戏状态没有变化，额度恢复后再试一次就好。"
        ),
        "lore_search": (
            "这次需要核对原作资料，但资料查询额度当前已经用完。"
            "你的设定已经保留，额度恢复后重新提交就能继续。"
        ),
        "image": (
            "🎨 **专属画面这次没有赶上开场**\n\n"
            "绘图额度当前已经用完，所以这一局会先用文字线索和已有配图继续，"
            "不影响调查。额度恢复后重新开一局，我会再次为场景和线索绘制专属画面。"
        ),
        "voice": (
            "🎧 这段话先看文字。角色语音额度当前已经用完，剧情和操作都不受影响。"
        ),
        "social": (
            "我在。即兴回应额度当前已经用完，所以先用简短回答陪你聊，游戏不受影响。"
        ),
    }
    return messages.get(
        surface,
        "这次生成暂时没有完成，因为对应的可用额度已经用完。内容和状态都已保留，额度恢复后可以继续。",
    )
