from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal


REPLACE_RUNNING_SESSION_INTERACTION = "replace_running_session"


@dataclass(frozen=True)
class SessionReplacementPending:
    ready_draft_id: str
    ready_title: str
    running_session_id: str
    running_title: str
    previous_question: str
    confirm_effect: str
    reject_effect: str
    expires_at: datetime

    @property
    def expired(self) -> bool:
        return self.expires_at <= datetime.now(UTC)

    def decision_context(self) -> dict[str, str]:
        return {
            "action_type": REPLACE_RUNNING_SESSION_INTERACTION,
            "previous_question": self.previous_question,
            "confirm_effect": self.confirm_effect,
            "reject_effect": self.reject_effect,
        }


def normalize_confirmation(text: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:]+", "", text.strip().lower())


def parse_replacement_confirmation(
    text: str,
) -> Literal["confirm", "reject", "question"] | None:
    normalized = normalize_confirmation(text)
    if not normalized:
        return None
    if (
        any(mark in text for mark in ("?", "？"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "会删除什么",
                "会清理什么",
                "哪些东西",
                "还能恢复",
                "会怎么样",
                "有什么影响",
            )
        )
    ):
        return "question"
    if any(
        marker in normalized
        for marker in ("上一局不要了", "不要上一局", "旧游戏不要了")
    ):
        return "confirm"
    if any(
        marker in normalized
        for marker in (
            "不用",
            "不要",
            "算了",
            "先留着",
            "保留上一局",
            "不清理",
            "先不开",
            "不换了",
            "继续上一局",
        )
    ):
        return "reject"
    if normalized in {
        "可以",
        "可以的",
        "好",
        "好的",
        "行",
        "确认",
        "就这么办",
        "开始吧",
        "结束",
        "结束吧",
        "结束上一局",
        "结束上一局吧",
        "结束这个游戏",
        "结束这个游戏吧",
        "关掉",
        "关掉吧",
        "关掉上一局",
        "关掉上一局吧",
        "清掉",
        "清掉吧",
        "重置状态",
        "再试一次",
        "继续处理",
    } or any(
        marker in normalized
        for marker in (
            "重置状态",
            "状态重置",
            "把状态重置",
            "清理当前状态",
            "先清掉再开",
            "清理后开始",
            "清理完再开",
            "结束上一局再开",
            "结束上一局再开始",
            "结束那一局",
            "关掉那一局",
            "上一局不要了",
            "收掉上一局",
            "收好上一局",
            "把旧的收好",
            "把上一局关掉",
        )
    ):
        return "confirm"
    return None


def build_replacement_pending(
    *,
    ready_draft_id: str,
    ready_title: str,
    running_session_id: str,
    running_title: str,
) -> dict:
    previous_question = (
        f"你还有一局《{running_title}》正在进行。"
        f"要先结束并收好那一局，再开始《{ready_title}》吗？"
    )
    return {
        "ready_draft_id": ready_draft_id,
        "ready_title": ready_title,
        "running_session_id": running_session_id,
        "running_title": running_title,
        "previous_question": previous_question,
        "confirm_effect": "结束并清理上一局，然后开始新世界",
        "reject_effect": "保留上一局，新世界暂不开始",
        "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
    }


def load_replacement_pending(pending: dict | None) -> SessionReplacementPending | None:
    if (
        not pending
        or pending.get("interaction_type") != REPLACE_RUNNING_SESSION_INTERACTION
    ):
        return None
    payload = pending.get("payload_json") or {}
    try:
        ready_title = str(payload["ready_title"])
        running_title = str(payload["running_title"])
        return SessionReplacementPending(
            ready_draft_id=str(payload["ready_draft_id"]),
            ready_title=ready_title,
            running_session_id=str(payload["running_session_id"]),
            running_title=running_title,
            previous_question=str(
                payload.get("previous_question")
                or (
                    f"你还有一局《{running_title}》正在进行。"
                    f"要先结束并收好那一局，再开始《{ready_title}》吗？"
                )
            ),
            confirm_effect=str(
                payload.get("confirm_effect")
                or "结束并清理上一局，然后开始新世界"
            ),
            reject_effect=str(
                payload.get("reject_effect")
                or "保留上一局，新世界暂不开始"
            ),
            expires_at=datetime.fromisoformat(str(payload["expires_at"])),
        )
    except (KeyError, TypeError, ValueError):
        return None


def render_replacement_question(pending: SessionReplacementPending) -> str:
    return pending.previous_question
