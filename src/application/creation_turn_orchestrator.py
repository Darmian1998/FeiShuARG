from __future__ import annotations

from dataclasses import dataclass

from ..commands import is_immediate_start_request
from ..config import Settings
from ..store import Store
from .creation import CreationReply, WorldCreationService
from .turn_plan import ActionPlan, PlannedAction, TurnActionKind


@dataclass(frozen=True)
class CreationTurnResult:
    handled: bool
    plan: ActionPlan = ActionPlan()
    reply: CreationReply | None = None

    @property
    def deploy_requested(self) -> bool:
        return self.plan.contains(TurnActionKind.START_GAME)

    @property
    def needs_intent_fallback(self) -> bool:
        return self.plan.contains(TurnActionKind.REQUEST_INTENT_FALLBACK)


class CreationTurnOrchestrator:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        *,
        intent_classifier=None,
    ) -> None:
        self.service = WorldCreationService(
            settings,
            store,
            intent_classifier=intent_classifier,
        )

    def continue_pending(
        self,
        owner_open_id: str,
        message: str,
        pending: dict,
    ) -> CreationTurnResult:
        interaction_type = pending.get("interaction_type")
        if interaction_type == "template_selection":
            first = TurnActionKind.SELECT_TEMPLATE
            reply = self.service.continue_template_selection(owner_open_id, message)
        elif interaction_type == "free_description_input":
            first = TurnActionKind.CONTINUE_WORLD_INPUT
            reply = self.service.continue_free_description(owner_open_id, message)
        else:
            return CreationTurnResult(handled=False)
        return self._finish(message, reply, first)

    def continue_draft(
        self,
        owner_open_id: str,
        message: str,
    ) -> CreationTurnResult:
        reply = self.service.continue_draft(owner_open_id, message)
        if reply is None:
            return CreationTurnResult(
                handled=True,
                plan=ActionPlan.from_actions(
                    [
                        PlannedAction(TurnActionKind.CONTINUE_DRAFT),
                        PlannedAction(TurnActionKind.REQUEST_INTENT_FALLBACK),
                    ]
                ),
            )
        return self._finish(message, reply, TurnActionKind.CONTINUE_DRAFT)

    @staticmethod
    def _finish(
        message: str,
        reply: CreationReply | None,
        first: TurnActionKind,
    ) -> CreationTurnResult:
        if reply is None:
            return CreationTurnResult(handled=False)
        actions = [PlannedAction(first)]
        if reply.action == "confirm_create" or (
            reply.ready and is_immediate_start_request(message)
        ):
            actions.append(PlannedAction(TurnActionKind.START_GAME))
        else:
            actions.append(PlannedAction(TurnActionKind.PRESENT_REPLY))
        return CreationTurnResult(
            handled=True,
            plan=ActionPlan.from_actions(actions),
            reply=reply,
        )
