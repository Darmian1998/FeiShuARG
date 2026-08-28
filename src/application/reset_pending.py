from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from ..config import Settings
from ..store import Store
from .reset_flow import ResetFlowContext, ResetScope


RESET_CONFIRMATION_INTERACTION = "reset_confirmation"

ResetConfirmationDecision = Literal["confirm", "cancel"]


@dataclass(frozen=True)
class ResetConfirmationPending:
    confirmation_id: str
    scope: ResetScope
    clear_conversation: bool
    draft_id: str | None
    session_id: str | None
    collection_id: str | None
    previous_interaction: dict | None
    expires_at: datetime

    @property
    def expired(self) -> bool:
        return self.expires_at <= datetime.now(UTC)


def create_reset_confirmation(
    settings: Settings,
    store: Store,
    open_id: str,
    context: ResetFlowContext,
    scope: ResetScope,
    *,
    clear_conversation: bool = False,
) -> ResetConfirmationPending:
    previous = store.pending_interaction(settings.app_id, open_id)
    previous_interaction = None
    existing_confirmation = load_reset_confirmation(previous)
    if existing_confirmation is not None:
        # A new reset choice may replace an older confirmation. Keep the original
        # editor/selection pending so cancelling the newer confirmation can still
        # return to the state that existed before reset was requested.
        previous_interaction = existing_confirmation.previous_interaction
    elif previous and previous.get("interaction_type") != RESET_CONFIRMATION_INTERACTION:
        previous_interaction = {
            "interaction_type": str(previous.get("interaction_type") or ""),
            "payload_json": dict(previous.get("payload_json") or {}),
        }
    pending = ResetConfirmationPending(
        confirmation_id=uuid4().hex,
        scope=scope,
        clear_conversation=clear_conversation,
        draft_id=context.draft_id,
        session_id=(
            context.session_id
            or (
                context.reconfigurable_session_id
                if scope == ResetScope.RECONFIGURE
                else None
            )
        ),
        collection_id=context.collection_id,
        previous_interaction=previous_interaction,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    store.set_pending_interaction(
        settings.app_id,
        open_id,
        RESET_CONFIRMATION_INTERACTION,
        {
            "confirmation_id": pending.confirmation_id,
            "scope": pending.scope.value,
            "clear_conversation": pending.clear_conversation,
            "draft_id": pending.draft_id,
            "session_id": pending.session_id,
            "collection_id": pending.collection_id,
            "previous_interaction": pending.previous_interaction,
            "expires_at": pending.expires_at.isoformat(),
        },
    )
    return pending


def parse_reset_confirmation_reply(message: str) -> ResetConfirmationDecision | None:
    """Parse short replies only while a reset confirmation is pending."""
    normalized = re.sub(
        r"[\s，,。！？!?、：:；;“”\"'（）()]+",
        "",
        message.strip().lower(),
    )
    if not normalized:
        return None
    if normalized in {
        "取消",
        "取消重置",
        "不重置",
        "不要重置",
        "先不重置",
        "算了",
        "不用了",
        "保留当前内容",
        "继续编辑",
    }:
        return "cancel"
    if normalized in {
        "确认",
        "确认执行",
        "确认重置",
        "执行",
        "执行重置",
        "开始重置",
        "重置吧",
        "是的",
        "对",
        "好",
        "好的",
        "可以",
    }:
        return "confirm"
    return None


def load_reset_confirmation(pending: dict | None) -> ResetConfirmationPending | None:
    if (
        not pending
        or pending.get("interaction_type") != RESET_CONFIRMATION_INTERACTION
    ):
        return None
    payload = dict(pending.get("payload_json") or {})
    try:
        previous = payload.get("previous_interaction")
        return ResetConfirmationPending(
            confirmation_id=str(payload["confirmation_id"]),
            scope=ResetScope(str(payload["scope"])),
            clear_conversation=bool(payload.get("clear_conversation")),
            draft_id=str(payload.get("draft_id") or "") or None,
            session_id=str(payload.get("session_id") or "") or None,
            collection_id=str(payload.get("collection_id") or "") or None,
            previous_interaction=(dict(previous) if isinstance(previous, dict) else None),
            expires_at=datetime.fromisoformat(str(payload["expires_at"])),
        )
    except (KeyError, TypeError, ValueError):
        return None


def restore_previous_interaction(
    settings: Settings,
    store: Store,
    open_id: str,
    pending: ResetConfirmationPending,
) -> None:
    previous = pending.previous_interaction
    if previous and previous.get("interaction_type"):
        store.set_pending_interaction(
            settings.app_id,
            open_id,
            str(previous["interaction_type"]),
            dict(previous.get("payload_json") or {}),
        )
    else:
        store.clear_pending_interaction(settings.app_id, open_id)
