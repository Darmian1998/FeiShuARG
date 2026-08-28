from __future__ import annotations

import json
from pathlib import Path
import re

from pydantic import BaseModel, ConfigDict, Field

from .creation_slots import is_immediate_start_request
from .player_limits import MULTIPLAYER_MAX_PLAYERS, MULTIPLAYER_MIN_PLAYERS
from .world_schema import GamePlan, RealityMode, WorldBrief


CHINESE_SELECTION_NUMBERS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}
SELECTION_NUMBER_PATTERN = r"[1-9]\d*|[一二三四五六七八九十]"
SELECTION_QUESTION_MARKERS = (
    "怎么样",
    "如何",
    "是什么",
    "有什么",
    "介绍",
    "区别",
    "还是",
    "能不能",
    "可以吗",
    "是否",
)
SELECTION_NEGATION_MARKERS = (
    "不要",
    "别选",
    "不选",
    "不想选",
    "不想要",
    "不想玩",
    "不是",
)


class TemplateCatalogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=64)
    version: str = Field(pattern=r"^\d+\.\d+$")
    sort_order: int = Field(ge=1, le=100)
    emoji: str = Field(min_length=1, max_length=8)
    name: str = Field(min_length=2, max_length=64)
    mood: str = Field(min_length=2, max_length=80)
    reality_mode: RealityMode
    player_identity: str = Field(min_length=2, max_length=100)
    opening: str = Field(min_length=4, max_length=300)
    final_decision: str = Field(min_length=4, max_length=200)
    customization_hint: str = Field(min_length=4, max_length=200)
    aliases: list[str] = Field(min_length=1, max_length=16)
    brief_file: str
    plan_file: str
    enabled: bool = True


def load_bundled_template_records() -> list[dict]:
    content_root = Path(__file__).resolve().parents[1] / "content"
    catalog = json.loads(
        (content_root / "template_catalog.json").read_text(encoding="utf-8")
    )
    records: list[dict] = []
    for raw_item in catalog:
        item = TemplateCatalogItem.model_validate(raw_item)
        brief = WorldBrief.model_validate_json(
            (content_root / item.brief_file).read_text(encoding="utf-8")
        )
        plan = GamePlan.model_validate_json(
            (content_root / item.plan_file).read_text(encoding="utf-8")
        )
        if brief.preset_id != item.preset_id or plan.preset_id != item.preset_id:
            raise ValueError(f"模板目录与脚本不匹配：{item.preset_id}")
        if brief.reality_mode != item.reality_mode or plan.reality_mode != item.reality_mode:
            raise ValueError(f"模板目录与现实契约不匹配：{item.preset_id}")
        records.append(
            {
                "preset_id": item.preset_id,
                "version": item.version,
                "sort_order": item.sort_order,
                "enabled": item.enabled,
                "catalog_json": item.model_dump(mode="json"),
                "brief_json": brief.model_dump(mode="json"),
                "single_plan_json": plan.model_dump(mode="json"),
            }
        )
    return records


def bootstrap_template_registry(store) -> None:
    store.sync_template_presets(load_bundled_template_records())


def render_template_catalog(
    records: list[dict],
    *,
    preferred_play_mode: str | None = None,
    preferred_player_count: int | None = None,
    preferred_content_scale: str | None = None,
) -> str:
    lines = [f"**{len(records)} 个世界已经准备好了**", ""]
    for record in sorted(records, key=lambda item: item["sort_order"]):
        catalog = record["catalog_json"]
        lines.extend(
            [
                f"**{catalog['sort_order']}️⃣ {catalog['emoji']} {catalog['name']}**",
                f"- 整体感觉：{catalog['mood']}",
                f"- 你会是：{catalog['player_identity']}",
                f"- 故事从这里开始：{catalog['opening']}",
                f"- 最后要面对：{catalog['final_decision']}",
                "",
            ]
        )
    confirmed: list[str] = []
    remaining: list[str] = []
    if preferred_play_mode == "single":
        confirmed.append("单人体验")
    elif preferred_play_mode == "multiplayer":
        confirmed.append(
            f"{preferred_player_count} 人多人体验"
            if preferred_player_count
            else "多人体验"
        )
        remaining.append("具体参与成员")
    else:
        remaining.append(
            f"参与方式（单人，或 {MULTIPLAYER_MIN_PLAYERS}～"
            f"{MULTIPLAYER_MAX_PLAYERS} 人多人）"
        )

    scale_labels = {"short": "轻量", "standard": "完整", "long": "丰富"}
    if preferred_content_scale in scale_labels:
        confirmed.append(f"{scale_labels[preferred_content_scale]}内容")
    else:
        remaining.append("内容量")
    remaining.append("想避开的题材")

    lines.extend(["---", "这里列的是**故事模板**。"])
    if confirmed:
        lines.extend(
            [
                f"已经保留：**{'、'.join(confirmed)}**。",
                "选中世界后会直接沿用，不会重复询问已经确认的设置。",
            ]
        )
    lines.extend(
        [
            f"之后还需要确认：{'、'.join(remaining)}。",
            "",
            "想进入哪一个，直接说序号或名字就可以。",
        ]
    )
    return "\n".join(lines)


