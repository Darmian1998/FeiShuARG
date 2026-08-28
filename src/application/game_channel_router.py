from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..store import Store
from .play_mode_policy import PlayModePolicy


class GameplayChannelRoute(StrEnum):
    SINGLE_GROUP = "single_group"
    SINGLE_PRIVATE_CONTROL = "single_private_control"
    MULTIPLAYER_PRIVATE = "multiplayer_private"
    GROUP_READ_ONLY = "group_read_only"
    POSTGAME_GROUP = "postgame_group"
    NO_SESSION = "no_session"


@dataclass(frozen=True)
class GameplayChannelDecision:
    route: GameplayChannelRoute
    context: dict | None = None


class GameChannelRouter:
    """Resolve play mode and source channel before any gameplay intent routing."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def resolve(
        self,
        *,
        chat_type: str,
        open_id: str,
        chat_id: str | None = None,
    ) -> GameplayChannelDecision:
        if chat_type == "p2p":
            context = self.store.private_scene_context(open_id)
            if context is None:
                return GameplayChannelDecision(GameplayChannelRoute.NO_SESSION)
            policy = PlayModePolicy.from_plan(context["game_plan"])
            return GameplayChannelDecision(
                (
                    GameplayChannelRoute.SINGLE_PRIVATE_CONTROL
                    if policy.allows_group_gameplay()
                    else GameplayChannelRoute.MULTIPLAYER_PRIVATE
                ),
                context,
            )

        context = (
            self.store.group_scene_context(chat_id or "", open_id)
            if chat_id
            else None
        )
        if context is None:
            finished = (
                self.store.finished_group_context(chat_id or "", open_id)
                if chat_id
                else None
            )
            if finished is not None:
                return GameplayChannelDecision(
                    GameplayChannelRoute.POSTGAME_GROUP,
                    finished,
                )
            return GameplayChannelDecision(GameplayChannelRoute.GROUP_READ_ONLY)
        policy = PlayModePolicy.from_plan(context["game_plan"])
        return GameplayChannelDecision(
            (
                GameplayChannelRoute.SINGLE_GROUP
                if policy.allows_group_gameplay()
                else GameplayChannelRoute.GROUP_READ_ONLY
            ),
            context,
        )
