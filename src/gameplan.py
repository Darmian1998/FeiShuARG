from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from .world_schema import GamePlan, WorldBrief, WorldTemplate, validate_compilation


class GamePlanError(ValueError):
    pass


def _read_model(path: Path, model_type):
    try:
        return model_type.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, json.JSONDecodeError) as exc:
        raise GamePlanError(f"{path.name} 校验失败：{exc}") from exc


def load_single_player_plan(path: Path) -> dict:
    plan = _read_model(path, GamePlan)
    if plan.player_count != 1 or len(plan.roles) != 1:
        raise GamePlanError("单人玩法必须且只能包含一个玩家角色")
    return plan.model_dump(mode="json")


def load_compiled_world(
    brief_path: Path, template_path: Path, plan_path: Path
) -> dict:
    brief = _read_model(brief_path, WorldBrief)
    template = _read_model(template_path, WorldTemplate)
    plan = _read_model(plan_path, GamePlan)
    try:
        validated = validate_compilation(brief, template, plan)
    except ValueError as exc:
        raise GamePlanError(f"世界编译校验失败：{exc}") from exc
    return validated.model_dump(mode="json")
