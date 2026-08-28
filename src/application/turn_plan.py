from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Iterable


class TurnActionKind(StrEnum):
    RUN_GAME_ACTION = "run_game_action"
    MOVE_SCENE = "move_scene"
    SELECT_TEMPLATE = "select_template"
    CONTINUE_WORLD_INPUT = "continue_world_input"
    CONTINUE_DRAFT = "continue_draft"
    REQUEST_INTENT_FALLBACK = "request_intent_fallback"
    PRESENT_REPLY = "present_reply"
    START_GAME = "start_game"
    EXIT_GAME = "exit_game"
    RESET_STATE = "reset_state"
    RESET_CONVERSATION = "reset_conversation"
    RESTART_GAME = "restart_game"
    PRESENT_RESET_SCOPES = "present_reset_scopes"
    PRESENT_RESET_CONFIRMATION = "present_reset_confirmation"


@dataclass(frozen=True)
class PlannedAction:
    kind: TurnActionKind
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ActionPlan:
    actions: tuple[PlannedAction, ...] = ()
    source: str = "deterministic"

    @classmethod
    def from_actions(
        cls,
        actions: Iterable[PlannedAction],
        *,
        source: str = "deterministic",
    ) -> "ActionPlan":
        return cls(actions=tuple(actions), source=source)

    def contains(self, kind: TurnActionKind) -> bool:
        return any(action.kind == kind for action in self.actions)

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(action.kind.value for action in self.actions)


def plan_lifecycle_actions(request) -> ActionPlan:
    actions: list[PlannedAction] = []
    if request.exit_game:
        actions.append(PlannedAction(TurnActionKind.EXIT_GAME))
    if request.reset_state:
        actions.append(PlannedAction(TurnActionKind.RESET_STATE))
    if request.reset_conversation:
        actions.append(PlannedAction(TurnActionKind.RESET_CONVERSATION))
    return ActionPlan.from_actions(actions)
