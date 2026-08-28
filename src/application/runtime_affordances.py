from __future__ import annotations

import re

from ..world_schema import ActionBinding, ActionType, GamePlan, RuleId


class RuntimeAffordanceService:
    """Derive player-facing actions from executable runtime bindings only."""

    def next_steps(
        self,
        plan: GamePlan,
        runtime: dict,
        role_id: str,
        *,
        current_scene: str | None = None,
    ) -> list[str]:
        phase = str((runtime.get("state_variables") or {}).get("phase", "act_1"))
        known = self._known_clue_ids(runtime, role_id)
        committed = self._committed_clue_ids(runtime)
        completed_events = set(runtime.get("completed_timed_events") or [])

        if phase in {"act_1", "act_2"}:
            steps: list[str] = []
            act = next(item for item in plan.acts if item.id == phase)
            exit_clue_id = (
                str(act.exit_trigger.bindings.get("clue_id") or "")
                if act.exit_trigger.rule_id
                in {RuleId.CLUE_REVEALED, RuleId.CLUE_COMMITTED}
                else ""
            )
            if exit_clue_id and exit_clue_id in known and exit_clue_id not in committed:
                progression = next(
                    (
                        action
                        for action in plan.actions
                        if action.action in {ActionType.REVEAL, ActionType.COMMIT}
                        and action.bindings.get("clue_id") == exit_clue_id
                    ),
                    None,
                )
                required_event = (
                    str(progression.bindings.get("requires_event") or "")
                    if progression is not None
                    else ""
                )
                if progression is not None and (
                    not required_event or required_event in completed_events
                ):
                    steps.append(self._binding_label(plan, progression))

            for action in plan.actions:
                if action.action != ActionType.INVESTIGATE:
                    continue
                clue_id = str(action.bindings.get("clue_id") or "")
                if not clue_id or clue_id in known:
                    continue
                required_phase = str(action.bindings.get("requires_phase") or "")
                if required_phase and required_phase != phase:
                    continue
                required_clue = str(action.bindings.get("requires_clue") or "")
                if required_clue and required_clue not in known:
                    continue
                required_event = str(action.bindings.get("requires_event") or "")
                if required_event and required_event not in completed_events:
                    continue
                clue = next(item for item in plan.clues if item.id == clue_id)
                label = self._binding_label(plan, action)
                required_scene = str(action.bindings.get("requires_scene") or "")
                if required_scene and required_scene != current_scene:
                    scene = next(item for item in plan.locations if item.id == required_scene)
                    steps.append(f"前往「{scene.name}」，{label}")
                else:
                    steps.append(label)
            return self._unique(steps)[:4]

        if phase == "act_3":
            return [f"选择“{ending.name}”" for ending in plan.endings]
        if phase == "ended":
            return ["查看本局结局"]
        return []

    @staticmethod
    def _binding_label(plan: GamePlan, binding: ActionBinding) -> str:
        if binding.bindings.get("player_label"):
            return str(binding.bindings["player_label"])
        clue_id = str(binding.bindings.get("clue_id") or "")
        clue = next((item for item in plan.clues if item.id == clue_id), None)
        return clue.title if clue is not None else binding.target

    @staticmethod
    def _committed_clue_ids(runtime: dict) -> set[str]:
        return set(runtime.get("committed_clue_ids") or []) | set(
            runtime.get("public_clue_ids") or []
        )

    @classmethod
    def _known_clue_ids(cls, runtime: dict, role_id: str) -> set[str]:
        return cls._committed_clue_ids(runtime) | set(
            (runtime.get("known_clues_by_role") or {}).get(role_id) or []
        )

    @staticmethod
    def _unique(steps: list[str]) -> list[str]:
        unique: list[str] = []
        normalized: set[str] = set()
        for step in steps:
            clean = step.strip()
            key = re.sub(r"[\s，。、“”《》]+", "", clean)
            if not clean or key in normalized:
                continue
            normalized.add(key)
            unique.append(clean)
        return unique
