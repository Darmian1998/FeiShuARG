from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import re
import time
from typing import Callable

from ..agents.world_compiler_agent import WorldCompilerAgent
from ..config import Settings
from ..gameplan import load_single_player_plan
from ..presentation_assets import FREE_WORLD_PRESET_ID
from ..providers.lore_search import looks_like_existing_work_reference
from ..store import Player, Store
from ..world_schema import GamePlan, WorldBrief, WorldTemplate, validate_compilation
from .deployment import DeploymentResult, WorldDeploymentService


LOGGER = logging.getLogger(__name__)


class RunningSessionConflictError(RuntimeError):
    def __init__(self, session: dict) -> None:
        self.session = session
        super().__init__("当前还有一局游戏在运行")


class WorldDraftChangedError(RuntimeError):
    pass


class WorldDraftNotReadyError(RuntimeError):
    pass


class WorldLoreGroundingRequiredError(RuntimeError):
    pass


def resolve_world_display_name(brief: WorldBrief, plan: GamePlan) -> str:
    """Resolve the setting name without asking the creative model to choose it.

    Existing-work lore usually names the work with Chinese title brackets.  A
    generated adventure title is only a fallback, and its subtitle is removed
    so labels such as ``所在世界`` do not accidentally show the episode title.
    """
    if brief.reference_lore is not None:
        for text in (brief.reference_lore.summary, brief.reference_lore.query):
            match = re.search(r"《([^》]{2,80})》", text)
            if match is not None:
                return match.group(1).strip()

    title = plan.title.strip()
    for separator in ("：", ":", "——", "—"):
        if separator in title:
            candidate = title.split(separator, 1)[0].strip()
            if len(candidate) >= 2:
                return candidate
    return brief.theme.strip()


def load_creation_conflict(store: Store, owner_open_id: str) -> dict | None:
    conflict_loader = getattr(store, "latest_creation_conflict", None)
    session = (
        conflict_loader(owner_open_id)
        if conflict_loader is not None
        else store.latest_running_session(owner_open_id)
    )
    return None if session and session.get("status") == "finished" else session


@dataclass(frozen=True)
class ConfirmationResult:
    deployment: DeploymentResult
    used_llm: bool
    llm_tokens: int


