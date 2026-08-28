from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import uuid4

from .creation_policy import (
    DEFAULT_WORLD_INPUT_TOKEN_SOFT_BUDGET,
    MAX_FREE_DESCRIPTION_CHARS,
    estimate_text_tokens,
    quick_check_creation_input,
)


FREE_DESCRIPTION_INTERACTION = "free_description_input"
WORLD_SEGMENT_FIELD = "world_segment"
WORLD_SEGMENT_ADD_ACTION = "world_segment_add"
WORLD_SEGMENT_FINISH_ACTION = "world_segment_finish"
WORLD_SEGMENT_MAX_CHARS = 1000
WORLD_STORY_MAX_CHARS = MAX_FREE_DESCRIPTION_CHARS
WORLD_DESCRIPTION_FIELD_PREFIX = "world_description_"
WORLD_DESCRIPTION_SAVE_ACTION = "world_description_save"
WORLD_DESCRIPTION_SUBMIT_ACTION = "world_description_submit"
WORLD_DESCRIPTION_HISTORY_LIMIT = 12
WORLD_DESCRIPTION_HISTORY_MAX_CHARS = 64000


class PendingInteractionStore(Protocol):
    def set_pending_interaction(
        self,
        app_id: str,
        open_id: str,
        interaction_type: str,
        payload: dict | None = None,
    ) -> None: ...

    def pending_interaction(self, app_id: str, open_id: str) -> dict | None: ...

    def clear_pending_interaction(self, app_id: str, open_id: str) -> None: ...


class WorldInputError(ValueError):
    pass


class StaleWorldInputCardError(WorldInputError):
    pass


class WorldInputContextLimitError(WorldInputError):
    def __init__(self, input_tokens: int, hard_limit: int) -> None:
        self.input_tokens = input_tokens
        self.hard_limit = hard_limit
        super().__init__(
            "这份描述内容太多，暂时无法继续整理。已保存的内容不会丢失，"
            "请精简设定后重新创建。"
        )


@dataclass(frozen=True)
class WorldInputSegment:
    segment_id: str
    text: str

    def to_payload(self) -> dict[str, str]:
        return {"segment_id": self.segment_id, "text": self.text}

    @classmethod
    def from_payload(cls, payload: object, index: int) -> "WorldInputSegment":
        if isinstance(payload, dict):
            text = str(payload.get("text") or "").strip()
            segment_id = str(payload.get("segment_id") or f"legacy_{index}")
        else:
            text = str(payload or "").strip()
            segment_id = f"legacy_{index}"
        return cls(segment_id=segment_id, text=text)


