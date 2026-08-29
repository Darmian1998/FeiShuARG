from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum

from ..commands import is_restart_game_request, is_reset_conversation_request
from ..config import Settings
from ..store import Store


class ResetScope(str, Enum):
    STORY = "story"
    CONFIG = "config"
    DRAFT = "draft"
    GAME = "game"
    RESTART = "restart"
    RECONFIGURE = "reconfigure"
    CONVERSATION = "conversation"
    ALL_GAMES = "all_games"
    UNCLEAR = "unclear"


@dataclass(frozen=True)
class ResetIntent:
    scope: ResetScope
    explicit: bool
    also_clear_conversation: bool = False


@dataclass(frozen=True)
class ResetFlowContext:
    open_id: str
    pending_type: str | None
    collection_id: str | None
    draft_id: str | None
    draft_mode: str | None
    draft_stage: str | None
    session_id: str | None
    session_title: str | None
    session_owner_open_id: str | None
    session_player_count: int | None
    is_session_owner: bool
    is_admin: bool
    reconfigurable_session_id: str | None = None
    owned_session_count: int = 0

    @property
    def has_story_editor(self) -> bool:
        return self.pending_type == "free_description_input"

    @property
    def has_draft(self) -> bool:
        return self.draft_id is not None or self.pending_type is not None

    @property
    def has_session(self) -> bool:
        return self.session_id is not None

    @property
    def can_reconfigure(self) -> bool:
        return self.reconfigurable_session_id is not None


def _normalize(text: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:]+", "", text.strip().lower())


def parse_reset_intent(text: str) -> ResetIntent | None:
    normalized = _normalize(text).rstrip("吧啊呢呀啦了哦")
    if not normalized:
        return None
    if (
        normalized.startswith(("怎么", "如何", "为什么", "能不能", "是否"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "不要重置",
                "不想重置",
                "别重置",
                "不要清空",
                "别清空",
            )
        )
    ):
        return None

    conversation_requested = is_reset_conversation_request(text)

    def result(scope: ResetScope, *, explicit: bool = True) -> ResetIntent:
        return ResetIntent(
            scope,
            explicit=explicit,
            also_clear_conversation=(
                conversation_requested and scope != ResetScope.CONVERSATION
            ),
        )

    if any(
        marker in normalized
        for marker in (
            "重新选进度",
            "重选进度",
            "重新选择进度",
            "重新选内容量",
            "重选内容量",
            "重新选择内容量",
            "重新选轻量",
            "重新选完整",
            "重新选丰富",
            "调整内容量重新开始",
        )
    ):
        return result(ResetScope.RECONFIGURE)

    total_reset_requested = (
        "重置" in normalized
        and any(
            marker in normalized
            for marker in (
                "所有状态",
                "全部状态",
                "所有内容",
                "全部内容",
                "所有游戏",
                "全部游戏",
                "一切",
                "所有都",
                "全部都",
            )
        )
    )
    if total_reset_requested:
        return result(ResetScope.ALL_GAMES)

    if is_restart_game_request(text) or any(
        marker in normalized
        for marker in (
            "重新开始本局",
            "整局重新开始",
            "同一局从头开始",
            "全部重来",
            "全部重新开始",
            "从头重新开始",
        )
    ):
        return result(ResetScope.RESTART)
    if any(
        marker in normalized
        for marker in (
            "清空当前故事",
            "清空故事",
            "重置故事",
            "重新写故事",
            "清空世界描述",
            "重置世界描述",
            "重新写世界描述",
        )
    ):
        return result(ResetScope.STORY)
    if any(
        marker in normalized
        for marker in (
            "重置本局设置",
            "重置游戏设置",
            "重置配置",
            "重新设置人数",
            "重新选择人数",
            "重新选择本局设置",
            "重选本局设置",
        )
    ):
        return result(ResetScope.CONFIG)
    if any(
        marker in normalized
        for marker in (
            "重置草稿",
            "清空草稿",
            "放弃当前草稿",
            "放弃本次创建",
            "重置创建流程",
            "重置整个创建",
            "重新开始创建",
        )
    ):
        return result(ResetScope.DRAFT)
    if any(
        marker in normalized
        for marker in (
            "重置整个游戏",
            "重置整个游戏状态",
            "重置整局",
            "重置游戏",
            "重置这局",
            "重置本局",
            "重置状态",
            "状态重置",
            "重置当前状态",
            "重置一下状态",
            "把状态重置",
            "清理当前状态",
            "清空当前状态",
            "清理状态",
            "清空状态",
            "结束并清理这局",
            "结束这局并清理",
            "彻底结束并清理",
            "清空整个游戏",
        )
    ) or (
        "重置" in normalized
        and any(marker in normalized for marker in ("退出", "结束", "清理整局"))
    ):
        return result(ResetScope.GAME)
    if conversation_requested:
        return result(ResetScope.CONVERSATION)
    if normalized in {
        "重置",
        "重置一下",
        "请重置",
        "帮我重置",
        "我想重置",
        "清空一下",
        "清理",
        "清理一下",
    }:
        return result(ResetScope.UNCLEAR, explicit=False)
    if re.match(
        r"^(?:(?:我想|我要|请|麻烦|帮我|把)?"
        r"(?:全部|所有|当前|这个|这局|本局)?"
        r"(?:重置|清空|清理|重新开始|从头开始|恢复初始|归零))",
        normalized,
    ):
        return result(ResetScope.UNCLEAR, explicit=False)
    return None


