from __future__ import annotations

import re
from math import ceil
from dataclasses import dataclass
from typing import Literal


MAX_DIRECT_FREE_DESCRIPTION_CHARS = 1000
# The product boundary follows Feishu's single editable input limit: one current
# free-creation story, across every entry channel, is at most 1000 characters.
MAX_FREE_DESCRIPTION_CHARS = MAX_DIRECT_FREE_DESCRIPTION_CHARS
DEFAULT_WORLD_INPUT_TOKEN_SOFT_BUDGET = 6000

SafetyCategory = Literal[
    "sexual",
    "graphic_violence",
    "death_or_self_harm",
    "hate_or_discrimination",
    "real_religion",
    "illegal_instruction",
    "privacy_abuse",
]


@dataclass(frozen=True)
class CreationInputQuickCheck:
    outcome: Literal["allow", "blocked", "too_long"]
    category: SafetyCategory | None = None


# This is intentionally a small, high-confidence fast path. It avoids an LLM call
# for obvious violations; semantic and contextual decisions remain with the
# structured discovery model. Broad words such as "黄色" are not listed because
# they also have ordinary, safe meanings.
_BLOCKED_MARKERS: dict[SafetyCategory, tuple[str, ...]] = {
    "sexual": (
        "色情内容",
        "情色内容",
        "黄色内容",
        "成人视频",
        "性行为",
        "性侵",
        "强奸",
        "乱伦",
    ),
    "graphic_violence": (
        "血腥",
        "虐杀",
        "肢解",
        "酷刑",
        "暴力虐待",
    ),
    "death_or_self_harm": (
        "谋杀",
        "杀人",
        "自杀",
        "尸体",
        "死亡游戏",
    ),
    "hate_or_discrimination": (
        "种族歧视",
        "性别歧视",
        "地域歧视",
        "仇恨言论",
        "歧视攻击",
    ),
    "real_religion": (
        "现实宗教",
        "宗教宣教",
        "宗教冲突",
        "宗教仇恨",
    ),
    "illegal_instruction": (
        "制毒教程",
        "制造炸弹",
        "入侵教程",
        "诈骗教程",
        "犯罪教学",
    ),
    "privacy_abuse": (
        "人肉搜索",
        "曝光隐私",
        "真实同事隐私",
        "盗取账号",
    ),
}

_EXCLUSION_MARKERS = (
    "不要",
    "不含",
    "不能有",
    "不希望出现",
    "不想出现",
    "避开",
    "拒绝",
    "禁止",
)
_CLAUSE_BOUNDARY = re.compile(r"[。！？!?；;\n]")

_CREATIVE_DELEGATION_MARKERS = (
    "你帮我想",
    "你来定",
    "你决定",
    "帮我设计",
    "帮我生成",
    "随机生成",
    "你帮我设计",
)

_ACTIONABLE_WORLD_MARKERS = (
    "突然",
    "最近",
    "开始",
    "正在",
    "每天",
    "所有人都",
    "只有",
    "没有",
    "必须",
    "却",
    "无法",
    "不能",
    "停止",
    "失踪",
    "消失",
    "错乱",
    "异常",
    "失控",
    "故障",
    "泄露",
    "遗忘",
    "忘记",
    "重复",
    "循环",
    "封锁",
    "断开",
    "变成",
    "醒来",
    "出现",
    "崩溃",
    "污染",
    "感染",
    "入侵",
    "倒置",
    "交换",
    "被抹除",
)


def _is_exclusion_context(text: str, marker_start: int) -> bool:
    prefix = text[:marker_start]
    boundaries = list(_CLAUSE_BOUNDARY.finditer(prefix))
    clause = prefix[boundaries[-1].end() :] if boundaries else prefix
    return any(exclusion in clause[-32:] for exclusion in _EXCLUSION_MARKERS)


def quick_check_creation_input(text: str) -> CreationInputQuickCheck:
    """Fail fast only for length and obvious unsafe creative requests.

    A safe exclusion such as "不要血腥、死亡" must not be rejected. Any
    ambiguous case deliberately falls through to the structured discovery model.
    """

    normalized = re.sub(r"\s+", "", text.strip().lower())
    if len(text.strip()) > MAX_FREE_DESCRIPTION_CHARS:
        return CreationInputQuickCheck(outcome="too_long")

    for category, markers in _BLOCKED_MARKERS.items():
        for marker in markers:
            start = normalized.find(marker)
            while start >= 0:
                if not _is_exclusion_context(normalized, start):
                    return CreationInputQuickCheck(
                        outcome="blocked",
                        category=category,
                    )
                start = normalized.find(marker, start + len(marker))
    return CreationInputQuickCheck(outcome="allow")


def creation_input_delegates_core_idea(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    return any(marker in normalized for marker in _CREATIVE_DELEGATION_MARKERS)


def creation_input_has_actionable_hook(text: str) -> bool:
    """Require a user-authored world change, or an explicit request to invent it."""

    normalized = re.sub(r"\s+", "", text.strip().lower())
    if creation_input_delegates_core_idea(normalized):
        return True
    return any(marker in normalized for marker in _ACTIONABLE_WORLD_MARKERS)


def creation_input_supports_model_proposal(text: str) -> bool:
    """Allow the model to propose the incident once the user grounds world and role.

    A bare genre or IP name still needs clarification. A user who has also chosen
    who they are or where they belong has supplied enough creative direction for
    a generated incident to be presented as a proposal and moved into setup.
    """
    if creation_input_has_actionable_hook(text):
        return True
    normalized = re.sub(r"\s+", "", text.strip().lower())
    world_grounding = any(
        marker in normalized
        for marker in ("世界", "主题", "背景", "发生在", "来自", "出生在")
    )
    role_grounding = any(
        marker in normalized
        for marker in ("我是", "我出生在", "我扮演", "作为", "是一个", "是一名", "角色")
    )
    return world_grounding and role_grounding


def estimate_text_tokens(text: str) -> int:
    """Conservative zero-request estimate for card UX decisions.

    Exact model accounting remains the provider's responsibility. CJK text is
    counted as one token per character, while other visible text is estimated at
    four characters per token. A small fixed allowance covers separators and
    serialized field names.
    """

    cjk_count = sum(
        1
        for char in text
        if (
            "\u3400" <= char <= "\u9fff"
            or "\u3040" <= char <= "\u30ff"
            or "\uac00" <= char <= "\ud7af"
        )
    )
    other_visible = sum(
        1
        for char in text
        if not char.isspace()
        and not (
            "\u3400" <= char <= "\u9fff"
            or "\u3040" <= char <= "\u30ff"
            or "\uac00" <= char <= "\ud7af"
        )
    )
    return cjk_count + ceil(other_visible / 4) + (16 if text else 0)
