from __future__ import annotations

from dataclasses import dataclass
import re

from ..store import Store


@dataclass(frozen=True)
class MemoryContext:
    messages: list[dict[str, str]]
    estimated_tokens: int
    total_stored_messages: int


class MemoryManager:
    def __init__(self, store: Store) -> None:
        self.store = store

    def build_context(
        self,
        app_id: str,
        open_id: str,
        scope_key: str,
        *,
        query: str,
        token_budget: int,
    ) -> MemoryContext:
        stored = self.store.dialog_memory(app_id, open_id, scope_key)
        selected = self.select_messages(
            stored,
            query=query,
            token_budget=token_budget,
        )
        return MemoryContext(
            messages=selected,
            estimated_tokens=sum(self.estimate_tokens(item) for item in selected),
            total_stored_messages=len(stored),
        )

    @classmethod
    def select_messages(
        cls,
        messages: list[dict[str, str]],
        *,
        query: str,
        token_budget: int,
    ) -> list[dict[str, str]]:
        if not messages or token_budget <= 0:
            return []
        costs = [cls.estimate_tokens(item) for item in messages]
        selected: set[int] = set()
        used = 0

        recent_budget = max(1, int(token_budget * 0.55))
        for index in range(len(messages) - 1, -1, -1):
            cost = costs[index]
            if used + cost > recent_budget and selected:
                break
            if used + cost <= token_budget:
                selected.add(index)
                used += cost

        query_terms = cls._terms(query)
        candidates: list[tuple[int, int, int]] = []
        for index, item in enumerate(messages):
            if index in selected:
                continue
            content = item.get("content", "")
            relevance = len(query_terms & cls._terms(content))
            importance = 0
            if item.get("intent"):
                importance += 4
            if any(
                marker in content
                for marker in (
                    "已确认",
                    "我选择",
                    "我想",
                    "不要",
                    "设定",
                    "单人",
                    "多人",
                    "目标",
                    "规则",
                    "改成",
                    "图片",
                )
            ):
                importance += 2
            candidates.append((relevance, importance, index))

        for relevance, importance, index in sorted(
            candidates, key=lambda item: (item[0], item[1], item[2]), reverse=True
        ):
            if relevance == 0 and importance == 0:
                continue
            cost = costs[index]
            if used + cost <= token_budget:
                selected.add(index)
                used += cost

        return [messages[index] for index in sorted(selected)]

    @staticmethod
    def project_for_routing(
        messages: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        projected: list[dict[str, str]] = []
        for item in messages:
            intent = item.get("intent")
            if not intent:
                continue
            projected.append(
                {
                    "role": "assistant",
                    "content": f"上一轮已确认意图：{intent}",
                    "intent": intent,
                }
            )
        return projected

    @staticmethod
    def estimate_tokens(message: dict[str, str]) -> int:
        content = message.get("content", "")
        cjk = len(re.findall(r"[\u3400-\u9fff]", content))
        non_cjk = len(content) - cjk
        return 6 + cjk + (non_cjk + 3) // 4

    @staticmethod
    def _terms(text: str) -> set[str]:
        lowered = text.lower()
        terms = set(re.findall(r"[a-z0-9_]+", lowered))
        for sequence in re.findall(r"[\u3400-\u9fff]+", lowered):
            if len(sequence) == 1:
                terms.add(sequence)
            else:
                terms.update(
                    sequence[index : index + 2]
                    for index in range(len(sequence) - 1)
                )
        return terms
