from __future__ import annotations

from threading import Lock
from uuid import uuid4

from ..model_errors import (
    friendly_usage_limit_message,
    is_model_usage_limit_error,
)


WORLD_DEPLOYMENT_INTERACTION = "world_deployment"


class DeploymentAttemptRegistry:
    """Process-local guard against duplicate background deployment attempts."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[tuple[str, str], str] = {}

    def begin(self, open_id: str, draft_id: str) -> str | None:
        key = (open_id, draft_id)
        with self._lock:
            if key in self._active:
                return None
            task_id = uuid4().hex
            self._active[key] = task_id
            return task_id

    def finish(self, open_id: str, draft_id: str, task_id: str) -> None:
        key = (open_id, draft_id)
        with self._lock:
            if self._active.get(key) == task_id:
                self._active.pop(key, None)

    def is_active(self, open_id: str, draft_id: str) -> bool:
        with self._lock:
            return (open_id, draft_id) in self._active


def build_deployment_pending(
    *,
    draft_id: str,
    task_id: str,
    title: str,
) -> dict:
    return {
        "draft_id": draft_id,
        "task_id": task_id,
        "title": title,
    }


def matches_deployment_pending(
    pending: dict | None,
    *,
    draft_id: str,
    task_id: str,
) -> bool:
    if not pending or pending.get("interaction_type") != WORLD_DEPLOYMENT_INTERACTION:
        return False
    payload = dict(pending.get("payload_json") or {})
    return (
        payload.get("draft_id") == draft_id
        and payload.get("task_id") == task_id
    )


def is_timeout_error(exc: BaseException) -> bool:
    current: BaseException | None = exc
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        name = current.__class__.__name__.casefold()
        message = str(current).casefold()
        if "timeout" in name or "timed out" in message or "超时" in message:
            return True
        current = current.__cause__ or current.__context__
    return False


def deployment_failure_text(exc: BaseException, *, stage: str) -> str:
    if is_model_usage_limit_error(exc):
        return friendly_usage_limit_message("world_compilation")
    if exc.__class__.__name__ == "WorldDraftNotReadyError":
        return (
            "⚠️ **这份世界还没有设定完整**\n\n"
            "目前只有主题，还需要说明世界正在发生什么异常，以及为什么需要玩家介入。"
            "草稿已经保留，可以返回修改。"
        )
    if exc.__class__.__name__ == "WorldLoreGroundingRequiredError":
        return (
            "⚠️ **这份原作世界还没有完成资料核对**\n\n"
            "为了避免人物、能力或势力关系与原作冲突，系统没有继续编译。"
            "请先确认火山联网搜索已经开通，再重新提交这份设定。"
        )
    if exc.__class__.__name__ == "WorldDraftChangedError":
        return (
            "⚠️ **这次开局已经停止**\n\n"
            "准备期间世界草稿发生了变化，所以旧版本没有继续部署。"
            "最新草稿还在，确认预览后可以重新开始。"
        )
    if is_timeout_error(exc):
        return (
            "⚠️ **这次没有完成开局**\n\n"
            "生成可运行世界时连接超时了。没有进入飞书资源部署，"
            "草稿仍然完整保留；稍后直接说“开始吧”就可以重试。"
        )
    if "结构化输出失败" in str(exc) or "没有提交 GamePlan" in str(exc):
        return (
            "⚠️ **这次没有完成开局**\n\n"
            "世界编译模型没有返回可校验的完整 GamePlan。系统已经自动执行结构修复重试，"
            "但仍未通过结构检查；草稿没有丢失，可以直接再次开始。"
        )
    if stage == "deploying":
        return (
            "⚠️ **这次部署没有完整完成**\n\n"
            "系统已经记录本次创建过程，草稿和资源记录仍然保留，"
            "请先检查或清理未完成资源后再重试。"
        )
    return (
        "⚠️ **这次没有完成开局**\n\n"
        "可运行世界没有生成成功，草稿仍然完整保留。稍后可以直接重试。"
    )
