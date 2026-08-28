from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Callable

from ..cleanup import ResetResult, reset_current_state
from ..commands import LifecycleRequest
from ..config import Settings
from ..feishu import FeishuGateway
from ..scene_language import scene_aliases
from ..store import Store
from .player_exit import (
    PlayerExitResult,
    exit_current_game,
    render_player_exit_reply,
)


@dataclass(frozen=True)
class LifecycleOutcome:
    text: str
    reset_performed: bool = False
    exited: bool = False
    conversation_rows_cleared: int = 0


def clear_active_creation_conversation(store: Store, open_id: str) -> int:
    load_draft = getattr(store, "active_world_draft", None)
    update_draft = getattr(store, "update_world_draft", None)
    if load_draft is None or update_draft is None:
        return 0
    draft = load_draft(open_id)
    if draft is None:
        return 0
    conversation = list(draft.get("conversation_json") or [])
    brief = dict(draft.get("brief_json") or {})
    brief.pop("_creation_convergence", None)
    brief.pop("_low_progress_count", None)
    update_draft(
        draft["draft_id"],
        status=draft["status"],
        turn_count=0,
        brief=brief,
        conversation=[],
        last_question=None,
    )
    return len(conversation)


def lifecycle_action_labels(request: LifecycleRequest) -> tuple[str, ...]:
    labels: list[str] = []
    if request.exit_game:
        labels.append("退出当前游戏或创建流程")
    if request.reset_state:
        labels.append("重置并清理游戏状态")
    if request.reset_conversation:
        labels.append("让机器人忘记之前的聊天内容")
    return tuple(labels)


def render_lifecycle_progress(request: LifecycleRequest) -> str:
    if request.exit_game and request.reset_state:
        return "好，我先让你离开这一局，再把临时群和线索一起收好。给我一点时间…"
    if request.reset_state:
        return "好，这一局我们先收起来。我正在解散临时群、撤回线索权限…"
    if request.exit_game and request.reset_conversation:
        return "明白。我先替你离开这一局，之后也不再参考先前的聊天内容…"
    if request.exit_game:
        return "好，我先替你离开这一局，处理好后马上告诉你。"
    if request.reset_conversation:
        return "明白，之后我不再参考先前的聊天内容，我们从现在重新聊。"
    return "好，我来处理。稍等我一下…"


def render_lifecycle_result(
    request: LifecycleRequest,
    outcome: LifecycleOutcome,
) -> str:
    labels = lifecycle_action_labels(request)
    action_summary = "、".join(labels)
    return f"✅ **处理好了**\n\n你刚才说的“{action_summary}”已经完成。\n\n{outcome.text}"


