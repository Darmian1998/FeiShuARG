from __future__ import annotations

import json
from dataclasses import dataclass, field

from .config import Settings
from .feishu import FeishuGateway
from .store import Store


@dataclass(frozen=True)
class ResetResult:
    session_id: str | None
    cancelled_drafts: int
    cleaned_resources: int
    dissolved_chats: int = 0
    deleted_documents: int = 0
    sessions_cleaned: int = 0
    failed_resources: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.failed_resources


def _cleanup_session(
    owner_open_id: str,
    session_id: str,
    *,
    store: Store,
    gateway: FeishuGateway,
    allowed_statuses: set[str] | None = None,
) -> ResetResult:
    session = store.session_by_id(session_id)
    if session is None or session.get("owner_open_id") != owner_open_id:
        raise RuntimeError("没有找到这局游戏，或这局不属于当前发起人")
    if allowed_statuses is not None and session.get("status") not in allowed_statuses:
        raise RuntimeError("这局游戏当前状态不允许执行这项清理")

    cleaned = 0
    dissolved_chats = 0
    deleted_documents = 0
    failed: list[str] = []
    for resource in store.session_resources(session_id):
        if resource["cleanup_status"] == "cleaned":
            continue
        try:
            resource_type = resource["resource_type"]
            if resource_type == "chat_tab":
                metadata = resource["metadata"]
                if isinstance(metadata, str):
                    metadata = json.loads(metadata)
                gateway.delete_chat_tabs(
                    metadata["chat_id"],
                    [str(resource["resource_id"])],
                )
            elif resource_type == "doc_permission":
                metadata = resource["metadata"]
                if isinstance(metadata, str):
                    metadata = json.loads(metadata)
                gateway.revoke_document_access(
                    metadata["document_id"], metadata["open_id"]
                )
            elif resource_type == "docx":
                gateway.delete_document(resource["resource_id"])
                deleted_documents += 1
            elif resource_type == "chat":
                gateway.delete_chat(resource["resource_id"])
                dissolved_chats += 1
            # Messages and images are removed with their parent chat.
            store.mark_resource_cleaned(resource["id"], "cleaned")
            cleaned += 1
        except RuntimeError as exc:
            failed.append(f"{resource['resource_type']}:{exc}")
            store.mark_resource_cleaned(resource["id"], "failed")

    store.mark_session_cleaned(
        session_id,
        "cleanup_failed" if failed else "reset",
    )
    return ResetResult(
        session_id=session_id,
        cancelled_drafts=0,
        cleaned_resources=cleaned,
        dissolved_chats=dissolved_chats,
        deleted_documents=deleted_documents,
        sessions_cleaned=1,
        failed_resources=failed,
    )


def reset_current_state(
    settings: Settings,
    owner_open_id: str,
    *,
    store: Store | None = None,
    gateway: FeishuGateway | None = None,
    preserve_drafts: bool = False,
    preserve_pending: bool = False,
) -> ResetResult:
    owns_store = store is None
    store = store or Store(settings)
    gateway = gateway or FeishuGateway(settings)
    cancelled_drafts = (
        0 if preserve_drafts else store.cancel_world_drafts(owner_open_id)
    )
    if not preserve_pending:
        store.clear_pending_interaction(settings.app_id, owner_open_id)
    session = store.latest_running_session(owner_open_id)
    if session is None:
        if owns_store:
            store.close()
        return ResetResult(
            session_id=None,
            cancelled_drafts=cancelled_drafts,
            cleaned_resources=0,
        )

    try:
        result = _cleanup_session(
            owner_open_id,
            str(session["session_id"]),
            store=store,
            gateway=gateway,
        )
    finally:
        if owns_store:
            store.close()
    return ResetResult(
        session_id=result.session_id,
        cancelled_drafts=cancelled_drafts,
        cleaned_resources=result.cleaned_resources,
        dissolved_chats=result.dissolved_chats,
        deleted_documents=result.deleted_documents,
        sessions_cleaned=result.sessions_cleaned,
        failed_resources=result.failed_resources,
    )


def reset_all_owned_games(
    settings: Settings,
    owner_open_id: str,
    *,
    store: Store | None = None,
    gateway: FeishuGateway | None = None,
) -> ResetResult:
    """Clean every game owned by one user, including finished games."""
    owns_store = store is None
    store = store or Store(settings)
    gateway = gateway or FeishuGateway(settings)
    cancelled_drafts = store.cancel_world_drafts(owner_open_id)
    store.clear_pending_interaction(settings.app_id, owner_open_id)
    sessions = store.all_sessions_for_owner(owner_open_id)
    cleaned_resources = 0
    dissolved_chats = 0
    deleted_documents = 0
    sessions_cleaned = 0
    failed: list[str] = []
    try:
        for session in sessions:
            session_id = str(session["session_id"])
            try:
                result = _cleanup_session(
                    owner_open_id,
                    session_id,
                    store=store,
                    gateway=gateway,
                )
            except RuntimeError as exc:
                failed.append(f"{session_id}:{exc}")
                continue
            cleaned_resources += result.cleaned_resources
            dissolved_chats += result.dissolved_chats
            deleted_documents += result.deleted_documents
            sessions_cleaned += result.sessions_cleaned
            failed.extend(f"{session_id}:{item}" for item in result.failed_resources)
    finally:
        if owns_store:
            store.close()
    return ResetResult(
        session_id=None,
        cancelled_drafts=cancelled_drafts,
        cleaned_resources=cleaned_resources,
        dissolved_chats=dissolved_chats,
        deleted_documents=deleted_documents,
        sessions_cleaned=sessions_cleaned,
        failed_resources=failed,
    )


def cleanup_running_session_for_replacement(
    settings: Settings,
    owner_open_id: str,
    *,
    store: Store | None = None,
    gateway: FeishuGateway | None = None,
) -> ResetResult:
    return reset_current_state(
        settings,
        owner_open_id,
        store=store,
        gateway=gateway,
        preserve_drafts=True,
        preserve_pending=True,
    )


def cleanup_finished_session(
    settings: Settings,
    owner_open_id: str,
    session_id: str,
    *,
    store: Store | None = None,
    gateway: FeishuGateway | None = None,
) -> ResetResult:
    """Clean one named historical session without touching current state."""
    owns_store = store is None
    store = store or Store(settings)
    gateway = gateway or FeishuGateway(settings)
    try:
        session = store.session_by_id(session_id)
        if session is None or session.get("owner_open_id") != owner_open_id:
            raise RuntimeError("没有找到这局已结束的游戏")
        if session.get("status") != "finished":
            raise RuntimeError("只能从这里清理已结束的历史游戏")
        return _cleanup_session(
            owner_open_id,
            session_id,
            store=store,
            gateway=gateway,
            allowed_statuses={"finished"},
        )
    finally:
        if owns_store:
            store.close()


def cleanup_latest_session() -> None:
    settings = Settings.load()
    store = Store(settings)
    player = store.latest_consented_player()
    store.close()
    if player is None:
        print("没有已登记玩家。")
        return
    result = reset_current_state(settings, player.open_id)
    if result.session_id is None:
        print("没有待清理会话。")
    elif result.success:
        print("清理完成。")
    else:
        print("部分清理失败，可安全重试：")
        for failure in result.failed_resources:
            print(failure)


if __name__ == "__main__":
    cleanup_latest_session()