@dataclass(frozen=True)
class WorldInputState:
    collection_id: str
    mode: Literal["initial", "supplement"]
    prompt: str
    segments: tuple[WorldInputSegment, ...]
    source_segments: tuple[WorldInputSegment, ...]
    state: Literal["collecting", "compacting", "processing", "context_blocked"]
    draft_id: str | None = None
    card_message_id: str | None = None
    processed_tokens: tuple[str, ...] = ()
    compact_state: dict | None = None
    compact_version: int = 0
    revision: int = 0
    revision_history: tuple[str, ...] = ()
    token_soft_budget: int = DEFAULT_WORLD_INPUT_TOKEN_SOFT_BUDGET

    @property
    def model_input_text(self) -> str:
        if not self.compact_state:
            return self.current_text
        parts: list[str] = []
        parts.append(
            "以下是当前世界描述的结构化整理，明确事实必须保留：\n"
            + json.dumps(self.compact_state, ensure_ascii=False)
        )
        if self.segments:
            raw = "\n\n".join(segment.text for segment in self.segments)
            parts.append("以下是整理后新增的用户原文：\n" + raw)
        return "\n\n".join(parts)

    @property
    def combined_text(self) -> str:
        """Compatibility alias for the text sent to world discovery."""

        return self.model_input_text

    @property
    def source_texts(self) -> tuple[str, ...]:
        return tuple(segment.text for segment in self.source_segments)

    @property
    def current_text(self) -> str:
        return "\n\n".join(self.source_texts)

    @property
    def total_chars(self) -> int:
        return sum(len(text) for text in self.source_texts)

    @property
    def estimated_tokens(self) -> int:
        return estimate_text_tokens(self.model_input_text)

    @property
    def needs_compaction(self) -> bool:
        return (
            self.state == "collecting"
            and bool(self.segments)
            and self.estimated_tokens >= self.token_soft_budget
        )

    def to_payload(self) -> dict:
        return {
            "collection_id": self.collection_id,
            "mode": self.mode,
            "prompt": self.prompt,
            "segments": [segment.to_payload() for segment in self.segments],
            "source_segments": [
                segment.to_payload() for segment in self.source_segments
            ],
            "state": self.state,
            "draft_id": self.draft_id,
            "card_message_id": self.card_message_id,
            "processed_tokens": list(self.processed_tokens[-20:]),
            "compact_state": self.compact_state,
            "compact_version": self.compact_version,
            "revision": self.revision,
            "revision_history": list(self.revision_history),
            "token_soft_budget": self.token_soft_budget,
        }

    @classmethod
    def from_payload(cls, payload: dict) -> "WorldInputState":
        mode = payload.get("mode", "initial")
        state = payload.get("state", "collecting")
        if mode not in {"initial", "supplement"}:
            raise WorldInputError("这张输入卡片的状态已经失效，请重新打开自由创建。")
        if state not in {"collecting", "compacting", "processing", "context_blocked"}:
            raise WorldInputError("这张输入卡片的状态已经失效，请重新打开自由创建。")
        segments = tuple(
            segment
            for index, item in enumerate(payload.get("segments", []), start=1)
            if (segment := WorldInputSegment.from_payload(item, index)).text
        )
        raw_source = payload.get("source_segments")
        source_segments = (
            tuple(
                segment
                for index, item in enumerate(raw_source, start=1)
                if (segment := WorldInputSegment.from_payload(item, index)).text
            )
            if isinstance(raw_source, list)
            else segments
        )
        current_text = "\n\n".join(segment.text for segment in source_segments)
        raw_history = payload.get("revision_history")
        revision_history = (
            tuple(str(item) for item in raw_history if str(item).strip())
            if isinstance(raw_history, list)
            else ()
        )
        return cls(
            collection_id=str(payload.get("collection_id") or ""),
            mode=mode,
            prompt=str(payload.get("prompt") or "请继续描述这个世界。"),
            segments=segments,
            source_segments=source_segments,
            state=state,
            draft_id=(
                str(payload["draft_id"])
                if payload.get("draft_id") is not None
                else None
            ),
            card_message_id=(
                str(payload["card_message_id"])
                if payload.get("card_message_id")
                else None
            ),
            processed_tokens=tuple(
                str(item)
                for item in payload.get("processed_tokens", [])
                if item
            ),
            compact_state=(
                dict(payload["compact_state"])
                if isinstance(payload.get("compact_state"), dict)
                else None
            ),
            compact_version=max(0, int(payload.get("compact_version", 0))),
            revision=max(
                1 if current_text else 0,
                int(payload.get("revision", 0)),
            ),
            revision_history=revision_history[-WORLD_DESCRIPTION_HISTORY_LIMIT:],
            token_soft_budget=max(
                1000,
                int(
                    payload.get(
                        "token_soft_budget",
                        DEFAULT_WORLD_INPUT_TOKEN_SOFT_BUDGET,
                    )
                ),
            ),
        )


@dataclass(frozen=True)
class FinishWorldInput:
    state: WorldInputState
    should_process: bool


@dataclass(frozen=True)
class BeginWorldCompaction:
    state: WorldInputState
    should_process: bool


