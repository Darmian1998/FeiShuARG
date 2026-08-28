from __future__ import annotations

from ..cards import build_npc_card
from ..npc import NPC_EVENT_BEATS, NPC_PROFILES
from ..world_schema import GamePlan


class NpcDirector:
    """Project committed domain events into optional authored NPC reactions."""

    def reaction_card(
        self,
        plan: GamePlan,
        *,
        event_key: str,
        scene_name: str,
        visibility: str,
    ) -> dict | None:
        beat = NPC_EVENT_BEATS.get(plan.preset_id, {}).get(event_key)
        if beat is None:
            return None
        speaker_id = {
            "opening": plan.presentation.opening_speaker_id,
            "broadcast": plan.presentation.broadcast_speaker_id,
        }.get(beat["speaker"], beat["speaker"])
        profile = NPC_PROFILES.get(speaker_id)
        if profile is None or visibility not in profile.allowed_visibility:
            return None
        return build_npc_card(
            profile,
            dialogue=beat["text"],
            scene_name=scene_name,
            visibility=visibility,
            message_type=("private_reply" if visibility == "private" else "story_broadcast"),
        )
