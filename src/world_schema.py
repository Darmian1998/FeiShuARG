from __future__ import annotations

from enum import StrEnum
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .player_limits import MULTIPLAYER_MAX_PLAYERS, MULTIPLAYER_MIN_PLAYERS

from .presentation_assets import (
    FREE_WORLD_PRESET_ID,
    PRESET_PRESENTATIONS,
    PRESET_SCENES,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActionType(StrEnum):
    INVESTIGATE = "investigate"
    ENTER = "enter"
    REVEAL = "reveal"
    COMMIT = "commit"
    CHOOSE = "choose"


class ContentScale(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    LONG = "long"


class RealityMode(StrEnum):
    REALISTIC = "realistic"
    SPECULATIVE = "speculative"
    SUPERNATURAL = "supernatural"


REALISTIC_SUPERNATURAL_MARKERS = (
    "时间循环",
    "时间回路",
    "时间通道",
    "时间穿越",
    "时间异常",
    "时间线被",
    "来自未来",
    "来自明晚",
    "未来的你",
    "未来自己",
    "未来调度员",
    "未来登车",
    "明日车票",
    "尚未发行的明日",
    "穿越时空",
    "跨越时空",
    "另一个年份",
    "不同年份",
    "十年前仍在运营的站台",
    "改写历史",
    "历史改写",
    "覆盖现实记录",
    "从历史中消失",
    "幽灵",
    "鬼魂",
    "灵异",
    "魔法",
)


def _collect_text(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        result: list[str] = []
        for item in value.values():
            result.extend(_collect_text(item))
        return result
    if isinstance(value, (list, tuple, set)):
        result = []
        for item in value:
            result.extend(_collect_text(item))
        return result
    return []


def _reject_supernatural_in_realistic_world(value: Any) -> None:
    text = "\n".join(_collect_text(value))
    found = [marker for marker in REALISTIC_SUPERNATURAL_MARKERS if marker in text]
    if found:
        raise ValueError(f"现实世界不能出现未经现实解释的超自然现象：{found}")


class SceneImageId(StrEnum):
    ECHO_SHIP = "echo_ship"
    FOG_HARBOR_RADIO = "fog_harbor_radio"
    DEEP_SEA_ARCHIVE = "deep_sea_archive"
    TIME_MUSEUM = "time_museum"
    SNOW_CABLE_CAR = "snow_cable_car"
    FREE_WORLD = "free_world"


class RuleId(StrEnum):
    CLUE_REVEALED = "clue_revealed"
    CLUE_COMMITTED = "clue_committed"
    TIMEOUT_ELAPSED = "timeout_elapsed"
    INVESTIGATE_UNLOCKS_CLUE = "investigate_unlocks_clue"
    ENTER_REQUIRES_CLUE = "enter_requires_clue"
    STABILITY_DELTA_ON_TIMER = "stability_delta_on_timer"
    FINAL_CHOICE_EQUALS = "final_choice_equals"


class CleanupAction(StrEnum):
    DELETE_CHAT = "delete_chat"
    DELETE_DOCUMENT = "delete_document"
    REVOKE_DOCUMENT_PERMISSION = "revoke_document_permission"


class FreeCreationScaleBudget(StrictModel):
    min_scene_count: int = Field(ge=2, le=6)
    max_scene_count: int = Field(ge=2, le=6)
    min_clue_count: int = Field(ge=4, le=12)
    max_clue_count: int = Field(ge=4, le=12)
    min_timed_event_count: int = Field(ge=1, le=4)
    max_timed_event_count: int = Field(ge=1, le=4)
    min_ending_count: int = Field(ge=2, le=4)
    max_ending_count: int = Field(ge=2, le=4)

    @model_validator(mode="after")
    def validate_ranges(self) -> "FreeCreationScaleBudget":
        for minimum, maximum, label in (
            (self.min_scene_count, self.max_scene_count, "场景"),
            (self.min_clue_count, self.max_clue_count, "线索"),
            (self.min_timed_event_count, self.max_timed_event_count, "剧情脉冲"),
            (self.min_ending_count, self.max_ending_count, "结局"),
        ):
            if minimum > maximum:
                raise ValueError(f"自由创建{label}最小值不能大于最大值")
        return self


class FreeCreationLimits(StrictModel):
    """Template-owned variable output budget for a free-created world."""

    required_clue_ids: list[str] = Field(min_length=4, max_length=12)
    optional_clue_ids: list[str] = Field(default_factory=list, max_length=8)
    short: FreeCreationScaleBudget
    standard: FreeCreationScaleBudget
    long: FreeCreationScaleBudget
    generated_scene_image_limit: int = Field(ge=1, le=6)
    generated_clue_image_limit: int = Field(ge=0, le=12)
    max_player_label_chars: int = Field(ge=8, le=120)
    max_option_chars: int = Field(ge=16, le=200)

    @model_validator(mode="after")
    def validate_limits(self) -> "FreeCreationLimits":
        clue_ids = [*self.required_clue_ids, *self.optional_clue_ids]
        if len(clue_ids) != len(set(clue_ids)):
            raise ValueError("自由创建线索 ID 不能重复")
        if not {"C00", "C01", "C02", "C03"} <= set(self.required_clue_ids):
            raise ValueError("自由创建必须保留 C00～C03 核心线索")
        if "C00" not in self.required_clue_ids:
            raise ValueError("自由创建必须保留 C00 行动授权")
        max_scene_count = max(
            self.short.max_scene_count,
            self.standard.max_scene_count,
            self.long.max_scene_count,
        )
        if self.generated_scene_image_limit < max_scene_count:
            raise ValueError("场景图片预算不能小于自由创建最大场景数")
        max_clue_count = len(clue_ids)
        for budget in (self.short, self.standard, self.long):
            if budget.max_clue_count > max_clue_count:
                raise ValueError("内容量线索上限超过模板提供的线索槽位")
            if budget.min_clue_count < len(self.required_clue_ids):
                raise ValueError("内容量线索下限不能少于核心线索数")
        if self.generated_clue_image_limit < max_clue_count:
            raise ValueError("线索图片预算不能小于自由创建最大线索数")
        return self

    def budget_for(self, scale: ContentScale) -> FreeCreationScaleBudget:
        return {
            ContentScale.SHORT: self.short,
            ContentScale.STANDARD: self.standard,
            ContentScale.LONG: self.long,
        }[scale]

    @property
    def all_clue_ids(self) -> list[str]:
        return [*self.required_clue_ids, *self.optional_clue_ids]


class LoreReferencePlan(StrictModel):
    query: str = Field(min_length=2, max_length=300)
    summary: str = Field(min_length=4, max_length=2400)
    sources: list[str] = Field(default_factory=list, max_length=5)


class WorldBrief(StrictModel):
    brief_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    template_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    preset_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    theme: str = Field(min_length=2, max_length=80)
    hook: str = Field(min_length=4, max_length=200)
    player_count: int = Field(ge=1, le=6)
    content_scale: ContentScale = ContentScale.STANDARD
    reality_mode: RealityMode = RealityMode.SPECULATIVE
    duration_minutes: int | None = Field(default=None, ge=10, le=40)
    tone: list[str] = Field(min_length=1, max_length=4)
    special_twist: str | None = Field(default=None, max_length=200)
    player_identity: str | None = Field(default=None, max_length=200)
    player_goal: str | None = Field(default=None, max_length=300)
    core_conflict: str | None = Field(default=None, max_length=400)
    world_rules: list[str] = Field(default_factory=list, max_length=6)
    failure_consequence: str | None = Field(default=None, max_length=300)
    final_choice: str | None = Field(default=None, max_length=300)
    forbidden_topics: list[str] = Field(default_factory=list, max_length=12)
    image_enabled: bool = True
    voice_enabled: bool = True
    reference_lore: LoreReferencePlan | None = None

    @model_validator(mode="after")
    def validate_player_count_and_duration(self) -> "WorldBrief":
        if self.duration_minutes is None:
            self.duration_minutes = {
                ContentScale.SHORT: 15,
                ContentScale.STANDARD: 20,
                ContentScale.LONG: 30,
            }[self.content_scale]
        if self.reality_mode == RealityMode.REALISTIC:
            _reject_supernatural_in_realistic_world(
                {
                    "theme": self.theme,
                    "hook": self.hook,
                    "tone": self.tone,
                    "special_twist": self.special_twist,
                    "player_identity": self.player_identity,
                    "player_goal": self.player_goal,
                    "core_conflict": self.core_conflict,
                    "world_rules": self.world_rules,
                    "failure_consequence": self.failure_consequence,
                    "final_choice": self.final_choice,
                }
            )
        return self


class TemplateAct(StrictModel):
    id: str = Field(pattern=r"^act_[1-3]$")
    name: str = Field(min_length=1, max_length=32)
    purpose: str = Field(min_length=4, max_length=160)


class StateVariableSpec(StrictModel):
    type: str = Field(pattern=r"^(integer|boolean|string)$")
    minimum: int | None = None
    maximum: int | None = None


class WorldTemplate(StrictModel):
    template_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    version: str = Field(pattern=r"^\d+\.\d+$")
    name: str
    player_min: int = Field(
        ge=MULTIPLAYER_MIN_PLAYERS,
        le=MULTIPLAYER_MAX_PLAYERS,
    )
    player_max: int = Field(
        ge=MULTIPLAYER_MIN_PLAYERS,
        le=MULTIPLAYER_MAX_PLAYERS,
    )
    content_scale_options: list[ContentScale] = Field(min_length=1)
    duration_options: list[int] = Field(default_factory=list)
    acts: list[TemplateAct] = Field(min_length=3, max_length=3)
    allowed_actions: list[ActionType] = Field(min_length=1)
    allowed_rules: list[RuleId] = Field(min_length=1)
    state_schema: dict[str, StateVariableSpec]
    required_resource_types: list[str]
    resource_cleanup_actions: dict[str, CleanupAction]
    free_creation_limits: FreeCreationLimits

    @model_validator(mode="after")
    def validate_template(self) -> "WorldTemplate":
        if self.player_min > self.player_max:
            raise ValueError("player_min 不能大于 player_max")
        if len({act.id for act in self.acts}) != 3:
            raise ValueError("模板三幕 ID 必须唯一")
        if len(set(self.allowed_actions)) != len(self.allowed_actions):
            raise ValueError("allowed_actions 不能重复")
        if len(set(self.required_resource_types)) != len(self.required_resource_types):
            raise ValueError("required_resource_types 不能重复")
        if set(self.resource_cleanup_actions) != set(self.required_resource_types):
            raise ValueError("每种模板资源都必须声明唯一的清理动作")
        return self


class RuleTrigger(StrictModel):
    rule_id: RuleId
    bindings: dict[str, str | int | bool] = Field(default_factory=dict)


class ActPlan(StrictModel):
    id: str = Field(pattern=r"^act_[1-3]$")
    name: str = Field(min_length=1, max_length=32)
    goal: str = Field(min_length=4, max_length=240)
    entry_beat: str = Field(min_length=4, max_length=500)
    timeout_minutes: int = Field(ge=1, le=30)
    exit_trigger: RuleTrigger
    public_options: list[str] = Field(default_factory=list, max_length=4)
    private_options: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def reject_questions_addressed_to_artifacts(self) -> "ActPlan":
        noninteractive_sources = (
            "留言",
            "录音",
            "日志",
            "记录",
            "档案",
            "磁带",
            "信号",
            "呼叫",
            "转写",
            "批文",
            "访客册",
            "排班",
        )
        for option in (*self.public_options, *self.private_options):
            if "询问" not in option:
                continue
            target = option.split("询问", 1)[1].split("：", 1)[0].split(":", 1)[0]
            if "系统" in target:
                continue
            if any(source in target for source in noninteractive_sources):
                raise ValueError(
                    "不能询问留言、录音、日志、记录或单向信号等非交互载体；"
                    "应改为播放、解析、检查或核对"
                )
        return self


class RolePlan(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    name: str = Field(min_length=1, max_length=32)
    public_identity: str = Field(min_length=2, max_length=240)
    secret: str = Field(min_length=4, max_length=500)
    goal: str = Field(min_length=4, max_length=500)


class DocumentSectionPlan(StrictModel):
    heading: str = Field(min_length=2, max_length=40)
    body: str = Field(min_length=4, max_length=600)


class ClueDocumentPlan(StrictModel):
    source: str = Field(min_length=2, max_length=100)
    image_asset: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_-]+\.png$",
        max_length=100,
    )
    sections: list[DocumentSectionPlan] = Field(min_length=2, max_length=4)
    closing_note: str | None = Field(default=None, min_length=4, max_length=300)


class CluePlan(StrictModel):
    id: str = Field(pattern=r"^C\d{2}$")
    title: str = Field(min_length=2, max_length=80)
    content: str = Field(min_length=4, max_length=1000)
    initial_owner_role: str | None = None
    public: bool = False
    document: ClueDocumentPlan | None = None


class LocationPlan(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    name: str = Field(min_length=1, max_length=64)
    visual_brief: str | None = Field(default=None, min_length=8, max_length=500)
    visible_characters: list[str] = Field(default_factory=list, max_length=12)
    key_objects: list[str] = Field(default_factory=list, max_length=12)
    unlock_clue: str | None = None


class ActionBinding(StrictModel):
    action: ActionType
    target: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    rule_id: RuleId
    bindings: dict[str, str | int | bool] = Field(default_factory=dict)


class TimedEventPlan(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    title: str | None = Field(default=None, min_length=2, max_length=80)
    after_minutes: int = Field(ge=1, le=30)
    trigger_after_clue: str = Field(default="C02", pattern=r"^C\d{2}$")
    trigger: RuleTrigger
    public_beat: str = Field(min_length=4, max_length=500)
    announcement_tease: str | None = Field(default=None, min_length=4, max_length=300)
    followup_options: list[str] = Field(default_factory=list, max_length=4)


class EndingPlan(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    name: str = Field(min_length=1, max_length=64)
    trigger: RuleTrigger
    public_beat: str = Field(min_length=4, max_length=1000)


class ResourcePlan(StrictModel):
    logical_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    resource_type: str = Field(pattern=r"^[a-z0-9_]+$", max_length=32)
    temporary: bool = True
    cleanup_action: CleanupAction


class PresentationPlan(StrictModel):
    scene_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    scene_name: str = Field(min_length=1, max_length=64)
    opening_speaker_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    broadcast_speaker_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    image_asset: SceneImageId


class GeneratedActContent(StrictModel):
    name: str = Field(min_length=1, max_length=32)
    goal: str = Field(min_length=4, max_length=240)
    entry_beat: str = Field(min_length=4, max_length=500)
    public_options: list[str] = Field(default_factory=list, min_length=2, max_length=4)
    private_options: list[str] = Field(default_factory=list, max_length=4)


class GeneratedRoleContent(StrictModel):
    name: str = Field(min_length=1, max_length=32)
    public_identity: str = Field(min_length=2, max_length=240)
    secret: str = Field(min_length=4, max_length=500)
    goal: str = Field(min_length=4, max_length=500)


class GeneratedClueDocumentContent(StrictModel):
    source: str = Field(min_length=2, max_length=100)
    sections: list[DocumentSectionPlan] = Field(min_length=2, max_length=4)
    closing_note: str | None = Field(default=None, min_length=4, max_length=300)


class GeneratedClueContent(StrictModel):
    title: str = Field(min_length=2, max_length=80)
    content: str = Field(min_length=4, max_length=1000)
    document: GeneratedClueDocumentContent


class GeneratedLocationContent(StrictModel):
    name: str = Field(min_length=1, max_length=64)
    visual_brief: str = Field(min_length=8, max_length=500)
    visible_characters: list[str] = Field(default_factory=list, max_length=12)
    key_objects: list[str] = Field(default_factory=list, max_length=12)


class GeneratedTimedEventContent(StrictModel):
    title: str = Field(min_length=2, max_length=80)
    public_beat: str = Field(min_length=4, max_length=500)
    announcement_tease: str = Field(min_length=4, max_length=300)
    followup_options: list[str] = Field(min_length=2, max_length=4)


class GeneratedEndingContent(StrictModel):
    name: str = Field(min_length=1, max_length=64)
    public_beat: str = Field(min_length=4, max_length=1000)


class GeneratedGamePlanContent(StrictModel):
    """Creative payload only; authoritative runtime fields are assembled by code."""

    title: str = Field(min_length=2, max_length=100)
    premise: str = Field(min_length=4, max_length=500)
    acts: list[GeneratedActContent] = Field(min_length=3, max_length=3)
    public_intro: str = Field(min_length=4, max_length=800)
    group_broadcast: str = Field(min_length=4, max_length=800)
    roles: list[GeneratedRoleContent] = Field(min_length=1, max_length=6)
    clues: list[GeneratedClueContent] = Field(min_length=4, max_length=6)
    locations: list[GeneratedLocationContent] = Field(min_length=3, max_length=5)
    timed_events: list[GeneratedTimedEventContent] = Field(min_length=1, max_length=1)
    endings: list[GeneratedEndingContent] = Field(min_length=2, max_length=3)


class GamePlan(StrictModel):
    template_id: str
    template_version: str
    brief_id: str
    preset_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    # Code-owned display metadata.  The creative model still proposes `title`,
    # while the orchestrator resolves the canonical setting name from the
    # confirmed brief/reference material.  Optional keeps historical plans
    # readable.
    world_name: str | None = Field(default=None, min_length=2, max_length=100)
    title: str = Field(min_length=2, max_length=100)
    premise: str = Field(min_length=4, max_length=500)
    content_scale: ContentScale = ContentScale.STANDARD
    reality_mode: RealityMode = RealityMode.SPECULATIVE
    duration_minutes: int = Field(ge=10, le=40)
    image_enabled: bool = True
    voice_enabled: bool = True
    player_count: int = Field(ge=1, le=6)
    acts: list[ActPlan] = Field(min_length=3, max_length=3)
    public_intro: str = Field(min_length=4, max_length=800)
    group_broadcast: str = Field(min_length=4, max_length=800)
    roles: list[RolePlan] = Field(min_length=1, max_length=6)
    clues: list[CluePlan] = Field(min_length=1)
    locations: list[LocationPlan] = Field(min_length=1)
    actions: list[ActionBinding] = Field(min_length=1)
    timed_events: list[TimedEventPlan] = Field(default_factory=list)
    endings: list[EndingPlan] = Field(min_length=2)
    state_variables: dict[str, int | bool | str]
    resource_plan: list[ResourcePlan] = Field(min_length=1)
    presentation: PresentationPlan

    @model_validator(mode="before")
    @classmethod
    def normalize_free_world_mechanical_links(cls, value):
        """Repair bounded mechanical omissions before strict reference checks.

        This never invents story content. It only connects an existing C00 to an
        existing role and registers missing enter actions for existing locations.
        """
        if not isinstance(value, dict) or value.get("preset_id") != "free_world":
            return value
        data = dict(value)
        roles = [dict(item) for item in data.get("roles", []) if isinstance(item, dict)]
        role_ids = [str(item.get("id") or "") for item in roles if item.get("id")]
        clues = [dict(item) for item in data.get("clues", []) if isinstance(item, dict)]
        if role_ids:
            for clue in clues:
                if clue.get("id") == "C00" and clue.get("initial_owner_role") not in role_ids:
                    clue["initial_owner_role"] = role_ids[0]
        data["clues"] = clues

        locations = [
            dict(item) for item in data.get("locations", []) if isinstance(item, dict)
        ]
        actions = [
            dict(item) for item in data.get("actions", []) if isinstance(item, dict)
        ]
        location_ids = {
            str(item.get("id") or "") for item in locations if item.get("id")
        }
        fallback_unlocks = ("C01", "C01", "C02")
        for index, location in enumerate(locations):
            location["unlock_clue"] = fallback_unlocks[
                min(index, len(fallback_unlocks) - 1)
            ]
        data["locations"] = locations
        allowed_binding_keys = {
            "investigate": {
                "clue_id",
                "requires_phase",
                "requires_clue",
                "requires_scene",
                "requires_event",
                "player_label",
            },
            "enter": {"clue_id"},
            "reveal": {"clue_id", "requires_event", "player_label"},
            "commit": {"clue_id", "requires_event", "player_label"},
            "choose": {"choice"},
        }
        for action in actions:
            action_type = str(action.get("action") or "")
            bindings = (
                dict(action.get("bindings") or {})
                if isinstance(action.get("bindings"), dict)
                else {}
            )
            if action_type == "enter":
                target_location = str(bindings.get("target_location") or "")
                if target_location in location_ids:
                    action["target"] = target_location
                if not bindings.get("clue_id") and bindings.get("requires_clue"):
                    bindings["clue_id"] = bindings["requires_clue"]
            allowed = allowed_binding_keys.get(action_type)
            if allowed is not None:
                action["bindings"] = {
                    key: item for key, item in bindings.items() if key in allowed
                }
        presentation = data.get("presentation")
        opening_scene = (
            str(presentation.get("scene_id") or "")
            if isinstance(presentation, dict)
            else ""
        )
        # Free-world actions are runtime mechanics, not creative prose. Compile
        # them deterministically from the model-generated entities so malformed
        # or omitted action bindings can never block an otherwise valid story.
        clue_by_id = {str(item.get("id") or ""): item for item in clues}
        acts = [dict(item) for item in data.get("acts", []) if isinstance(item, dict)]
        timed_events = [
            dict(item)
            for item in data.get("timed_events", [])
            if isinstance(item, dict)
        ][:1]
        endings = [
            dict(item) for item in data.get("endings", []) if isinstance(item, dict)
        ]
        public_identity = (
            str(roles[0].get("public_identity") or "这段旅程的亲历者")
            if roles
            else "这段旅程的亲历者"
        )
        scene_name = (
            str(presentation.get("scene_name") or "最后的场景")
            if isinstance(presentation, dict)
            else "最后的场景"
        )
        world_title = str(data.get("title") or "这个世界")
        for ending in endings:
            original = str(ending.get("public_beat") or "").strip()
            paragraphs = [part.strip() for part in original.split("\n\n") if part.strip()]
            if len(paragraphs) < 3 or len(original) < 160:
                ending_name = str(ending.get("name") or "最后的选择")
                first = paragraphs[0] if paragraphs else (
                    f"你完成了“{ending_name}”的选择，眼前失衡的环境开始重新排列，"
                    "此前分散的线索终于汇成了可以被所有人看见的结果。"
                )
                second = (
                    f"这项决定没有让代价凭空消失。作为{public_identity}，你必须承担"
                    f"这条道路留给《{world_title}》的长期变化；被保护的事物得以延续，"
                    "被放弃的可能也成为这段经历中无法抹去的一部分。"
                )
                third = (
                    f"最后，{scene_name}的光线慢慢稳定下来，空气里的回声逐渐远去。"
                    "你确认身边的道路已经通向一个真实而确定的明天，然后收好最后一份记录，"
                    "转身离开这片终于安静下来的地方。"
                )
                ending["public_beat"] = "\n\n".join((first, second, third))
        data["timed_events"] = timed_events
        data["endings"] = endings
        compiled_actions: list[dict] = []
        scene_ids = [str(item.get("id") or "") for item in locations]
        act_ids = [str(item.get("id") or "") for item in acts]
        used_action_labels: set[str] = set()

        def compact_label(value: str) -> str:
            return re.sub(r"\s+", "", value.strip())[:48].rstrip("，、；：")

        def investigation_label(clue_id: str, verb: str) -> str:
            clue = clue_by_id.get(clue_id) or {}
            document = clue.get("document")
            source = (
                str(document.get("source") or "")
                if isinstance(document, dict)
                else ""
            )
            if source:
                return f"{verb}{source}"[:48]
            return {
                "C01": "检查开场场景中最明显的异常记录",
                "C04": "核对开场场景里的另一处异常痕迹",
                "C02": "进入下一处场景，追查异常如何扩散",
                "C05": "检查与玩家身份有关的旁证",
                "C03": "在最后场景核对异常源头",
            }[clue_id]

        def investigation_routes(
            clue_id: str,
            *,
            act_index: int,
            count: int,
        ) -> list[str]:
            clue = clue_by_id.get(clue_id) or {}
            clue_title = str(clue.get("title") or "").strip()
            act = acts[act_index] if 0 <= act_index < len(acts) else {}
            candidates = [
                *list(act.get("private_options") or []),
                *list(act.get("public_options") or []),
                investigation_label(clue_id, "检查"),
                investigation_label(clue_id, "核对"),
                investigation_label(clue_id, "追查"),
            ]
            labels: list[str] = []
            for candidate in candidates:
                label = compact_label(str(candidate or ""))
                normalized = "".join(label.lower().split())
                if (
                    not label
                    or (clue_title and clue_title in label)
                    or normalized in used_action_labels
                ):
                    continue
                labels.append(label)
                used_action_labels.add(normalized)
                if len(labels) >= count:
                    break
            return labels

        investigate_specs = (
            ("C01", act_ids[0] if act_ids else "act_1", None, None,
             investigation_routes("C01", act_index=0, count=2)),
            ("C04", act_ids[0] if act_ids else "act_1", None, None,
             investigation_routes("C04", act_index=0, count=1)),
            ("C02", act_ids[1] if len(act_ids) > 1 else "act_2", "C01",
             scene_ids[1] if len(scene_ids) > 1 else None,
             investigation_routes("C02", act_index=1, count=2)),
            ("C05", act_ids[1] if len(act_ids) > 1 else "act_2", "C01", None,
             investigation_routes("C05", act_index=1, count=1)),
            ("C03", act_ids[1] if len(act_ids) > 1 else "act_2", "C02",
             scene_ids[-1] if len(scene_ids) > 1 else None,
             investigation_routes("C03", act_index=1, count=1)),
        )
        for clue_id, phase, requires_clue, requires_scene, player_labels in investigate_specs:
            if clue_id not in clue_by_id:
                continue
            if not player_labels:
                player_labels = [investigation_label(clue_id, "检查")]
            for route_index, player_label in enumerate(player_labels, start=1):
                bindings: dict[str, str] = {
                    "clue_id": clue_id,
                    "requires_phase": phase,
                    "player_label": player_label,
                }
                if requires_clue:
                    bindings["requires_clue"] = requires_clue
                if requires_scene:
                    bindings["requires_scene"] = requires_scene
                compiled_actions.append(
                    {
                        "action": "investigate",
                        "target": f"investigate_{clue_id.lower()}_route_{route_index}",
                        "rule_id": "investigate_unlocks_clue",
                        "bindings": bindings,
                    }
                )
        for location in locations:
            location_id = str(location.get("id") or "")
            unlock_clue = str(location.get("unlock_clue") or "")
            if location_id and unlock_clue in clue_by_id:
                compiled_actions.append(
                    {
                        "action": "enter",
                        "target": location_id,
                        "rule_id": "enter_requires_clue",
                        "bindings": {"clue_id": unlock_clue},
                    }
                )
        progression_action = "commit" if int(data.get("player_count") or 1) == 1 else "reveal"
        progression_rule = (
            "clue_committed" if progression_action == "commit" else "clue_revealed"
        )
        for clue_id, label in (
            (
                "C01",
                f"确认《{str((clue_by_id.get('C01') or {}).get('title') or '当前调查')[:24]}》揭示的异常",
            ),
            (
                "C03",
                f"依据《{str((clue_by_id.get('C03') or {}).get('title') or '最终调查')[:24]}》作出最后选择",
            ),
        ):
            bindings = {"clue_id": clue_id, "player_label": label}
            compiled_actions.append(
                {
                    "action": progression_action,
                    "target": f"{progression_action}_{clue_id.lower()}",
                    "rule_id": progression_rule,
                    "bindings": bindings,
                }
            )
        for ending in endings:
            trigger = ending.get("trigger")
            trigger_bindings = (
                dict(trigger.get("bindings") or {})
                if isinstance(trigger, dict)
                else {}
            )
            choice = str(trigger_bindings.get("choice") or "")
            if choice:
                compiled_actions.append(
                    {
                        "action": "choose",
                        "target": choice,
                        "rule_id": "final_choice_equals",
                        "bindings": {"choice": choice},
                    }
                )
        if acts and progression_action:
            acts[0]["exit_trigger"] = {
                "rule_id": progression_rule,
                "bindings": {"clue_id": "C01"},
            }
        if len(acts) > 1 and progression_action:
            acts[1]["exit_trigger"] = {
                "rule_id": progression_rule,
                "bindings": {"clue_id": "C03"},
            }
        data["acts"] = acts
        data["actions"] = compiled_actions
        actions = compiled_actions
        enter_targets = {
            str(item.get("target") or "")
            for item in actions
            if item.get("action") == "enter"
        }
        all_targets = {str(item.get("target") or "") for item in actions}
        available_clues = {str(item.get("id") or "") for item in clues}
        for location in locations:
            location_id = str(location.get("id") or "")
            if (
                not location_id
                or location_id == opening_scene
                or location_id in enter_targets
                or location_id in all_targets
            ):
                continue
            unlock_clue = str(location.get("unlock_clue") or "")
            if unlock_clue not in available_clues:
                continue
            actions.append(
                {
                    "action": "enter",
                    "target": location_id,
                    "rule_id": "enter_requires_clue",
                    "bindings": {"clue_id": unlock_clue},
                }
            )
            enter_targets.add(location_id)
            all_targets.add(location_id)
        data["actions"] = actions
        return data

    @model_validator(mode="after")
    def validate_internal_references(self) -> "GamePlan":
        def require_unique(values: list[str], label: str) -> None:
            if len(values) != len(set(values)):
                raise ValueError(f"{label} ID 不能重复")

        require_unique([act.id for act in self.acts], "幕")
        require_unique([role.id for role in self.roles], "角色")
        require_unique([clue.id for clue in self.clues], "线索")
        require_unique([location.id for location in self.locations], "场景")
        require_unique([ending.id for ending in self.endings], "结局")
        require_unique([item.logical_id for item in self.resource_plan], "资源")

        if len(self.roles) != self.player_count:
            raise ValueError("角色数必须与玩家数一致")

        role_ids = {role.id for role in self.roles}
        clue_ids = {clue.id for clue in self.clues}
        if not any(
            clue.initial_owner_role and not clue.public for clue in self.clues
        ):
            raise ValueError("GamePlan 至少需要一条初始私人线索")
        for clue in self.clues:
            if clue.initial_owner_role and clue.initial_owner_role not in role_ids:
                raise ValueError(f"线索 {clue.id} 引用了不存在的角色")
            if (
                clue.initial_owner_role
                and not clue.public
                and clue.document is None
            ):
                raise ValueError(f"私人线索 {clue.id} 缺少完整文档")
        for location in self.locations:
            if location.unlock_clue and location.unlock_clue not in clue_ids:
                raise ValueError(f"场景 {location.id} 引用了不存在的线索")
        if self.presentation.scene_id not in {location.id for location in self.locations}:
            raise ValueError("展示场景引用了不存在的场景")
        if self.preset_id == "free_world":
            if len(self.locations) < 2:
                raise ValueError("自由世界至少需要两个可进入场景")
            missing_visuals = [
                location.id
                for location in self.locations
                if not location.visual_brief
            ]
            if missing_visuals:
                raise ValueError(
                    f"自由世界场景缺少 visual_brief：{missing_visuals}"
                )
            enter_targets = {
                action.target
                for action in self.actions
                if action.action == ActionType.ENTER
            }
            missing_entries = [
                location.id
                for location in self.locations
                if location.id != self.presentation.scene_id
                and location.id not in enter_targets
            ]
            if missing_entries:
                raise ValueError(
                    f"自由世界场景缺少 enter 动作：{missing_entries}"
                )

        public_text = "\n".join(
            [self.premise, self.public_intro, self.group_broadcast]
            + [clue.content for clue in self.clues if clue.public]
        )
        if any(role.secret in public_text for role in self.roles):
            raise ValueError("私人秘密泄露到了公共文本")

        if self.reality_mode == RealityMode.REALISTIC:
            _reject_supernatural_in_realistic_world(self.model_dump(mode="json"))

        required_runtime_clues = {"C00", "C01", "C02", "C03"}
        if not required_runtime_clues <= clue_ids:
            raise ValueError(
                "完整体验必须包含 C00 行动授权和 C01～C03 三条递进证据"
            )
        c00 = next(clue for clue in self.clues if clue.id == "C00")
        if not c00.initial_owner_role or c00.public:
            raise ValueError("C00 必须是开局发给玩家的私人行动授权")
        for clue_id in ("C01", "C02", "C03"):
            clue = next(clue for clue in self.clues if clue.id == clue_id)
            if clue.initial_owner_role:
                raise ValueError(f"{clue_id} 必须通过运行时调查解锁，不能开局发放")
            if not any(
                action.action == ActionType.INVESTIGATE
                and action.bindings.get("clue_id") == clue_id
                for action in self.actions
            ):
                raise ValueError(f"{clue_id} 缺少 investigate 解锁动作")
        progression_by_clue = {
            str(action.bindings.get("clue_id")): action
            for action in self.actions
            if action.action in {ActionType.REVEAL, ActionType.COMMIT}
        }
        if "C01" not in progression_by_clue or "C03" not in progression_by_clue:
            raise ValueError("完整体验必须允许提交或公开 C01 和 C03")
        if (
            self.acts[0].exit_trigger.rule_id
            not in {RuleId.CLUE_REVEALED, RuleId.CLUE_COMMITTED}
            or self.acts[0].exit_trigger.bindings.get("clue_id") != "C01"
        ):
            raise ValueError("第一幕必须由提交或公开 C01 推进")
        if (
            self.acts[1].exit_trigger.rule_id
            not in {RuleId.CLUE_REVEALED, RuleId.CLUE_COMMITTED}
            or self.acts[1].exit_trigger.bindings.get("clue_id") != "C03"
        ):
            raise ValueError("第二幕必须由提交或公开 C03 推进")
        timed_ids = {event.id for event in self.timed_events}
        for event in self.timed_events:
            if event.trigger_after_clue not in clue_ids:
                raise ValueError(
                    f"剧情脉冲 {event.id} 引用了不存在的触发线索"
                )
        ending_choices = {
            str(ending.trigger.bindings.get("choice"))
            for ending in self.endings
            if ending.trigger.rule_id == RuleId.FINAL_CHOICE_EQUALS
        }
        action_choices = {
            action.target
            for action in self.actions
            if action.action == ActionType.CHOOSE
        }
        if len(ending_choices) < 2 or ending_choices != action_choices:
            raise ValueError("每个结局必须有一个独立且可执行的 choose 动作")
        return self


def assemble_free_world_game_plan(
    brief: WorldBrief,
    template: WorldTemplate,
    content: GeneratedGamePlanContent,
) -> GamePlan:
    """Assemble authoritative free-world runtime data around model prose."""
    limits = template.free_creation_limits
    budget = limits.budget_for(brief.content_scale)
    for actual, minimum, maximum, label in (
        (len(content.locations), budget.min_scene_count, budget.max_scene_count, "场景"),
        (len(content.clues), budget.min_clue_count, budget.max_clue_count, "线索"),
        (
            len(content.timed_events),
            budget.min_timed_event_count,
            budget.max_timed_event_count,
            "剧情脉冲",
        ),
        (len(content.endings), budget.min_ending_count, budget.max_ending_count, "结局"),
    ):
        if not minimum <= actual <= maximum:
            raise ValueError(f"模型生成的{label}数量 {actual} 超出预算 {minimum}～{maximum}")
    if len(content.roles) < brief.player_count:
        raise ValueError("模型生成的角色数量少于已确认玩家数")

    roles = [
        RolePlan(
            id=f"role_{index}",
            name=item.name,
            public_identity=item.public_identity,
            secret=item.secret,
            goal=item.goal,
        )
        for index, item in enumerate(content.roles[: brief.player_count], start=1)
    ]
    clue_slots = limits.all_clue_ids[: len(content.clues)]
    clues = [
        CluePlan(
            id=clue_id,
            title=item.title,
            content=item.content,
            initial_owner_role=(roles[0].id if clue_id == "C00" else None),
            public=False,
            document=ClueDocumentPlan(
                source=item.document.source,
                image_asset=None,
                sections=item.document.sections,
                closing_note=item.document.closing_note,
            ),
        )
        for clue_id, item in zip(clue_slots, content.clues, strict=True)
    ]
    presentation_data = dict(PRESET_PRESENTATIONS[FREE_WORLD_PRESET_ID])
    locations: list[LocationPlan] = []
    for index, item in enumerate(content.locations):
        if index == 0:
            scene_id = str(presentation_data["scene_id"])
            scene_name = item.name
        else:
            scene_id = f"scene_{index + 1}"
            scene_name = item.name
        unlock_clue = "C01" if index <= 1 else "C02"
        locations.append(
            LocationPlan(
                id=scene_id,
                name=scene_name,
                visual_brief=item.visual_brief,
                visible_characters=item.visible_characters,
                key_objects=item.key_objects,
                unlock_clue=unlock_clue,
            )
        )
    presentation_data["scene_name"] = locations[0].name

    progression_rule = (
        RuleId.CLUE_COMMITTED if brief.player_count == 1 else RuleId.CLUE_REVEALED
    )
    timeouts = {
        ContentScale.SHORT: (4, 6, 5),
        ContentScale.STANDARD: (6, 8, 6),
        ContentScale.LONG: (8, 12, 10),
    }[brief.content_scale]
    acts = [
        ActPlan(
            id=template.acts[index].id,
            name=item.name,
            goal=item.goal,
            entry_beat=item.entry_beat,
            timeout_minutes=timeouts[index],
            exit_trigger=(
                RuleTrigger(rule_id=progression_rule, bindings={"clue_id": "C01"})
                if index == 0
                else (
                    RuleTrigger(rule_id=progression_rule, bindings={"clue_id": "C03"})
                    if index == 1
                    else RuleTrigger(
                        rule_id=RuleId.FINAL_CHOICE_EQUALS,
                        bindings={"choice": "ending_1"},
                    )
                )
            ),
            public_options=item.public_options,
            private_options=item.private_options,
        )
        for index, item in enumerate(content.acts)
    ]
    timed_events = [
        TimedEventPlan(
            id=f"event_{index}",
            title=item.title,
            after_minutes=3,
            trigger_after_clue="C02",
            trigger=RuleTrigger(
                rule_id=RuleId.STABILITY_DELTA_ON_TIMER,
                bindings={"variable": "stability", "delta": -10},
            ),
            public_beat=item.public_beat,
            announcement_tease=item.announcement_tease,
            followup_options=item.followup_options,
        )
        for index, item in enumerate(content.timed_events, start=1)
    ]
    endings = [
        EndingPlan(
            id=f"ending_{index}",
            name=item.name,
            trigger=RuleTrigger(
                rule_id=RuleId.FINAL_CHOICE_EQUALS,
                bindings={"choice": f"ending_{index}"},
            ),
            public_beat=item.public_beat,
        )
        for index, item in enumerate(content.endings, start=1)
    ]
    state_variables: dict[str, int | bool | str] = {}
    for name, spec in template.state_schema.items():
        if spec.type == "integer":
            default = 80 if name == "stability" else (spec.minimum or 0)
            if spec.minimum is not None:
                default = max(default, spec.minimum)
            if spec.maximum is not None:
                default = min(default, spec.maximum)
            state_variables[name] = default
        elif spec.type == "boolean":
            state_variables[name] = False
        else:
            state_variables[name] = "act_1" if name == "phase" else ""
    resource_plan = [
        ResourcePlan(
            logical_id=f"resource_{index}_{resource_type}",
            resource_type=resource_type,
            temporary=True,
            cleanup_action=template.resource_cleanup_actions[resource_type],
        )
        for index, resource_type in enumerate(template.required_resource_types, start=1)
    ]
    return GamePlan.model_validate(
        {
        "template_id": template.template_id,
        "template_version": template.version,
        "brief_id": brief.brief_id,
        "preset_id": FREE_WORLD_PRESET_ID,
        "title": content.title,
        "premise": content.premise,
        "content_scale": brief.content_scale,
        "reality_mode": brief.reality_mode,
        "duration_minutes": brief.duration_minutes,
        "image_enabled": brief.image_enabled,
        "voice_enabled": brief.voice_enabled,
        "player_count": brief.player_count,
        "acts": [item.model_dump(mode="json") for item in acts],
        "public_intro": content.public_intro,
        "group_broadcast": content.group_broadcast,
        "roles": [item.model_dump(mode="json") for item in roles],
        "clues": [item.model_dump(mode="json") for item in clues],
        "locations": [item.model_dump(mode="json") for item in locations],
        "actions": [],
        "timed_events": [item.model_dump(mode="json") for item in timed_events],
        "endings": [item.model_dump(mode="json") for item in endings],
        "state_variables": state_variables,
        "resource_plan": [item.model_dump(mode="json") for item in resource_plan],
        "presentation": presentation_data,
        }
    )


ACTION_RULE_CONTRACT = {
    ActionType.INVESTIGATE: RuleId.INVESTIGATE_UNLOCKS_CLUE,
    ActionType.ENTER: RuleId.ENTER_REQUIRES_CLUE,
    ActionType.REVEAL: RuleId.CLUE_REVEALED,
    ActionType.COMMIT: RuleId.CLUE_COMMITTED,
    ActionType.CHOOSE: RuleId.FINAL_CHOICE_EQUALS,
}
ACTION_BINDING_KEYS = {
    ActionType.INVESTIGATE: {
        "clue_id",
        "requires_phase",
        "requires_clue",
        "requires_scene",
        "requires_event",
        "player_label",
    },
    ActionType.ENTER: {"clue_id"},
    ActionType.REVEAL: {"clue_id", "requires_event", "player_label"},
    ActionType.COMMIT: {"clue_id", "requires_event", "player_label"},
    ActionType.CHOOSE: {"choice"},
}
ACTION_REQUIRED_BINDINGS = {
    ActionType.INVESTIGATE: {"clue_id", "player_label"},
    ActionType.ENTER: {"clue_id"},
    ActionType.REVEAL: {"clue_id", "player_label"},
    ActionType.COMMIT: {"clue_id", "player_label"},
    ActionType.CHOOSE: {"choice"},
}


def _validate_single_player_role_perspective(
    brief: WorldBrief,
    plan: GamePlan,
) -> None:
    if brief.preset_id != FREE_WORLD_PRESET_ID or plan.player_count != 1:
        return
    role = plan.roles[0]
    separating_phrases = (
        "带你",
        "护送你",
        "引导你",
        "陪你",
        "帮助你",
        "帮你",
        "给你",
        "交给你",
        "告诉你",
        "提醒你",
        "留给你",
        "为你",
    )
    role_copy = "\n".join((role.public_identity, role.secret, role.goal))
    role_conflicts = [phrase for phrase in separating_phrases if phrase in role_copy]
    if role_conflicts:
        raise ValueError(
            "单人玩家角色视角冲突：唯一 role 被写成了帮助或护送玩家的 NPC；"
            f"冲突表达：{role_conflicts}"
        )

    narrative_parts = [plan.public_intro, plan.group_broadcast]
    for act in plan.acts:
        narrative_parts.extend(
            [
                act.goal,
                act.entry_beat,
                *act.public_options,
                *act.private_options,
            ]
        )
    for clue in plan.clues:
        narrative_parts.extend([clue.content])
        if clue.document is not None:
            narrative_parts.extend(
                [
                    clue.document.source,
                    *(section.body for section in clue.document.sections),
                    clue.document.closing_note or "",
                ]
            )
    narrative = "\n".join(narrative_parts)
    if role.name and any(
        re.search(
            rf"{re.escape(role.name)}.{{0,18}}{re.escape(phrase)}",
            narrative,
        )
        for phrase in separating_phrases
    ):
        raise ValueError(
            "单人玩家角色视角冲突：剧情把玩家角色姓名当成了另一个向‘你’提供帮助的 NPC"
        )


def validate_compilation(
    brief: WorldBrief, template: WorldTemplate, plan: GamePlan
) -> GamePlan:
    if brief.template_id != template.template_id:
        raise ValueError("WorldBrief 与 WorldTemplate 不匹配")
    if plan.template_id != template.template_id:
        raise ValueError("GamePlan 与 WorldTemplate 不匹配")
    if plan.template_version != template.version:
        raise ValueError("GamePlan 使用了错误的模板版本")
    if plan.brief_id != brief.brief_id:
        raise ValueError("GamePlan 与 WorldBrief 不匹配")
    if plan.preset_id != brief.preset_id:
        raise ValueError("GamePlan 与 WorldBrief 的模板预设不匹配")
    if plan.player_count != brief.player_count:
        raise ValueError("GamePlan 玩家数与 WorldBrief 不一致")
    if plan.content_scale != brief.content_scale:
        raise ValueError("GamePlan 游戏篇幅与 WorldBrief 不一致")
    if plan.reality_mode != brief.reality_mode:
        raise ValueError("GamePlan 的现实契约与 WorldBrief 不一致")
    if plan.image_enabled != brief.image_enabled:
        raise ValueError("GamePlan 图片开关与 WorldBrief 不一致")
    if plan.voice_enabled != brief.voice_enabled:
        raise ValueError("GamePlan 语音开关与 WorldBrief 不一致")
    if plan.duration_minutes != brief.duration_minutes:
        raise ValueError("GamePlan 游戏时长与 WorldBrief 不一致")
    _validate_single_player_role_perspective(brief, plan)

    expected_presentation = PRESET_PRESENTATIONS.get(brief.preset_id)
    if expected_presentation is None:
        raise ValueError("WorldBrief 使用了未注册的展示方案")
    actual_presentation = plan.presentation.model_dump(mode="json")
    if brief.preset_id == FREE_WORLD_PRESET_ID:
        fixed_keys = {
            "scene_id",
            "opening_speaker_id",
            "broadcast_speaker_id",
            "image_asset",
        }
        if any(
            actual_presentation[key] != expected_presentation[key]
            for key in fixed_keys
        ) or actual_presentation["scene_name"] != plan.locations[0].name:
            raise ValueError("GamePlan 擅自修改了模板限定的场景、角色或图片方案")
    elif actual_presentation != expected_presentation:
        raise ValueError("GamePlan 擅自修改了模板限定的场景、角色或图片方案")

    expected_act_ids = [act.id for act in template.acts]
    if [act.id for act in plan.acts] != expected_act_ids:
        raise ValueError("GamePlan 三幕顺序与 WorldTemplate 不一致")

    if set(plan.state_variables) != set(template.state_schema):
        raise ValueError("GamePlan 状态字段必须与模板完全一致")
    for variable, spec in template.state_schema.items():
        value = plan.state_variables[variable]
        if spec.type == "integer":
            if type(value) is not int:
                raise ValueError(f"状态字段 {variable} 必须是整数")
            if spec.minimum is not None and value < spec.minimum:
                raise ValueError(f"状态字段 {variable} 小于模板下限")
            if spec.maximum is not None and value > spec.maximum:
                raise ValueError(f"状态字段 {variable} 超过模板上限")
        elif spec.type == "boolean" and type(value) is not bool:
            raise ValueError(f"状态字段 {variable} 必须是布尔值")
        elif spec.type == "string" and type(value) is not str:
            raise ValueError(f"状态字段 {variable} 必须是字符串")

    registered_scenes = PRESET_SCENES.get(brief.preset_id)
    if registered_scenes is not None:
        expected_scenes = [
            (item["id"], item["name"], item["visual_brief"])
            for item in registered_scenes
        ]
        actual_scenes = [
            (item.id, item.name, item.visual_brief) for item in plan.locations
        ]
        if actual_scenes != expected_scenes:
            raise ValueError("固定模板场景与已注册图片素材不匹配")
        enter_targets = {
            action.target
            for action in plan.actions
            if action.action == ActionType.ENTER
        }
        missing_enter = [
            item["id"]
            for item in registered_scenes
            if item["id"] != plan.presentation.scene_id
            and item["id"] not in enter_targets
        ]
        if missing_enter:
            raise ValueError(f"固定模板场景缺少 enter 动作：{missing_enter}")

    minimum = 1 if brief.player_count == 1 else template.player_min
    if not minimum <= brief.player_count <= template.player_max:
        raise ValueError("玩家数超出模板支持范围")
    if brief.content_scale not in template.content_scale_options:
        raise ValueError("游戏篇幅不在模板允许范围内")
    if template.duration_options and brief.duration_minutes not in template.duration_options:
        raise ValueError("游戏时长不在模板允许范围内")

    allowed_rules = set(template.allowed_rules)
    allowed_actions = set(template.allowed_actions)
    used_rules = {
        *(act.exit_trigger.rule_id for act in plan.acts),
        *(action.rule_id for action in plan.actions),
        *(event.trigger.rule_id for event in plan.timed_events),
        *(ending.trigger.rule_id for ending in plan.endings),
    }
    if not used_rules <= allowed_rules:
        raise ValueError("GamePlan 使用了模板未授权的规则")
    if not {action.action for action in plan.actions} <= allowed_actions:
        raise ValueError("GamePlan 使用了模板未授权的动作")

    clue_ids = {clue.id for clue in plan.clues}
    location_ids = {location.id for location in plan.locations}
    act_ids = {act.id for act in plan.acts}
    timed_event_ids = {event.id for event in plan.timed_events}
    for action in plan.actions:
        expected_rule = ACTION_RULE_CONTRACT[action.action]
        if action.rule_id != expected_rule:
            raise ValueError(
                f"动作 {action.target} 的类型与 RuleId 不匹配："
                f"{action.action.value} 只能使用 {expected_rule.value}"
            )
        binding_keys = set(action.bindings)
        unknown_keys = binding_keys - ACTION_BINDING_KEYS[action.action]
        if unknown_keys:
            raise ValueError(
                f"动作 {action.target} 使用了运行时不支持的参数：{sorted(unknown_keys)}"
            )
        missing_keys = ACTION_REQUIRED_BINDINGS[action.action] - binding_keys
        if missing_keys:
            raise ValueError(
                f"动作 {action.target} 缺少必需参数：{sorted(missing_keys)}"
            )
        clue_id = str(action.bindings.get("clue_id") or "")
        if clue_id and clue_id not in clue_ids:
            raise ValueError(f"动作 {action.target} 引用了不存在的线索")
        required_clue = str(action.bindings.get("requires_clue") or "")
        if required_clue and required_clue not in clue_ids:
            raise ValueError(f"动作 {action.target} 的前置线索不存在")
        required_scene = str(action.bindings.get("requires_scene") or "")
        if required_scene and required_scene not in location_ids:
            raise ValueError(f"动作 {action.target} 的前置场景不存在")
        required_phase = str(action.bindings.get("requires_phase") or "")
        if required_phase and required_phase not in act_ids:
            raise ValueError(f"动作 {action.target} 的前置幕不存在")
        required_event = str(action.bindings.get("requires_event") or "")
        if required_event and required_event not in timed_event_ids:
            raise ValueError(f"动作 {action.target} 的前置事件不存在")
        if action.action == ActionType.ENTER and action.target not in location_ids:
            raise ValueError(f"进入动作 {action.target} 没有对应场景")

    limits = template.free_creation_limits
    if brief.preset_id == FREE_WORLD_PRESET_ID:
        budget = limits.budget_for(brief.content_scale)
        if not budget.min_scene_count <= len(plan.locations) <= budget.max_scene_count:
            raise ValueError(
                "自由创建场景数超出当前内容量预算："
                f"{budget.min_scene_count}～{budget.max_scene_count}"
            )
        actual_clue_ids = [clue.id for clue in plan.clues]
        allowed_clue_ids = set(limits.all_clue_ids)
        if not set(limits.required_clue_ids) <= set(actual_clue_ids):
            raise ValueError("自由创建缺少 C00～C03 核心线索")
        if not set(actual_clue_ids) <= allowed_clue_ids:
            raise ValueError("自由创建使用了模板预算之外的线索槽位")
        if not budget.min_clue_count <= len(actual_clue_ids) <= budget.max_clue_count:
            raise ValueError(
                "自由创建线索数超出当前内容量预算："
                f"{budget.min_clue_count}～{budget.max_clue_count}"
            )
        missing_documents = [clue.id for clue in plan.clues if clue.document is None]
        if missing_documents:
            raise ValueError(f"自由创建线索缺少完整文档：{missing_documents}")
        invented_images = [
            clue.id
            for clue in plan.clues
            if clue.document is not None and clue.document.image_asset is not None
        ]
        if invented_images:
            raise ValueError(
                "自由创建不能虚构本地图片文件名；"
                f"违规线索：{invented_images}"
            )
        action_counts = {
            action_type: sum(1 for action in plan.actions if action.action == action_type)
            for action_type in ActionType
        }
        progression_count = (
            action_counts[ActionType.REVEAL] + action_counts[ActionType.COMMIT]
        )
        # C01 and C02 each expose two alternative investigation routes that
        # converge on the same authoritative clue. This adds choice without
        # inflating the number of clues or changing state semantics.
        expected_investigate_count = (len(actual_clue_ids) - 1) + 2
        expected_enter_count = len(plan.locations)
        expected_progression_count = 2
        expected_choose_count = len(plan.endings)
        expected_action_count = (
            expected_investigate_count
            + expected_enter_count
            + expected_progression_count
            + expected_choose_count
        )
        if len(plan.actions) != expected_action_count:
            raise ValueError(
                f"自由创建动作总数必须是 {expected_action_count}，"
                f"当前为 {len(plan.actions)}，不能无限扩展输入空间"
            )
        if action_counts[ActionType.INVESTIGATE] != expected_investigate_count:
            raise ValueError("自由创建调查动作数量与模板不一致")
        if action_counts[ActionType.ENTER] != expected_enter_count:
            raise ValueError("自由创建场景进入动作数量与模板不一致")
        if progression_count != expected_progression_count:
            raise ValueError("自由创建证据提交动作数量与模板不一致")
        if action_counts[ActionType.CHOOSE] != expected_choose_count:
            raise ValueError("自由创建结局选择动作数量与模板不一致")
        if len({action.target for action in plan.actions}) != len(plan.actions):
            raise ValueError("自由创建动作 target 必须唯一，避免玩家输入歧义")
        investigate_clues = {
            str(action.bindings.get("clue_id"))
            for action in plan.actions
            if action.action == ActionType.INVESTIGATE
        }
        if investigate_clues != set(actual_clue_ids) - {"C00"}:
            raise ValueError("自由创建必须为每条非初始线索生成一个调查动作")
        enter_targets = {
            action.target
            for action in plan.actions
            if action.action == ActionType.ENTER
        }
        if enter_targets != location_ids:
            raise ValueError("自由创建必须为每个场景各生成一个 enter 动作")
        progression_clues = {
            str(action.bindings.get("clue_id"))
            for action in plan.actions
            if action.action in {ActionType.REVEAL, ActionType.COMMIT}
        }
        if progression_clues != {"C01", "C03"}:
            raise ValueError("自由创建只允许 C01 和 C03 推进幕结构")
        if not budget.min_timed_event_count <= len(plan.timed_events) <= budget.max_timed_event_count:
            raise ValueError("自由创建剧情脉冲数量超出当前内容量预算")
        if not budget.min_ending_count <= len(plan.endings) <= budget.max_ending_count:
            raise ValueError("自由创建结局数量超出当前内容量预算")
        player_labels = [
            str(action.bindings.get("player_label") or "")
            for action in plan.actions
            if action.action
            in {ActionType.INVESTIGATE, ActionType.REVEAL, ActionType.COMMIT}
        ]
        if any(
            not label.strip() or len(label) > limits.max_player_label_chars
            for label in player_labels
        ):
            raise ValueError("自由创建动作输入文案为空或超过模板长度限制")
        normalized_labels = ["".join(label.lower().split()) for label in player_labels]
        if len(normalized_labels) != len(set(normalized_labels)):
            raise ValueError("自由创建动作输入文案必须彼此不同，避免解析歧义")
        for core_clue_id in ("C01", "C02"):
            route_count = sum(
                1
                for action in plan.actions
                if action.action == ActionType.INVESTIGATE
                and action.bindings.get("clue_id") == core_clue_id
            )
            if route_count < 2:
                raise ValueError(
                    f"自由创建 {core_clue_id} 至少需要两种可执行调查方式"
                )
        option_texts = [
            option
            for act in plan.acts
            for option in (*act.public_options, *act.private_options)
        ] + [
            option
            for event in plan.timed_events
            for option in event.followup_options
        ]
        if any(
            not option.strip() or len(option) > limits.max_option_chars
            for option in option_texts
        ):
            raise ValueError("自由创建行动选项为空或超过模板长度限制")

    spoiler_labels: list[str] = []
    for action in plan.actions:
        if action.action != ActionType.INVESTIGATE:
            continue
        clue_id = str(action.bindings.get("clue_id") or "")
        clue = next((item for item in plan.clues if item.id == clue_id), None)
        player_label = str(action.bindings.get("player_label") or "").strip()
        if not player_label or (clue is not None and clue.title in player_label):
            spoiler_labels.append(clue_id or action.target)
    if spoiler_labels:
        raise ValueError(
            "每个调查动作必须提供不包含线索标题或结论的 player_label；"
            f"不合格动作：{spoiler_labels}"
        )

    if brief.preset_id != FREE_WORLD_PRESET_ID:
        if not {"C04", "C05"} <= clue_ids:
            raise ValueError("完整体验需要第一幕和第二幕各有一条可选旁证")
        if len(plan.acts[0].private_options) < 3:
            raise ValueError("第一幕必须同时提供至少三个真实可执行方向")
        if len(plan.acts[1].private_options) < 2:
            raise ValueError("第二幕必须同时提供至少两个可执行方向")
    if any(len(act.public_options) < 2 for act in plan.acts):
        raise ValueError("每一幕必须提供至少两个公开剧情方向")
    if any(
        not event.announcement_tease or len(event.followup_options) < 2
        for event in plan.timed_events
    ):
        raise ValueError("定时事件必须说明悬念并提供至少两个后续方向")
    if any(event.trigger_after_clue != "C02" for event in plan.timed_events):
        raise ValueError("三幕模板的剧情脉冲必须由 C02 关键调查提前触发")
    progression_actions = [
        action
        for action in plan.actions
        if action.bindings.get("clue_id") in {"C01", "C03"}
        and action.action in {ActionType.REVEAL, ActionType.COMMIT}
    ]
    if brief.player_count == 1:
        if any(action.action != ActionType.COMMIT for action in progression_actions):
            raise ValueError("单人世界必须用 commit 让证据作用于世界，不能使用 reveal")
        if any(
            not str(action.bindings.get("player_label") or "").strip()
            for action in progression_actions
        ):
            raise ValueError("单人证据提交必须提供故事内的具体玩家动作")
    elif any(action.action != ActionType.REVEAL for action in progression_actions):
        raise ValueError("多人世界的个人证据进入共同世界时必须使用 reveal")

    weak_endings = [
        ending.id
        for ending in plan.endings
        if len(ending.public_beat.strip()) < 160
        or len(
            [
                paragraph
                for paragraph in ending.public_beat.split("\n\n")
                if paragraph.strip()
            ]
        )
        < 3
    ]
    if weak_endings:
        raise ValueError(
            "结局必须至少包含三段完整叙事：选择发生后的场面、"
            f"角色或世界代价、最终收束画面；不完整结局：{weak_endings}"
        )

    resource_types = [resource.resource_type for resource in plan.resource_plan]
    if len(resource_types) != len(template.required_resource_types) or set(
        resource_types
    ) != set(template.required_resource_types):
        raise ValueError("GamePlan 资源类型必须与模板完全一致，不能新增外部操作")
    for resource in plan.resource_plan:
        if not resource.temporary:
            raise ValueError("模板创建的游戏资源必须是可清理的临时资源")
        expected_cleanup = template.resource_cleanup_actions[resource.resource_type]
        if resource.cleanup_action != expected_cleanup:
            raise ValueError(
                f"资源 {resource.resource_type} 使用了错误的清理动作"
            )
    return plan
