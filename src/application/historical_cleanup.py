from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re


@dataclass(frozen=True)
class HistoricalCleanupTarget:
    session_id: str
    title: str


@dataclass(frozen=True)
class HistoricalCleanupResolution:
    candidates: tuple[HistoricalCleanupTarget, ...]
    clear_all: bool = False


_CLEANUP_MARKERS = (
    "清除",
    "清理",
    "删除",
    "收掉",
    "收好",
    "移除",
)
_CLEAR_ALL_MARKERS = (
    "所有",
    "全部",
    "这一类",
    "这类",
    "同类",
    "都清除",
    "都清理",
    "都删除",
)


def _normalize(value: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:《》“”\-]+", "", value.strip().lower())


def resolve_finished_session_cleanup(
    store,
    owner_open_id: str,
    message: str,
) -> HistoricalCleanupResolution | None:
    normalized = _normalize(message)
    if not any(marker in normalized for marker in _CLEANUP_MARKERS):
        return None
    query = normalized
    for marker in (
        *_CLEANUP_MARKERS,
        *_CLEAR_ALL_MARKERS,
        "那个",
        "这些",
        "游戏",
        "历史",
        "记录",
        "相关",
    ):
        query = query.replace(marker, "")
    ranked: list[tuple[int, dict]] = []
    sessions = store.finished_sessions_for_owner(owner_open_id, limit=20)
    for session in sessions:
        title = _normalize(str(session.get("title") or ""))
        plan = dict(session.get("game_plan") or {})
        searchable = _normalize(
            " ".join(
                (
                    title,
                    str(plan.get("title") or ""),
                    str(plan.get("premise") or ""),
                )
            )
        )
        if not searchable:
            continue
        match = SequenceMatcher(None, query, searchable).find_longest_match()
        if query and match.size >= 2:
            ranked.append((match.size, session))
    if not ranked:
        ranked = [(0, session) for session in sessions]
    ranked.sort(key=lambda item: item[0], reverse=True)
    candidates = tuple(
        HistoricalCleanupTarget(
            session_id=str(session["session_id"]),
            title=str(session["title"]),
        )
        for _, session in ranked
    )
    if not candidates:
        return None
    return HistoricalCleanupResolution(
        candidates=candidates,
        clear_all=(
            len(candidates) > 1
            and any(marker in normalized for marker in _CLEAR_ALL_MARKERS)
        ),
    )