class WorldCreationOrchestrator:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        *,
        compiler: WorldCompilerAgent | None = None,
        deployment: WorldDeploymentService | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self._compiler = compiler
        self.deployment = deployment or WorldDeploymentService(settings, store)

    @property
    def compiler(self) -> WorldCompilerAgent:
        if self._compiler is None:
            self._compiler = WorldCompilerAgent(self.settings)
        return self._compiler

    def confirm(
        self,
        organizer_open_id: str,
        *,
        on_compiled: Callable[[], None] | None = None,
    ) -> ConfirmationResult:
        running_session = load_creation_conflict(self.store, organizer_open_id)
        if running_session:
            raise RunningSessionConflictError(running_session)
        draft = self.store.ready_world_draft(organizer_open_id)
        if draft is None:
            raise RuntimeError("没有等待确认的世界草稿，请先使用“模板创建”或“自由创建”")
        draft_turn_count = int(draft.get("turn_count", 0))
        if (
            draft.get("mode") == "free_description"
            and not dict(draft.get("brief_json") or {}).get("_user_hook_ready")
        ):
            raise WorldDraftNotReadyError(
                "自由创建还缺少用户明确描述的世界异常"
            )
        draft_brief = dict(draft.get("brief_json") or {})
        canonical_text = str(draft_brief.get("_canonical_text") or "")
        if (
            draft.get("mode") == "free_description"
            and getattr(
                self.settings,
                "ark_web_search_required_for_existing_works",
                False,
            )
            and looks_like_existing_work_reference(canonical_text)
            and not draft_brief.get("reference_lore")
            and draft_brief.get("_lore_search_decision") != "not_needed"
        ):
            raise WorldLoreGroundingRequiredError(
                "现成作品设定尚未完成联网资料核对"
            )

        requested_count = int(draft_brief.get("player_count", 3))
        play_mode = draft_brief.get("_play_mode")
        selected_ids = list(draft_brief.get("_selected_player_ids", []))
        single_player = play_mode == "single" or requested_count == 1

        players = self.store.consented_players(limit=6)
        organizer = next(
            (player for player in players if player.open_id == organizer_open_id), None
        )
        if organizer is None and (single_player or organizer_open_id in selected_ids):
            organizer = self.store.register_player(organizer_open_id, "发起人")
            players = [organizer, *players]
        if organizer is None:
            raise RuntimeError("发起人还没有同意加入游戏")

        if single_player:
            selected_players = [organizer]
            actual_count = 1
        elif play_mode == "multiplayer" and selected_ids:
            players_by_id = {player.open_id: player for player in players}
            missing = [open_id for open_id in selected_ids if open_id not in players_by_id]
            if missing:
                raise RuntimeError("所选成员中有人已经取消参加，请重新选择成员")
            if len(selected_ids) != requested_count:
                raise RuntimeError("组队卡片人数与世界草稿人数不一致")
            selected_players = [players_by_id[open_id] for open_id in selected_ids]
            actual_count = len(selected_players)
        elif play_mode == "multiplayer" and len(players) < requested_count:
            raise RuntimeError(
                f"你选择了 {requested_count} 人的多人体验，目前只有 {len(players)} 人报名"
            )
        elif len(players) < requested_count:
            raise RuntimeError(
                f"草稿需要 {requested_count} 人，目前只有 {len(players)} 人报名"
            )
        else:
            selected_players = [organizer] + [
                player for player in players if player.open_id != organizer_open_id
            ][: requested_count - 1]
            actual_count = requested_count

        brief_data = {
            key: value
            for key, value in draft["brief_json"].items()
            if key in WorldBrief.model_fields
        }
        if draft["mode"] == "free_description":
            # Free creation shares the deterministic rules template only. It must
            # never inherit a fixed story's scene, speakers or visual assets.
            brief_data["preset_id"] = FREE_WORLD_PRESET_ID
        else:
            preset = self.store.template_preset(str(brief_data.get("preset_id") or ""))
            if preset is not None:
                catalog = dict(preset.get("catalog_json") or {})
                brief_data.setdefault("reality_mode", catalog.get("reality_mode"))
        brief_data.update(
            brief_id=draft["draft_id"],
            template_id=brief_data.get("template_id", "three_act_mystery_v1"),
            player_count=actual_count,
        )
        brief = WorldBrief.model_validate(brief_data)
        template = self._load_template(brief.template_id)

        use_fixed_single_plan = (
            draft["mode"] == "template_enrich" and actual_count == 1
        )
        compile_started_at = time.monotonic()
        LOGGER.info(
            "world_compile.start draft_id=%s mode=%s scale=%s players=%s model=%s",
            draft["draft_id"],
            draft["mode"],
            brief.content_scale.value,
            brief.player_count,
            self.settings.llm_model,
        )
        if use_fixed_single_plan:
            plan = self._build_fixed_single_plan(brief, template)
            used_llm = False
            llm_tokens = 0
        else:
            compiled = self.compiler.compile(brief, template)
            plan = compiled.plan
            normalized_plan = plan.model_dump(mode="json")
            normalized_plan["voice_enabled"] = brief.voice_enabled
            if draft["mode"] == "free_description":
                normalized_plan["preset_id"] = FREE_WORLD_PRESET_ID
            plan = GamePlan.model_validate(normalized_plan)
            plan = validate_compilation(brief, template, plan)
            self.store.record_llm_usage(
                owner_open_id=organizer_open_id,
                draft_id=draft["draft_id"],
                agent_name="WorldCompilerAgent",
                purpose="game_plan_compile",
                model_name=self.settings.llm_model,
                input_tokens=compiled.usage.input_tokens,
                output_tokens=compiled.usage.output_tokens,
                total_tokens=compiled.usage.total_tokens,
            )
            used_llm = True
            llm_tokens = compiled.usage.total_tokens
        LOGGER.info(
            "world_compile.complete draft_id=%s used_llm=%s tokens=%s elapsed_ms=%s",
            draft["draft_id"],
            used_llm,
            llm_tokens,
            int((time.monotonic() - compile_started_at) * 1000),
        )

        latest_draft = self.store.ready_world_draft(organizer_open_id)
        if (
            latest_draft is None
            or latest_draft["draft_id"] != draft["draft_id"]
            or int(latest_draft.get("turn_count", 0)) != draft_turn_count
        ):
            raise WorldDraftChangedError("世界草稿在编译期间发生了变化")
        if on_compiled is not None:
            on_compiled()
        plan_data = plan.model_dump(mode="json")
        plan_data["world_name"] = resolve_world_display_name(brief, plan)
        plan = GamePlan.model_validate(plan_data)
        deploy_started_at = time.monotonic()
        deployed = self.deployment.deploy(
            plan_data,
            selected_players,
            organizer_open_id=organizer_open_id,
        )
        LOGGER.info(
            "world_deploy.complete draft_id=%s session_id=%s elapsed_ms=%s",
            draft["draft_id"],
            deployed.session_id,
            int((time.monotonic() - deploy_started_at) * 1000),
        )
        self.store.mark_world_draft_deployed(
            draft["draft_id"], plan_data, deployed.session_id
        )
        return ConfirmationResult(
            deployment=deployed, used_llm=used_llm, llm_tokens=llm_tokens
        )

    @staticmethod
    def _load_template(template_id: str) -> WorldTemplate:
        path = (
            Path(__file__).resolve().parents[2]
            / "content"
            / "world_templates"
            / f"{template_id}.json"
        )
        return WorldTemplate.model_validate_json(path.read_text(encoding="utf-8"))

    def _build_fixed_single_plan(
        self, brief: WorldBrief, template: WorldTemplate
    ) -> GamePlan:
        record = self.store.template_preset(brief.preset_id)
        if record is None:
            raise RuntimeError(f"没有可用的固定模板脚本：{brief.preset_id}")
        data = dict(record["single_plan_json"])
        data.update(
            brief_id=brief.brief_id,
            preset_id=brief.preset_id,
            title=brief.theme,
            premise=brief.hook,
            duration_minutes=brief.duration_minutes,
            content_scale=brief.content_scale.value,
            reality_mode=brief.reality_mode.value,
            image_enabled=brief.image_enabled,
            voice_enabled=brief.voice_enabled,
            player_count=1,
        )
        plan = GamePlan.model_validate(data)
        return validate_compilation(brief, template, plan)
