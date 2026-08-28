from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

from .player_limits import (
    CHINESE_PLAYER_COUNTS,
    MULTIPLAYER_COUNT_TOKEN_PATTERN,
)


ContentScaleSlot = Literal["short", "standard", "long"]

CONTENT_SCALE_DURATION: dict[ContentScaleSlot, int] = {
    "short": 15,
    "standard": 20,
    "long": 30,
}
CONTENT_SCALE_LABEL: dict[ContentScaleSlot, str] = {
    "short": "轻量",
    "standard": "完整",
    "long": "丰富",
}
CONTENT_SCALE_ALIASES: dict[ContentScaleSlot, tuple[str, ...]] = {
    "short": ("轻量", "短篇", "短一点", "简单一点", "快一点"),
    "standard": ("完整", "标准", "正常", "适中", "一般"),
    "long": (
        "丰富",
        "长篇",
        "详细",
        "细致",
        "多一点",
        "复杂一点",
        "细一点",
        "更多线索",
        "多线索",
        "更多支线",
        "多支线",
    ),
}


def normalize_creation_slot_text(text: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:；;]+", "", text.strip().lower())


def is_immediate_start_request(text: str) -> bool:
    """Extract an explicit start-now directive, including common short forms."""
    normalized = normalize_creation_slot_text(text)
    if (
        normalized.endswith(("吗", "么", "呢"))
        or any(
            marker in normalized
            for marker in (
                "不要开始",
                "先别开始",
                "暂时别开始",
                "还不能开始",
                "不能开始",
                "不可开始",
                "还不开始",
                "暂不开始",
                "不开始",
                "先别开",
                "暂时别开",
            )
        )
    ):
        return False
    patterns = (
        r"(?:可以|可|能)(?:直接)?(?:开始|开局)(?:了|吧)?",
        r"(?:可以|可|能)开(?:了|吧)",
        r"(?:直接|立即|马上|现在)(?:开始|开局|开)(?:了|吧)?",
        r"并(?:开始|开局)",
        r"(?:不用|无需|跳过)(?:再)?确认",
    )
    return any(re.search(pattern, normalized) for pattern in patterns)


def extract_content_scale(text: str) -> ContentScaleSlot | None:
    normalized = normalize_creation_slot_text(text)
    matches = {
        scale
        for scale, aliases in CONTENT_SCALE_ALIASES.items()
        if any(alias in normalized for alias in aliases)
    }
    return next(iter(matches)) if len(matches) == 1 else None


@dataclass(frozen=True)
class CreationPreferenceSlots:
    play_mode: Literal["single", "multiplayer"] | None = None
    player_count: int | None = None
    content_scale: ContentScaleSlot | None = None

    @property
    def has_any(self) -> bool:
        return any(
            value is not None
            for value in (self.play_mode, self.player_count, self.content_scale)
        )


def extract_creation_preference_slots(text: str) -> CreationPreferenceSlots:
    normalized = normalize_creation_slot_text(text)
    single = any(
        marker in normalized
        for marker in ("单人", "一个人", "我自己", "自己玩", "独自")
    )
    count_match = re.search(
        rf"({MULTIPLAYER_COUNT_TOKEN_PATTERN})(?:个)?人",
        normalized,
    )
    player_count = None
    if count_match is not None:
        token = count_match.group(1)
        player_count = (
            int(token) if token.isdigit() else CHINESE_PLAYER_COUNTS[token]
        )
    multiplayer = (
        "多人" in normalized
        or "一起玩" in normalized
        or "组队" in normalized
        or player_count is not None
    )
    if single and not multiplayer:
        play_mode: Literal["single", "multiplayer"] | None = "single"
        player_count = 1
    elif multiplayer and not single:
        play_mode = "multiplayer"
    else:
        play_mode = None
        if single and multiplayer:
            player_count = None
    return CreationPreferenceSlots(
        play_mode=play_mode,
        player_count=player_count,
        content_scale=extract_content_scale(normalized),
    )
