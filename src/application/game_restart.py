from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from ..cleanup import ResetResult, reset_current_state
from ..config import Settings
from ..feishu import FeishuGateway
from ..presentation_assets import FREE_WORLD_PRESET_ID
from ..store import Store
from ..world_schema import GamePlan
from .deployment import DeploymentResult, WorldDeploymentService


@dataclass(frozen=True)
class GameRestartPlan:
    source_session_id: str
    title: str
    game_plan: dict


@dataclass(frozen=True)
class GameRestartResult:
    cleanup: ResetResult
    deployment: DeploymentResult
    reused_resources: bool = False


@dataclass(frozen=True)
class GameReconfigurePlan:
    source_session_id: str
    title: str
    mode: str
    brief: dict


@dataclass(frozen=True)
class GameReconfigureResult:
    cleanup: ResetResult
    draft_id: str


def prepare_game_restart(store: Store, owner_open_id: str) -> GameRestartPlan:
    session = store.latest_session_for_owner(owner_open_id)
    if session is None:
        raise RuntimeError("还没有可以重新开始的上一局游戏")
    old_plan = GamePlan.model_validate(session["game_plan"])
    if old_plan.player_count != 1:
        raise RuntimeError("多人游戏需要重新确认参与成员，暂时不能直接原样重开")

    # Replay must use the exact validated plan that produced the reusable
    # documents, images and audio.  Pulling a newer template here could make the
    # preserved assets disagree with the restarted story.
    plan_data = old_plan.model_dump(mode="json")
    plan_data["brief_id"] = uuid4().hex

    return GameRestartPlan(
        source_session_id=str(session["session_id"]),
        title=str(session["title"]),
        game_plan=plan_data,
    )


def prepare_game_reconfigure(store: Store, owner_open_id: str) -> GameReconfigurePlan:
    session = store.latest_session_for_owner(owner_open_id)
    if session is None:
        raise RuntimeError("还没有可以保留设定并重新配置的上一局游戏")
    old_plan = GamePlan.model_validate(session["game_plan"])
    if old_plan.player_count != 1:
        raise RuntimeError("多人游戏需要重新选择参与成员，暂时不能从这里直接重配")
    source_draft = store.world_draft_for_session(str(session["session_id"]))
    if source_draft is not None:
        brief = dict(source_draft.get("brief_json") or {})
        mode = str(source_draft.get("mode") or "free_description")
    else:
        brief = {
            "template_id": old_plan.template_id,
            "preset_id": old_plan.preset_id,
            "theme": old_plan.title,
            "hook": old_plan.premise,
            "reality_mode": old_plan.reality_mode.value,
            "image_enabled": old_plan.image_enabled,
            "voice_enabled": old_plan.voice_enabled,
            "player_count": 1,
            "_play_mode": "single",
            "_selected_player_ids": [owner_open_id],
            "_user_hook_ready": True,
        }
        mode = (
            "free_description"
            if old_plan.preset_id == FREE_WORLD_PRESET_ID
            else "template_enrich"
        )
    for field in (
        "content_scale",
        "duration_minutes",
        "_creation_convergence",
        "_low_progress_count",
        "_return_to_preview_after_creative",
    ):
        brief.pop(field, None)
    brief.update(
        _stage="config",
        _play_mode="single",
        _selected_player_ids=[owner_open_id],
        player_count=1,
    )
    return GameReconfigurePlan(
        source_session_id=str(session["session_id"]),
        title=str(session["title"]),
        mode=mode,
        brief=brief,
    )


def reconfigure_single_game(
    settings: Settings,
    store: Store,
    gateway: FeishuGateway,
    owner_open_id: str,
    plan: GameReconfigurePlan,
) -> GameReconfigureResult:
    cleanup = reset_current_state(
        settings,
        owner_open_id,
        store=store,
        gateway=gateway,
        preserve_drafts=True,
        preserve_pending=True,
    )
    if not cleanup.success:
        raise RuntimeError("旧游戏还有资源没有清理完成，暂时不能重新选择内容量")
    draft_id = uuid4().hex
    store.create_world_draft(
        draft_id,
        owner_open_id,
        plan.mode,
        dict(plan.brief),
        conversation=[],
    )
    return GameReconfigureResult(cleanup=cleanup, draft_id=draft_id)


def restart_single_game(
    settings: Settings,
    store: Store,
    gateway: FeishuGateway,
    owner_open_id: str,
    restart_plan: GameRestartPlan,
) -> GameRestartResult:
    current = store.latest_running_session(owner_open_id)
    if current is not None and current["session_id"] != restart_plan.source_session_id:
        raise RuntimeError("当前游戏已经变化，请按最新一局重新发起")

    players = store.consented_players(limit=50)
    player = next(
        (item for item in players if item.open_id == owner_open_id),
        None,
    )
    if player is None:
        player = store.register_player(owner_open_id, "玩家")
    deployment_service = WorldDeploymentService(
        settings,
        store,
        gateway=gateway,
    )
    plan = GamePlan.model_validate(restart_plan.game_plan)
    if deployment_service.can_replay(restart_plan.source_session_id, plan):
        cancelled_drafts = store.cancel_world_drafts(owner_open_id)
        store.clear_pending_interaction(settings.app_id, owner_open_id)
        deployment = deployment_service.replay(
            restart_plan.source_session_id,
            restart_plan.game_plan,
            player,
            organizer_open_id=owner_open_id,
        )
        return GameRestartResult(
            cleanup=ResetResult(
                session_id=restart_plan.source_session_id,
                cancelled_drafts=cancelled_drafts,
                cleaned_resources=0,
                dissolved_chats=1,
            ),
            deployment=deployment,
            reused_resources=True,
        )
    raise RuntimeError(
        "上一局的场景图或线索文档已经被清理，不能在不重新生成资源的前提下重开。"
        "当前状态没有继续变化；请重新创建一局。"
    )
