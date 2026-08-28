from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..world_schema import GamePlan
from .play_mode_policy import PlayModePolicy
from .runtime_affordances import RuntimeAffordanceService


class DeliveryAudience(StrEnum):
    PUBLIC_GROUP = "public_group"
    PLAYER_PRIVATE = "player_private"
    ADMIN_PRIVATE = "admin_private"


@dataclass(frozen=True)
class PublicRuntimeProjection:
    phase: str
    committed_clue_ids: frozenset[str]
    completed_timed_events: frozenset[str]

    @classmethod
    def from_runtime(cls, runtime: dict) -> "PublicRuntimeProjection":
        state = runtime.get("state_variables") or {}
        return cls(
            phase=str(state.get("phase", "act_1")),
            committed_clue_ids=frozenset(
                set(runtime.get("committed_clue_ids") or [])
                | set(runtime.get("public_clue_ids") or [])
            ),
            completed_timed_events=frozenset(
                runtime.get("completed_timed_events") or []
            ),
        )


class AudienceProjectionService:
    """Build channel-specific copy from an explicit, minimum data projection."""

    @staticmethod
    def _act(plan: GamePlan, phase: str):
        if phase == "ended":
            return plan.acts[-1]
        return next((item for item in plan.acts if item.id == phase), plan.acts[0])

    @staticmethod
    def _safe_public_text(
        plan: GamePlan,
        projection: PublicRuntimeProjection,
        text: str,
    ) -> str:
        safe = text.strip()
        for clue in plan.clues:
            if clue.id not in projection.committed_clue_ids:
                safe = safe.replace(f"《{clue.title}》", "一条尚未公开的记录")
                safe = safe.replace(clue.title, "尚未公开的记录")
        for role in plan.roles:
            safe = safe.replace(role.secret, "尚未公开的角色信息")
        return safe

    def public_next_prompt(self, plan: GamePlan, runtime: dict) -> str | None:
        projection = PublicRuntimeProjection.from_runtime(runtime)
        single_group = PlayModePolicy.from_plan(plan).allows_group_gameplay()
        if projection.phase == "ended":
            return None
        if single_group:
            steps = RuntimeAffordanceService().next_steps(
                plan,
                runtime,
                plan.roles[0].id,
            )
            if steps:
                return "\n".join(f"• {step}" for step in steps[:4])
            pending_event = next(
                (
                    event
                    for event in plan.timed_events
                    if event.id not in projection.completed_timed_events
                ),
                None,
            )
            if pending_event is not None:
                return "先继续调查已经开放的场景；新的变化会按卡片显示的时间发生。"
            return "当前没有新的可执行行动，请检查上一张行动卡。"
        if projection.phase == "act_3":
            choices = "、".join(f"“{ending.name}”" for ending in plan.endings)
            return f"最后的两种方案已经出现：{choices}。决定会改变公开结局。"

        act = self._act(plan, projection.phase)
        options = list(act.public_options)
        prefix = ""
        if projection.phase == "act_2":
            timed = next(
                (
                    event
                    for event in plan.timed_events
                    if event.id not in projection.completed_timed_events
                ),
                None,
            )
            if timed is not None:
                prefix = "继续调查会推动下一次剧情转折；如果暂时没有行动，世界也会主动变化。"
            else:
                fired = next(
                    (
                        event
                        for event in plan.timed_events
                        if event.id in projection.completed_timed_events
                    ),
                    None,
                )
                if fired is not None and fired.followup_options:
                    options = list(fired.followup_options)

        safe_options = [
            self._safe_public_text(plan, projection, option)
            for option in options
            if option.strip()
        ]
        option_text = "\n".join(f"• {option}" for option in safe_options[:3])
        parts = [part for part in (prefix, option_text) if part]
        if parts:
            parts.append(
                "直接在本群选择调查、移动或询问角色。"
                if single_group
                else "个人调查仍在私聊中进行，只有公开结果会回到这里。"
            )
            return "\n\n".join(parts)
        return (
            "直接在本群选择调查、移动或询问角色。"
            if single_group
            else "个人调查仍在私聊中进行，只有公开结果会回到这里。"
        )
