from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..store import Store


@dataclass(frozen=True)
class TurnContext:
    open_id: str
    active_draft: dict[str, Any] | None
    ready_draft: dict[str, Any] | None
    pending: dict[str, Any] | None
    private_scene: dict[str, Any] | None
    lifecycle_session: dict[str, Any] | None

    @classmethod
    def load(cls, store: Store, *, app_id: str, open_id: str) -> "TurnContext":
        active_draft = store.active_world_draft(open_id)
        ready_draft = (
            active_draft
            if active_draft is not None and active_draft.get("status") == "ready"
            else store.ready_world_draft(open_id)
        )
        private_scene = store.private_scene_context(open_id)
        return cls(
            open_id=open_id,
            active_draft=active_draft,
            ready_draft=ready_draft,
            pending=store.pending_interaction(app_id, open_id),
            private_scene=private_scene,
            lifecycle_session=store.lifecycle_session_context(open_id),
        )

    @property
    def has_active_draft(self) -> bool:
        return self.active_draft is not None

    @property
    def has_private_scene(self) -> bool:
        return self.private_scene is not None

    @property
    def has_lifecycle_session(self) -> bool:
        return self.lifecycle_session is not None

    @property
    def has_active_game_session(self) -> bool:
        return bool(
            self.lifecycle_session
            and self.lifecycle_session.get("session_status")
            in {"deploying", "running", "cleanup_failed"}
        )

    @property
    def fallback_phase(self) -> str:
        return "playing" if self.has_active_game_session else "lobby"

    @property
    def creation_phase(self) -> str:
        if self.active_draft is None:
            return "creation:creative"
        stage = self.active_draft.get("brief_json", {}).get("_stage", "creative")
        return f"creation:{stage}"