def build_template_selection_candidates(records: list[dict]) -> list[dict]:
    candidates: list[dict] = []
    for record in sorted(records, key=lambda item: item["sort_order"]):
        catalog = record["catalog_json"]
        candidates.append(
            {
                "preset_id": record["preset_id"],
                "sort_order": int(record["sort_order"]),
                "name": catalog["name"],
                "mood": catalog["mood"],
                "player_identity": catalog["player_identity"],
                "opening": catalog["opening"][:160],
                "aliases": list(catalog["aliases"]),
            }
        )
    return candidates


def normalize_template_selection(message: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:]+", "", message.strip().lower())


def is_template_selection_question(message: str, normalized: str) -> bool:
    return (
        any(mark in message for mark in ("?", "？"))
        or normalized.endswith("吗")
        or any(marker in normalized for marker in SELECTION_QUESTION_MARKERS)
    )


def _selection_number(raw_value: str) -> int | None:
    return (
        int(raw_value)
        if raw_value.isdigit()
        else CHINESE_SELECTION_NUMBERS.get(raw_value)
    )


def extract_template_order(message: str) -> int | None:
    clauses = [
        normalize_template_selection(clause)
        for clause in re.split(r"[，,。；;]+", message)
        if clause.strip()
    ]
    if len(clauses) > 1:
        first_clause = re.fullmatch(
            rf"(?:第)?({SELECTION_NUMBER_PATTERN})"
            rf"(?:个(?!人)|号)?(?:模板|世界|剧本)?(?:吧|啦|呀|啊|呢|哦|了)?",
            clauses[0],
        )
        if first_clause is not None:
            return _selection_number(first_clause.group(1))
    normalized = normalize_template_selection(message)
    leading_selection = re.match(
        rf"^(?:第)?({SELECTION_NUMBER_PATTERN})"
        rf"(?:个(?!人)|号)?(?:模板|世界|剧本)?",
        normalized,
    )
    if (
        leading_selection is not None
        and is_immediate_start_request(normalized[leading_selection.end() :])
    ):
        return _selection_number(leading_selection.group(1))
    if any(marker in normalized for marker in SELECTION_NEGATION_MARKERS):
        return None
    if is_template_selection_question(message, normalized):
        return None
    normalized = re.sub(r"(?:吧|啦|呀|啊|呢|哦|了)+$", "", normalized)

    explicit_matches = re.findall(
        rf"第({SELECTION_NUMBER_PATTERN})(?:个(?!人)|号)?(?:模板|世界|剧本)?",
        normalized,
    )
    if explicit_matches:
        if len(set(explicit_matches)) != 1:
            return None
        return _selection_number(explicit_matches[0])

    exact_match = re.fullmatch(
        rf"(?:第)?({SELECTION_NUMBER_PATTERN})"
        rf"(?:个(?!人)|号)?(?:模板|世界|剧本)?",
        normalized,
    )
    if exact_match is not None:
        return _selection_number(exact_match.group(1))

    cue_match = re.search(
        rf"(?:选择|选|进入|想玩|要玩|就玩|就要)(?:第)?"
        rf"({SELECTION_NUMBER_PATTERN})"
        rf"(?:个(?!人)|号)?(?:模板|世界|剧本)?$",
        normalized,
    )
    if cue_match is None:
        cue_match = re.search(
            rf"(?:模板|世界|剧本)({SELECTION_NUMBER_PATTERN})$",
            normalized,
        )
    return _selection_number(cue_match.group(1)) if cue_match else None


def resolve_template_selection(records: list[dict], message: str) -> str | None:
    normalized = normalize_template_selection(message)
    if any(marker in normalized for marker in SELECTION_NEGATION_MARKERS):
        return None
    selected_order = extract_template_order(message)
    if selected_order is None and is_template_selection_question(message, normalized):
        return None

    for record in records:
        catalog = record["catalog_json"]
        if selected_order == int(catalog["sort_order"]):
            return record["preset_id"]
        named_aliases = [
            alias
            for alias in catalog["aliases"]
            if not re.fullmatch(
                r"(?:第[一二三四五六七八九十]+个|"
                r"模板[一二三四五六七八九十]+|(?:选择|选)\d+)",
                alias,
            )
        ]
        if any(alias.lower() in normalized for alias in named_aliases):
            return record["preset_id"]
    return None