def load_reset_flow_context(
    settings: Settings,
    store: Store,
    open_id: str,
) -> ResetFlowContext:
    pending = store.pending_interaction(settings.app_id, open_id)
    payload = dict(pending.get("payload_json") or {}) if pending else {}
    draft = store.active_world_draft(open_id)
    lifecycle_loader = getattr(store, "lifecycle_session_context", None)
    session = lifecycle_loader(open_id) if lifecycle_loader is not None else None
    if session is None:
        session = store.latest_running_session(open_id)
    raw_plan = session.get("game_plan") if session else None
    plan = dict(raw_plan) if isinstance(raw_plan, dict) else {}
    if isinstance(raw_plan, str):
        try:
            plan = json.loads(raw_plan)
        except ValueError:
            plan = {}
    brief = dict(draft.get("brief_json") or {}) if draft else {}
    latest_loader = getattr(store, "latest_session_for_owner", None)
    latest_owned = latest_loader(open_id) if latest_loader is not None else None
    all_sessions_loader = getattr(store, "all_sessions_for_owner", None)
    owned_session_count = (
        len(all_sessions_loader(open_id))
        if all_sessions_loader is not None
        else (1 if latest_owned is not None else 0)
    )
    return ResetFlowContext(
        open_id=open_id,
        pending_type=str(pending.get("interaction_type")) if pending else None,
        collection_id=str(payload.get("collection_id") or "") or None,
        draft_id=str(draft.get("draft_id") or "") or None if draft else None,
        draft_mode=str(draft.get("mode") or "") or None if draft else None,
        draft_stage=str(brief.get("_stage") or "") or None,
        session_id=str(session.get("session_id") or "") or None if session else None,
        session_title=str(session.get("title") or "") or None if session else None,
        session_owner_open_id=(
            str(session.get("owner_open_id") or "") or None if session else None
        ),
        session_player_count=(int(plan.get("player_count") or 0) or None),
        is_session_owner=bool(session and session.get("owner_open_id") == open_id),
        is_admin=store.system_role(settings.app_id, open_id) == "admin",
        reconfigurable_session_id=(
            str(latest_owned.get("session_id") or "") or None
            if latest_owned
            else None
        ),
        owned_session_count=owned_session_count,
    )


def available_reset_scopes(context: ResetFlowContext) -> tuple[ResetScope, ...]:
    scopes: list[ResetScope] = []
    if context.has_story_editor or context.draft_mode == "free_description":
        scopes.append(ResetScope.STORY)
    if context.has_draft and context.draft_stage in {"mode_select", "config", "preview"}:
        scopes.append(ResetScope.CONFIG)
    if context.has_draft:
        scopes.append(ResetScope.DRAFT)
    if context.has_session:
        if context.is_session_owner and context.session_player_count == 1:
            scopes.append(ResetScope.RESTART)
        if context.is_session_owner or context.is_admin:
            scopes.append(ResetScope.GAME)
    if context.owned_session_count and (
        context.is_admin or context.is_session_owner
    ):
        scopes.append(ResetScope.ALL_GAMES)
    elif context.is_admin and context.has_draft:
        scopes.append(ResetScope.ALL_GAMES)
    if (
        context.can_reconfigure
        and context.draft_id is None
        and context.pending_type in {None, "reset_confirmation"}
    ):
        scopes.append(ResetScope.RECONFIGURE)
    scopes.append(ResetScope.CONVERSATION)
    return tuple(dict.fromkeys(scopes))


def reset_scope_requires_confirmation(scope: ResetScope) -> bool:
    return scope in {
        ResetScope.STORY,
        ResetScope.DRAFT,
        ResetScope.GAME,
        ResetScope.RESTART,
        ResetScope.RECONFIGURE,
        ResetScope.ALL_GAMES,
    }


def effective_reset_scope(
    context: ResetFlowContext,
    scope: ResetScope,
) -> ResetScope:
    if scope == ResetScope.GAME and not context.has_session and context.has_draft:
        return ResetScope.DRAFT
    if scope == ResetScope.RESTART and not context.has_session and context.has_draft:
        return ResetScope.DRAFT
    if scope == ResetScope.RECONFIGURE and not context.can_reconfigure and context.has_draft:
        return ResetScope.CONFIG
    return scope
