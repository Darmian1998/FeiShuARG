from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MultiplayerSceneTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    name: str = Field(min_length=2, max_length=64)
    purpose: str = Field(min_length=4, max_length=240)
    player_min: int = Field(ge=2, le=6)
    player_max: int = Field(ge=2, le=6)
    group_count: int = Field(ge=1, le=2)
    membership_strategy: Literal["role_subset", "selected_pair", "balanced_split"]
    trigger_event: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    close_events: list[str] = Field(min_length=1, max_length=4)
    required_outputs: list[str] = Field(min_length=1, max_length=4)
    secret: bool = True
    cleanup_action: Literal["delete_chat"] = "delete_chat"

    @model_validator(mode="after")
    def validate_limits(self) -> "MultiplayerSceneTemplate":
        if self.player_min > self.player_max:
            raise ValueError("多人场景最小人数不能大于最大人数")
        if self.membership_strategy == "balanced_split" and self.group_count != 2:
            raise ValueError("并行调查必须创建两个分组")
        return self


MULTIPLAYER_SCENE_TEMPLATES = {
    "faction_secret_room": MultiplayerSceneTemplate(
        template_id="faction_secret_room",
        name="阵营密室",
        purpose="让同一秘密阵营交换信息并提交一项共同决定",
        player_min=2,
        player_max=6,
        group_count=1,
        membership_strategy="role_subset",
        trigger_event="faction_revealed",
        close_events=["faction_decision_submitted", "game_ended", "host_dissolved"],
        required_outputs=["faction_decision"],
    ),
    "temporary_isolation_room": MultiplayerSceneTemplate(
        template_id="temporary_isolation_room",
        name="临时隔离室",
        purpose="让两名被事件选中的玩家私下核对线索并完成一次联合行动",
        player_min=2,
        player_max=6,
        group_count=1,
        membership_strategy="selected_pair",
        trigger_event="players_isolated",
        close_events=["joint_action_submitted", "player_left", "game_ended"],
        required_outputs=["joint_action"],
    ),
    "parallel_investigation_rooms": MultiplayerSceneTemplate(
        template_id="parallel_investigation_rooms",
        name="并行调查组",
        purpose="把玩家分成两组调查不同现场，再回到公共群交换结果",
        player_min=4,
        player_max=6,
        group_count=2,
        membership_strategy="balanced_split",
        trigger_event="parallel_search_started",
        close_events=["both_reports_submitted", "game_ended", "host_dissolved"],
        required_outputs=["group_a_report", "group_b_report"],
    ),
}


@dataclass(frozen=True)
class SceneMembershipPlan:
    template_id: str
    groups: list[list[str]]


def plan_scene_memberships(
    template_id: str,
    player_open_ids: list[str],
    *,
    selected_open_ids: list[str] | None = None,
) -> SceneMembershipPlan:
    template = MULTIPLAYER_SCENE_TEMPLATES[template_id]
    unique_players = list(dict.fromkeys(player_open_ids))
    if not template.player_min <= len(unique_players) <= template.player_max:
        raise ValueError(
            f"场景 {template.name} 支持 {template.player_min} 到 {template.player_max} 人"
        )
    selected = list(dict.fromkeys(selected_open_ids or []))
    if not set(selected) <= set(unique_players):
        raise ValueError("场景成员必须来自当前 Session 玩家")

    if template.membership_strategy == "selected_pair":
        if len(selected) != 2:
            raise ValueError("临时隔离室必须明确选择两名玩家")
        groups = [selected]
    elif template.membership_strategy == "role_subset":
        if len(selected) < 2:
            raise ValueError("阵营密室至少需要两名同阵营玩家")
        groups = [selected]
    else:
        groups = [unique_players[::2], unique_players[1::2]]
    return SceneMembershipPlan(template_id=template_id, groups=groups)