def build_lifecycle_decision_context(
    settings: Settings,
    store: Store,
    open_id: str,
    recent_dialog: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    load_context = getattr(store, "lifecycle_session_context", None)
    session = load_context(open_id) if load_context is not None else None
    if session is None:
        scene = store.private_scene_context(open_id)
        owned = store.latest_running_session(open_id)
        session = scene or owned
    role = store.system_role(settings.app_id, open_id)
    known_scene_names: list[str] = []
    if session:
        game_plan = session.get("game_plan") or {}
        if isinstance(game_plan, str):
            try:
                game_plan = json.loads(game_plan)
            except ValueError:
                game_plan = {}
        if not isinstance(game_plan, dict):
            game_plan = {}
        known_scene_names = [
            str(location.get("name") or "")
            for location in game_plan.get("locations", [])
            if location.get("name")
        ]
    last_user_message = ""
    last_system_result = ""
    dialog = list(recent_dialog or [])
    for index in range(len(dialog) - 1, -1, -1):
        item = dialog[index]
        if (
            item.get("role") == "assistant"
            and item.get("intent") in {"exit_game", "system_lifecycle"}
        ):
            last_system_result = item.get("content", "")[:180]
            if index > 0 and dialog[index - 1].get("role") == "user":
                last_user_message = dialog[index - 1].get("content", "")[:120]
            break
    return {
        "context_kind": "system_lifecycle",
        "has_running_session": session is not None,
        "session_title": str(session.get("title") or "") if session else "",
        "participant_status": (
            str(session.get("participant_status") or "active")
            if session
            else "none"
        ),
        "known_scene_names": known_scene_names,
        "known_scene_aliases": sorted(
            {
                alias
                for name in known_scene_names
                for alias in scene_aliases(name, known_scene_names)
            }
        ),
        "is_session_organizer": bool(
            session and session.get("owner_open_id") == open_id
        ),
        "requester_system_role": role,
        "action_effects": {
            "EXIT": "只退出当前用户的角色，不结束其他玩家的游戏",
            "RESET_STATE": "结束并清理共享 Session、临时群、文档和权限",
            "RESET_CONVERSATION": "只清空当前用户的对话上下文，不改变共享 Session",
        },
        "permission_rule": (
            "识别用户请求的全部动作；RESET_STATE 是否允许由 Workflow 根据管理员权限判断"
        ),
        "previous_system_user_message": last_user_message,
        "previous_system_result": last_system_result,
    }


def _render_reset_result(result: ResetResult) -> str:
    if not result.success:
        return (
            "状态已经开始清理，但还有一部分没有处理完。"
            "记录都还在，可以继续安全重试。"
        )
    if result.session_id is None and result.cancelled_drafts == 0:
        return "现在没有需要结束或清理的游戏。"
    details: list[str] = []
    if result.dissolved_chats:
        details.append("旧游戏群已解散")
    if result.deleted_documents:
        details.append(f"{result.deleted_documents} 份临时文档已删除")
    if result.cancelled_drafts:
        details.append(f"{result.cancelled_drafts} 个未完成草稿已取消")
    if not details:
        details.append(f"{result.cleaned_resources} 个临时资源已清理")
    client_note = (
        "飞书可能仍在消息列表保留只读历史，但旧群已经没有成员，也不会继续接收游戏内容。"
        if result.dissolved_chats
        else ""
    )
    return "已经收好了。" + "；".join(details) + "。" + client_note


def execute_lifecycle_request(
    settings: Settings,
    store: Store,
    gateway: FeishuGateway,
    open_id: str,
    request: LifecycleRequest,
    *,
    reset_fn: Callable[..., ResetResult] = reset_current_state,
    exit_fn: Callable[..., PlayerExitResult] = exit_current_game,
) -> LifecycleOutcome:
    scene = store.private_scene_context(open_id)
    load_lifecycle_context = getattr(store, "lifecycle_session_context", None)
    lifecycle_session = (
        load_lifecycle_context(open_id)
        if load_lifecycle_context is not None
        else None
    )
    owned_session = store.latest_running_session(open_id)
    has_running_game = (
        scene is not None
        or lifecycle_session is not None
        or owned_session is not None
    )
    is_admin = store.system_role(settings.app_id, open_id) == "admin"
    reset_denied = request.reset_state and has_running_game and not is_admin

    messages: list[str] = []
    reset_performed = False
    exited = False

    if request.reset_state and not reset_denied:
        target_owner = (
            str(
                (scene or lifecycle_session or owned_session or {}).get(
                    "owner_open_id"
                )
                or open_id
            )
            if has_running_game
            else open_id
        )
        reset_result = reset_fn(
            settings,
            target_owner,
            store=store,
            gateway=gateway,
        )
        reset_performed = True
        messages.append(_render_reset_result(reset_result))

    if request.exit_game and not reset_performed:
        if scene is not None:
            exit_result = exit_fn(
                settings,
                open_id,
                store=store,
                gateway=gateway,
            )
            exited = exit_result.exited
            messages.append(render_player_exit_reply(exit_result))
        else:
            active_draft = store.active_world_draft(open_id)
            if active_draft is not None:
                cancelled = store.cancel_world_drafts(open_id)
                store.clear_pending_interaction(settings.app_id, open_id)
                exited = bool(cancelled)
                messages.append(
                    "创建流程已经取消。"
                    if cancelled
                    else "现在没有进行中的游戏或创建流程。"
                )
            else:
                messages.append("你现在没有进行中的游戏。")

    if reset_denied:
        messages.append(
            "运行中的游戏只能由系统管理员重置；这次没有修改本局状态。"
        )

    conversation_rows_cleared = 0
    if request.reset_conversation:
        conversation_rows_cleared = store.clear_dialog_memory(
            settings.app_id,
            open_id,
        )
        conversation_rows_cleared += clear_active_creation_conversation(
            store,
            open_id,
        )
        messages.append(
            "之后我不会再参考你先前的聊天内容；飞书里已经发送的消息仍然保留，"
            "当前故事、草稿和游戏进度也没有改变。"
        )

    return LifecycleOutcome(
        text="\n\n".join(message for message in messages if message),
        reset_performed=reset_performed,
        exited=exited,
        conversation_rows_cleared=conversation_rows_cleared,
    )
