from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PlayMode(StrEnum):
    SINGLE = "single"
    MULTIPLAYER = "multiplayer"


@dataclass(frozen=True)
class PlayModePolicy:
    mode: PlayMode

    @classmethod
    def from_player_count(cls, player_count: int) -> "PlayModePolicy":
        return cls(
            PlayMode.SINGLE if int(player_count) == 1 else PlayMode.MULTIPLAYER
        )

    @classmethod
    def from_plan(cls, plan: dict | object) -> "PlayModePolicy":
        if isinstance(plan, dict):
            player_count = int(plan.get("player_count") or 1)
        else:
            player_count = int(getattr(plan, "player_count"))
        return cls.from_player_count(player_count)

    @property
    def gameplay_channel(self) -> str:
        return "group" if self.mode == PlayMode.SINGLE else "p2p"

    def allows_group_gameplay(self) -> bool:
        return self.mode == PlayMode.SINGLE

    def allows_private_gameplay(self) -> bool:
        return self.mode == PlayMode.MULTIPLAYER

    @property
    def clue_discovery_word(self) -> str:
        return "线索" if self.mode == PlayMode.SINGLE else "私人线索"