class WorldInputCollectionService:
    def __init__(
        self,
        app_id: str,
        store: PendingInteractionStore,
        *,
        token_soft_budget: int = DEFAULT_WORLD_INPUT_TOKEN_SOFT_BUDGET,
    ) -> None:
        self.app_id = app_id
        self.store = store
        self.token_soft_budget = max(1000, token_soft_budget)

    def start(
        self,
        open_id: str,
        *,
        prompt: str,
        mode: Literal["initial", "supplement"] = "initial",
        draft_id: str | None = None,
        segments: list[str] | tuple[str, ...] | None = None,
        revision: int = 0,
        revision_history: list[str] | tuple[str, ...] | None = None,
    ) -> WorldInputState:
        initial_segments = tuple(
            self._new_segment(item.strip())
            for item in (segments or [])
            if item.strip()
        )
        for segment in initial_segments:
            self._validate_segment(segment.text)
        state = WorldInputState(
            collection_id=uuid4().hex,
            mode=mode,
            prompt=prompt.strip(),
            segments=initial_segments,
            source_segments=initial_segments,
            state="collecting",
            draft_id=draft_id,
            token_soft_budget=self.token_soft_budget,
            revision=max(1 if initial_segments else 0, revision),
            revision_history=tuple(revision_history or ())[
                -WORLD_DESCRIPTION_HISTORY_LIMIT:
            ],
        )
        self._save(open_id, state)
        return state

    def current(self, open_id: str) -> WorldInputState:
        pending = self.store.pending_interaction(self.app_id, open_id)
        if (
            not pending
            or pending.get("interaction_type") != FREE_DESCRIPTION_INTERACTION
        ):
            raise WorldInputError("这张输入卡片已经失效，请重新打开自由创建。")
        state = WorldInputState.from_payload(dict(pending.get("payload_json") or {}))
        if not state.collection_id:
            raise WorldInputError("这张输入卡片已经失效，请重新打开自由创建。")
        return state

    def append(
        self,
        open_id: str,
        segment: str,
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
    ) -> WorldInputState:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return state
        if state.state == "compacting":
            raise WorldInputError("我正在整理已经保存的内容，请稍等。")
        if state.state == "context_blocked":
            raise WorldInputError(
                "这份描述暂时无法继续追加。已保存的内容不会丢失，"
                "请重新开始并精简设定。"
            )
        if state.state != "collecting":
            raise WorldInputError("内容已经提交，请等待下一步消息。")

        updated = self._replace_description(
            state,
            [*state.source_texts, segment],
            action_token=action_token,
        )
        self._save(open_id, updated)
        return updated

    def save_description(
        self,
        open_id: str,
        parts: list[str] | tuple[str, ...],
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
    ) -> WorldInputState:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return state
        if state.state == "compacting":
            raise WorldInputError("我正在整理已经保存的内容，请稍等。")
        if state.state == "context_blocked":
            raise WorldInputError(
                "这份描述暂时无法继续编辑。已保存的内容不会丢失，"
                "请重新开始并精简设定。"
            )
        if state.state != "collecting":
            raise WorldInputError("内容已经提交，请等待下一步消息。")
        updated = self._replace_description(
            state,
            parts,
            action_token=action_token,
        )
        self._save(open_id, updated)
        return updated

    def begin_compaction(
        self,
        open_id: str,
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
        force: bool = False,
    ) -> BeginWorldCompaction:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return BeginWorldCompaction(state=state, should_process=False)
        if state.state == "compacting":
            return BeginWorldCompaction(state=state, should_process=False)
        if state.state != "collecting":
            raise WorldInputError("当前内容已经进入处理阶段。")
        if not state.segments or (not force and not state.needs_compaction):
            return BeginWorldCompaction(state=state, should_process=False)
        compacting = self._copy(
            state,
            state="compacting",
            processed_tokens=self._tokens_with(state, action_token),
        )
        self._save(open_id, compacting)
        return BeginWorldCompaction(state=compacting, should_process=True)

    def apply_compaction(
        self,
        open_id: str,
        *,
        collection_id: str,
        compact_state: dict,
    ) -> WorldInputState:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if state.state != "compacting":
            raise WorldInputError("当前世界输入不在可整理状态。")
        normalized = dict(compact_state)
        normalized["source_segment_ids"] = [
            segment.segment_id for segment in state.source_segments
        ]
        compacted = self._copy(
            state,
            segments=(),
            state="collecting",
            compact_state=normalized,
            compact_version=state.compact_version + 1,
        )
        self._save(open_id, compacted)
        return compacted

    def force_compaction_for_finish(
        self,
        open_id: str,
        *,
        collection_id: str,
    ) -> BeginWorldCompaction:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if state.state != "processing":
            raise WorldInputError("当前世界输入不在完成处理阶段。")
        if not state.segments:
            return BeginWorldCompaction(state=state, should_process=False)
        compacting = self._copy(state, state="compacting")
        self._save(open_id, compacting)
        return BeginWorldCompaction(state=compacting, should_process=True)

    def mark_context_blocked(
        self,
        open_id: str,
        state: WorldInputState,
    ) -> WorldInputState:
        blocked = self._copy(state, state="context_blocked")
        self._save(open_id, blocked)
        return blocked

    def begin_finish(
        self,
        open_id: str,
        final_segment: str = "",
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
    ) -> FinishWorldInput:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return FinishWorldInput(state=state, should_process=False)
        if state.state in {"compacting", "processing", "context_blocked"}:
            return FinishWorldInput(state=state, should_process=False)

        parts = list(state.source_texts)
        if final_segment.strip():
            parts.append(final_segment)
        updated = self._replace_description(
            state,
            parts,
            action_token=action_token,
        )
        processing = self._copy(
            updated,
            state="processing",
        )
        self._save(open_id, processing)
        return FinishWorldInput(state=processing, should_process=True)

    def begin_finish_description(
        self,
        open_id: str,
        parts: list[str] | tuple[str, ...],
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
    ) -> FinishWorldInput:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return FinishWorldInput(state=state, should_process=False)
        if state.state in {"compacting", "processing", "context_blocked"}:
            return FinishWorldInput(state=state, should_process=False)
        updated = self._replace_description(
            state,
            parts,
            action_token=action_token,
        )
        processing = self._copy(updated, state="processing")
        self._save(open_id, processing)
        return FinishWorldInput(state=processing, should_process=True)

    def clear_story(
        self,
        open_id: str,
        *,
        action_token: str | None = None,
        collection_id: str | None = None,
    ) -> WorldInputState:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        if action_token and action_token in state.processed_tokens:
            return state
        if state.state != "collecting":
            raise WorldInputError("当前内容已经提交，请等待处理完成后再重置故事。")
        history = self._history_with(state.revision_history, state.current_text)
        cleared = self._copy(
            state,
            prompt="当前故事已经清空。请重新描述你想进入的世界。",
            segments=(),
            source_segments=(),
            processed_tokens=self._tokens_with(state, action_token),
            compact_state=None,
            compact_version=0,
            revision=state.revision + 1,
            revision_history=history,
        )
        self._save(open_id, cleared)
        return cleared

    def restore(self, open_id: str, state: WorldInputState) -> WorldInputState:
        restored = self._copy(state, state="collecting")
        self._save(open_id, restored)
        return restored

    def complete(self, open_id: str) -> None:
        self.store.clear_pending_interaction(self.app_id, open_id)

    def bind_card_message(
        self,
        open_id: str,
        card_message_id: str,
        *,
        collection_id: str | None = None,
        replace_existing: bool = False,
    ) -> WorldInputState:
        state = self.current(open_id)
        self._validate_collection(state, collection_id)
        cleaned = card_message_id.strip()
        if not cleaned or cleaned == state.card_message_id:
            return state
        if state.card_message_id and not replace_existing:
            raise StaleWorldInputCardError(
                "这张输入卡片已经更新，请使用聊天中最新的一张。"
            )
        updated = self._copy(state, card_message_id=cleaned)
        self._save(open_id, updated)
        return updated

    def _save(self, open_id: str, state: WorldInputState) -> None:
        self.store.set_pending_interaction(
            self.app_id,
            open_id,
            FREE_DESCRIPTION_INTERACTION,
            state.to_payload(),
        )

    @staticmethod
    def _new_segment(text: str) -> WorldInputSegment:
        return WorldInputSegment(segment_id=f"seg_{uuid4().hex}", text=text)

    @staticmethod
    def _copy(source: WorldInputState, **changes) -> WorldInputState:
        values = {
            "collection_id": source.collection_id,
            "mode": source.mode,
            "prompt": source.prompt,
            "segments": source.segments,
            "source_segments": source.source_segments,
            "state": source.state,
            "draft_id": source.draft_id,
            "card_message_id": source.card_message_id,
            "processed_tokens": source.processed_tokens,
            "compact_state": source.compact_state,
            "compact_version": source.compact_version,
            "revision": source.revision,
            "revision_history": source.revision_history,
            "token_soft_budget": source.token_soft_budget,
        }
        values.update(changes)
        return WorldInputState(**values)

    @staticmethod
    def _tokens_with(
        state: WorldInputState, action_token: str | None
    ) -> tuple[str, ...]:
        if not action_token:
            return state.processed_tokens
        return (*state.processed_tokens, action_token)[-20:]

    def _replace_description(
        self,
        state: WorldInputState,
        parts: list[str] | tuple[str, ...],
        *,
        action_token: str | None,
    ) -> WorldInputState:
        cleaned_parts: list[str] = []
        for part in parts:
            cleaned = str(part or "").strip()
            if not cleaned:
                continue
            self._validate_segment(cleaned)
            cleaned_parts.append(cleaned)
        if not cleaned_parts:
            raise WorldInputError("先写下当前世界描述，再保存或提交。")

        current_text = state.current_text
        next_text = "\n\n".join(cleaned_parts)
        if len(next_text) > WORLD_STORY_MAX_CHARS:
            raise WorldInputError(
                f"当前故事最多 {WORLD_STORY_MAX_CHARS} 个字符，"
                "请直接精简这份描述，不需要拆成多段。"
            )
        processed_tokens = self._tokens_with(state, action_token)
        if next_text == current_text:
            return self._copy(state, processed_tokens=processed_tokens)

        history = self._history_with(state.revision_history, current_text)
        next_segments = tuple(self._new_segment(text) for text in cleaned_parts)
        return self._copy(
            state,
            segments=next_segments,
            source_segments=next_segments,
            processed_tokens=processed_tokens,
            compact_state=None,
            compact_version=0,
            revision=state.revision + 1,
            revision_history=history,
        )

    @staticmethod
    def _history_with(history: tuple[str, ...], previous_text: str) -> tuple[str, ...]:
        items = list(history)
        if previous_text and (not items or items[-1] != previous_text):
            items.append(previous_text)
        selected: list[str] = []
        used = 0
        for item in reversed(items[-WORLD_DESCRIPTION_HISTORY_LIMIT:]):
            if selected and used + len(item) > WORLD_DESCRIPTION_HISTORY_MAX_CHARS:
                break
            selected.append(item)
            used += len(item)
        return tuple(reversed(selected))

    @staticmethod
    def _validate_collection(
        state: WorldInputState, collection_id: str | None
    ) -> None:
        if collection_id and collection_id != state.collection_id:
            raise StaleWorldInputCardError(
                "这张输入卡片已经更新，请使用聊天中最新的一张。"
            )

    @staticmethod
    def _validate_segment(segment: str) -> None:
        if len(segment) > WORLD_SEGMENT_MAX_CHARS:
            raise WorldInputError(
                f"每次最多补充 {WORLD_SEGMENT_MAX_CHARS} 个字符，请拆成两段保存。"
            )
        check = quick_check_creation_input(segment)
        if check.outcome == "blocked":
            raise WorldInputError(
                "这段内容包含自由创建暂不支持的敏感方向，请改成安全的虚构设定。"
            )


def is_finish_world_input_text(message: str) -> bool:
    normalized = "".join(message.strip().lower().split()).strip("，,。！？!?")
    return normalized in {
        "完成描述",
        "开始理解",
        "就这些",
        "描述完了",
        "我写完了",
        "可以整理了",
    }


def world_description_field_name(index: int) -> str:
    return f"{WORLD_DESCRIPTION_FIELD_PREFIX}{index}"


def world_description_parts_from_form(values: dict) -> list[str]:
    indexed: list[tuple[int, str]] = []
    for name, value in values.items():
        match = re.fullmatch(rf"{re.escape(WORLD_DESCRIPTION_FIELD_PREFIX)}(\d+)", str(name))
        if match:
            indexed.append((int(match.group(1)), str(value or "")))
    if indexed:
        return [value for _, value in sorted(indexed)]
    legacy = str(values.get(WORLD_SEGMENT_FIELD) or "")
    return [legacy] if legacy else []
