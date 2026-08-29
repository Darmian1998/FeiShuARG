from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from ..store import Store
from .reset_flow import (
    ResetFlowContext,
    ResetIntent,
    ResetScope,
    available_reset_scopes,
    effective_reset_scope,
    load_reset_flow_context,
    parse_reset_intent,
    reset_scope_requires_confirmation,
)
from .turn_plan import ActionPlan, PlannedAction, TurnActionKind


@dataclass(frozen=True)
class ResetTurnResult:
    handled: bool
    context: ResetFlowContext | None = None
    intent: ResetIntent | None = None
    plan: ActionPlan = ActionPlan()
    message: str | None = None


class ResetTurnOrchestrator:
    def __init__(self, settings: Settings, store: Store) -> None:
        self.settings = settings
        self.store = store

    def plan_message(self, open_id: str, message: str) -> ResetTurnResult:
        intent = parse_reset_intent(message)
        if intent is None:
            return ResetTurnResult(handled=False)
        context = load_reset_flow_context(self.settings, self.store, open_id)
        return self.plan_scope(context, intent, confirmed=False)

    def plan_scope(
        self,
        context: ResetFlowContext,
        intent: ResetIntent,
        *,
        confirmed: bool,
        source: str = "deterministic",
    ) -> ResetTurnResult:
        scope = effective_reset_scope(context, intent.scope)
        payload = {
            "scope": scope.value,
            "clear_conversation": intent.also_clear_conversation,
        }
        if scope == ResetScope.UNCLEAR:
            return ResetTurnResult(
                handled=True,
                context=context,
                intent=intent,
                plan=ActionPlan.from_actions(
                    [
                        PlannedAction(
                            TurnActionKind.REQUEST_INTENT_FALLBACK,
                            {"domain": "reset_scope"},
                        )
                    ],
                    source=source,
                ),
            )

        available = available_reset_scopes(context)
        if scope not in available:
            return ResetTurnResult(
                handled=True,
                context=context,
                intent=intent,
                plan=ActionPlan.from_actions(
                    [
                        PlannedAction(
                            TurnActionKind.PRESENT_RESET_SCOPES,
                            {"available": [item.value for item in available]},
                        )
                    ],
                    source=source,
                ),
                message=self._unavailable_message(context, intent.scope),
            )

        if reset_scope_requires_confirmation(scope) and not confirmed:
            return ResetTurnResult(
                handled=True,
                context=context,
                intent=intent,
                plan=ActionPlan.from_actions(
                    [
                        PlannedAction(
                            TurnActionKind.PRESENT_RESET_CONFIRMATION,
                            payload,
                        )
                    ],
                    source=source,
                ),
            )

        kind = (
            TurnActionKind.RESET_CONVERSATION
            if scope == ResetScope.CONVERSATION
            else (
                TurnActionKind.RESTART_GAME
                if scope == ResetScope.RESTART
                else TurnActionKind.RESET_STATE
            )
        )
        return ResetTurnResult(
            handled=True,
            context=context,
            intent=intent,
            plan=ActionPlan.from_actions(
                [PlannedAction(kind, payload)],
                source=source,
            ),
        )

    @staticmethod
    def _unavailable_message(
        context: ResetFlowContext,
        requested_scope: ResetScope,
    ) -> str:
        if requested_scope == ResetScope.RESTART and context.has_session:
            return "当前整局重开只支持单人游戏。多人游戏需要重新确认参与成员。"
        if requested_scope == ResetScope.GAME and context.has_session:
            return "只有本局发起人或系统管理员可以重置整个游戏。"
        if requested_scope == ResetScope.GAME:
            return "你当前没有正在进行、可以结束并清理的游戏。"
        if requested_scope == ResetScope.ALL_GAMES:
            return "你当前没有可以批量清理的游戏或创建记录。"
        return "这个重置范围不适用于当前阶段。"
