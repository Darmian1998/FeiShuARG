from __future__ import annotations

from dataclasses import dataclass, replace

from ..config import Settings
from ..feishu import FeishuGateway
from ..providers.llm import LLMUsage
from ..store import Store
from .game_runtime import GameRuntimeService
from .scene_transition import SceneTransitionService
from .turn_plan import ActionPlan, PlannedAction, TurnActionKind


@dataclass(frozen=True)
class PrivateTurnResult:
    handled: bool
    plan: ActionPlan = ActionPlan()
    card: dict | None = None
    text: str | None = None
    group_card: dict | None = None
    group_chat_id: str | None = None
    intent: str | None = None
    memory_text: str | None = None
    usage: LLMUsage | None = None
    private_followup_cards: tuple[dict, ...] = ()
    group_followup_cards: tuple[dict, ...] = ()

    @property
    def result_card_after_followups(self) -> bool:
        """Whether the result card must be sent after scene/clue follow-ups."""
        return self.card is not None and self.intent in {
            "scene_transition",
            "clue_unlocked",
            "clue_revealed",
        }


class PrivateTurnOrchestrator:
    """Plan and execute deterministic gameplay actions before narrative fallback."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        gateway: FeishuGateway,
        *,
        action_parser=None,
    ) -> None:
        self.runtime = GameRuntimeService(
            settings,
            store,
            gateway,
            action_parser=action_parser,
        )
        self.scenes = SceneTransitionService(settings, store, gateway)

    def execute(
        self,
        open_id: str,
        user_message: str,
        *,
        action_token: str,
        image_receive_id_type: str = "open_id",
        image_receive_id: str | None = None,
    ) -> PrivateTurnResult:
        runtime_result = self.runtime.try_action(
            open_id,
            user_message,
            action_token=action_token,
        )
        if runtime_result.handled:
            return self._from_runtime(
                runtime_result,
                plan=ActionPlan.from_actions(
                    [PlannedAction(TurnActionKind.RUN_GAME_ACTION)]
                ),
            )

        transition = self.scenes.try_transition(
            open_id,
            user_message,
            image_receive_id_type=image_receive_id_type,
            image_receive_id=image_receive_id,
        )
        if not transition.handled:
            return PrivateTurnResult(handled=False, usage=runtime_result.usage)

        actions = [
            PlannedAction(
                TurnActionKind.MOVE_SCENE,
                {"scene_id": transition.scene_id},
            )
        ]
        if transition.scene_id and transition.followup_requested:
            followup = self.runtime.try_action(
                open_id,
                user_message,
                action_token=f"{action_token}:after_scene",
            )
            if followup.handled:
                actions.append(PlannedAction(TurnActionKind.RUN_GAME_ACTION))
                result = self._from_runtime(
                    followup,
                    plan=ActionPlan.from_actions(actions),
                )
                return replace(
                    result,
                    text=transition.text,
                    card=result.card or transition.card,
                    memory_text=(
                        f"{transition.text}\n\n随后完成了同一句中的后续行动。"
                        if transition.text
                        else "已经完成场景移动和后续行动。"
                    ),
                )

        return PrivateTurnResult(
            handled=True,
            plan=ActionPlan.from_actions(actions),
            card=transition.card,
            text=transition.text,
            intent="scene_transition",
            memory_text=transition.text,
            usage=runtime_result.usage,
            private_followup_cards=runtime_result.private_followup_cards,
            group_followup_cards=runtime_result.group_followup_cards,
        )

    @staticmethod
    def _from_runtime(runtime_result, *, plan: ActionPlan) -> PrivateTurnResult:
        return PrivateTurnResult(
            handled=True,
            plan=plan,
            card=runtime_result.private_card,
            group_card=runtime_result.group_card,
            group_chat_id=runtime_result.group_chat_id,
            intent=runtime_result.event_type or "runtime_action",
            memory_text="本轮游戏行动已经完成。",
            usage=runtime_result.usage,
            private_followup_cards=runtime_result.private_followup_cards,
            group_followup_cards=runtime_result.group_followup_cards,
        )
