from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging

from ..config import Settings
from ..feishu import FeishuGateway
from ..store import Store


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlayerExitResult:
    exited: bool
    session_id: str | None = None
    title: str | None = None
    role_id: str | None = None
    pending_cleanup: list[str] = field(default_factory=list)


def render_player_exit_reply(result: PlayerExitResult) -> str:
    if not result.exited:
        return "你现在没有进行中的游戏。"
    if result.pending_cleanup:
        return (
            f"你已经退出《{result.title}》，场景回复也已停止。"
            "群聊或文档还有一部分没有处理完，再告诉我一次想退出就会继续处理。"
        )
    return (
        f"你已经退出《{result.title}》。机器人会继续代管你的角色，"
        "你不会再收到这局的场景私聊。"
    )


def exit_current_game(
    settings: Settings,
    open_id: str,
    *,
    store: Store | None = None,
    gateway: FeishuGateway | None = None,
) -> PlayerExitResult:
    owns_store = store is None
    store = store or Store(settings)
    gateway = gateway or FeishuGateway(settings)
    session = store.begin_player_exit(open_id)
    if session is None:
        if owns_store:
            store.close()
        return PlayerExitResult(exited=False)

    failures: list[str] = []
    try:
        for resource in store.session_resources(session["session_id"]):
            try:
                metadata = resource.get("metadata") or {}
                if isinstance(metadata, str):
                    metadata = json.loads(metadata)
                if resource["resource_type"] == "doc_permission":
                    if metadata.get("open_id") != open_id:
                        continue
                    if resource["cleanup_status"] == "cleaned":
                        continue
                    gateway.revoke_document_access(metadata["document_id"], open_id)
                    store.mark_resource_cleaned(resource["id"], "cleaned")
                elif resource["resource_type"] == "chat":
                    gateway.remove_chat_members(resource["resource_id"], [open_id])
            except Exception as exc:
                failures.append(f"{resource['resource_type']}:{exc}")
                LOGGER.warning(
                    "退出游戏资源处理失败：session_id=%s resource_type=%s error=%s",
                    session["session_id"],
                    resource["resource_type"],
                    exc,
                )

        if not failures:
            store.finish_player_exit(session["session_id"], open_id)
    finally:
        if owns_store:
            store.close()
    return PlayerExitResult(
        exited=True,
        session_id=session["session_id"],
        title=session["title"],
        role_id=session["role_id"],
        pending_cleanup=failures,
    )
