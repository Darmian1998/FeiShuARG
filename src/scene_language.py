from __future__ import annotations

import re


SCENE_MOVE_MARKERS = (
    "进入",
    "前往",
    "去往",
    "移动到",
    "来到",
    "走进",
    "回到",
    "返回",
    "回去",
    "去",
)


def normalize_scene_text(text: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:]+", "", text.strip().lower())


def scene_aliases(name: str, all_names: list[str]) -> set[str]:
    normalized_name = normalize_scene_text(name)
    normalized_all = [normalize_scene_text(item) for item in all_names]
    aliases = {normalized_name}
    for length in range(3, min(6, len(normalized_name)) + 1):
        suffix = normalized_name[-length:]
        if all(
            other == normalized_name or suffix not in other
            for other in normalized_all
        ):
            aliases.add(suffix)
    return aliases


def resolve_scene_name(text: str, names: list[str]) -> str | None:
    normalized = normalize_scene_text(text)
    if not any(marker in normalized for marker in SCENE_MOVE_MARKERS):
        return None
    matches: list[tuple[int, str]] = []
    for name in names:
        matched_aliases = [
            alias for alias in scene_aliases(name, names) if alias in normalized
        ]
        if matched_aliases:
            matches.append((max(len(alias) for alias in matched_aliases), name))
    return max(matches, default=(0, None))[1]


def is_scene_navigation_request(text: str, names: list[str]) -> bool:
    return resolve_scene_name(text, names) is not None
