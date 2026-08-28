from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


ConvergenceStatus = Literal["ready", "close", "far", "divergent"]


@dataclass(frozen=True)
class CreationConvergence:
    status: ConvergenceStatus
    missing: tuple[str, ...]
    no_progress_count: int
    previous_missing_count: int | None

    @property
    def can_generate(self) -> bool:
        return self.status == "ready"

    def to_internal_state(self) -> dict[str, object]:
        return {
            "status": self.status,
            "missing_count": len(self.missing),
            "no_progress_count": self.no_progress_count,
        }


def assess_creation_convergence(
    *,
    brief: dict,
    missing: list[str],
    content_status: str,
    ready_to_preview: bool,
    changed_fields: list[str],
    conversation_progress: str,
) -> CreationConvergence:
    """Convert model observations into a deterministic convergence decision."""
    internal = dict(brief.get("_creation_convergence") or {})
    raw_previous = internal.get("missing_count")
    previous_missing = int(raw_previous) if isinstance(raw_previous, int) else None
    missing_grew = previous_missing is not None and len(missing) > previous_missing
    made_progress = bool(changed_fields) and conversation_progress == "good"
    no_progress = int(
        internal.get("no_progress_count")
        if "no_progress_count" in internal
        else brief.get("_low_progress_count", 0)
    )
    if made_progress and not missing_grew:
        no_progress = 0
    else:
        no_progress += 1

    if content_status == "ready" and ready_to_preview and not missing:
        status: ConvergenceStatus = "ready"
        no_progress = 0
    elif no_progress >= 2 or conversation_progress == "blocked":
        status = "divergent"
    elif len(missing) <= 1:
        status = "close"
    else:
        status = "far"
    return CreationConvergence(
        status=status,
        missing=tuple(missing),
        no_progress_count=no_progress,
        previous_missing_count=previous_missing,
    )
