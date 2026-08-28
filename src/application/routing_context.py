from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


ROUTING_CONTEXT_INTERACTION = "routing_context"
DOMAIN_SCOPE_MARKERS = (
    "游戏",
    "剧情",
    "世界",
    "角色",
    "npc",
    "线索",
    "场景",
    "剧本",
    "设定",
)
EXPLICIT_RECLASSIFICATION_MARKERS = (
    "我是说",
    "我指的是",
    "我的意思是",
    "说的是",
    "游戏里的",
    "剧情里的",
    "世界里的",
    "作为",
)


@dataclass(frozen=True)
class RoutingContext:
    phase: str
    domain_key: str
    intent: str
    user_message: str
    assistant_reply: str
    promotion_policy: str

    def as_dialog(self) -> list[dict[str, str]]:
        return [
            {"role": "user", "content": self.user_message},
            {
                "role": "assistant",
                "content": self.assistant_reply,
                "intent": self.intent,
            },
        ]

    def promote(self, current_message: str) -> str:
        return (
            f"上一条待确认的消息：{self.user_message}\n"
            f"用户当前澄清：{current_message.strip()}"
        )

    def should_promote(self, current_message: str) -> bool:
        if self.promotion_policy != "explicit":
            return False
        normalized = current_message.strip().lower()
        return any(
            marker in normalized for marker in EXPLICIT_RECLASSIFICATION_MARKERS
        ) and any(marker in normalized for marker in DOMAIN_SCOPE_MARKERS)


def load_routing_context(
    store,
    *,
    app_id: str,
    open_id: str,
    phase: str,
    domain_key: str,
) -> RoutingContext | None:
    pending = store.pending_interaction(app_id, open_id)
    if not pending or pending.get("interaction_type") != ROUTING_CONTEXT_INTERACTION:
        return None
    payload = pending.get("payload_json") or {}
    expires_at = payload.get("expires_at")
    if expires_at:
        try:
            if datetime.fromisoformat(str(expires_at)) <= datetime.now(UTC):
                store.clear_pending_interaction(app_id, open_id)
                return None
        except ValueError:
            store.clear_pending_interaction(app_id, open_id)
            return None
    if payload.get("phase") != phase or payload.get("domain_key") != domain_key:
        return None
    user_message = str(payload.get("user_message") or "").strip()
    if not user_message:
        return None
    return RoutingContext(
        phase=phase,
        domain_key=domain_key,
        intent=str(payload.get("intent") or "unclear"),
        user_message=user_message,
        assistant_reply=str(payload.get("assistant_reply") or "").strip(),
        promotion_policy=str(
            payload.get("promotion_policy")
            or (
                "explicit"
                if str(payload.get("intent") or "") in {"external", "unclear"}
                else "never"
            )
        ),
    )


def remember_routing_context(
    store,
    *,
    app_id: str,
    open_id: str,
    phase: str,
    domain_key: str,
    intent: str,
    user_message: str,
    assistant_reply: str,
    promotion_policy: str | None = None,
) -> bool:
    pending = store.pending_interaction(app_id, open_id)
    if pending and pending.get("interaction_type") != ROUTING_CONTEXT_INTERACTION:
        return False
    store.set_pending_interaction(
        app_id,
        open_id,
        ROUTING_CONTEXT_INTERACTION,
        {
            "phase": phase,
            "domain_key": domain_key,
            "intent": intent,
            "user_message": user_message.strip()[:800],
            "assistant_reply": assistant_reply.strip()[:800],
            "promotion_policy": promotion_policy
            or ("explicit" if intent in {"external", "unclear"} else "never"),
            "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
        },
    )
    return True


def clear_routing_context(store, *, app_id: str, open_id: str) -> None:
    pending = store.pending_interaction(app_id, open_id)
    if pending and pending.get("interaction_type") == ROUTING_CONTEXT_INTERACTION:
        store.clear_pending_interaction(app_id, open_id)
