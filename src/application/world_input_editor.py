from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from .world_input_card import (
    WORLD_DESCRIPTION_SAVE_ACTION,
    WORLD_DESCRIPTION_SUBMIT_ACTION,
    WORLD_SEGMENT_ADD_ACTION,
    WORLD_SEGMENT_FIELD,
    WORLD_SEGMENT_FINISH_ACTION,
    world_description_field_name,
    world_description_parts_from_form,
)


EditorOperation = Literal["save", "submit"]
EditorWriteMode = Literal["replace", "append"]


@dataclass(frozen=True)
class WorldInputSubmission:
    operation: EditorOperation
    write_mode: EditorWriteMode
    parts: tuple[str, ...]
    editor_version: str


class WorldInputEditorAdapter(Protocol):
    version: str
    save_action: str
    submit_action: str

    @property
    def actions(self) -> frozenset[str]: ...

    def parse(self, action_name: str, values: dict) -> WorldInputSubmission: ...


class SingleStoryEditorAdapter:
    version = "single_story_v2"
    save_action = WORLD_DESCRIPTION_SAVE_ACTION
    submit_action = WORLD_DESCRIPTION_SUBMIT_ACTION

    @property
    def actions(self) -> frozenset[str]:
        return frozenset({self.save_action, self.submit_action})

    @staticmethod
    def field_name() -> str:
        return world_description_field_name(0)

    def parse(self, action_name: str, values: dict) -> WorldInputSubmission:
        if action_name not in self.actions:
            raise ValueError("当前编辑器不支持这个操作")
        return WorldInputSubmission(
            operation="save" if action_name == self.save_action else "submit",
            write_mode="replace",
            parts=tuple(world_description_parts_from_form(values)),
            editor_version=self.version,
        )


class LegacySegmentEditorAdapter:
    """Accept already-sent append-only cards, then let the response render v2."""

    version = "segment_v1"
    save_action = WORLD_SEGMENT_ADD_ACTION
    submit_action = WORLD_SEGMENT_FINISH_ACTION

    @property
    def actions(self) -> frozenset[str]:
        return frozenset({self.save_action, self.submit_action})

    def parse(self, action_name: str, values: dict) -> WorldInputSubmission:
        if action_name not in self.actions:
            raise ValueError("旧版编辑器不支持这个操作")
        segment = str(values.get(WORLD_SEGMENT_FIELD) or "")
        return WorldInputSubmission(
            operation="save" if action_name == self.save_action else "submit",
            write_mode="append",
            parts=(segment,) if segment else (),
            editor_version=self.version,
        )


class WorldInputEditorRegistry:
    def __init__(
        self,
        default: WorldInputEditorAdapter,
        *compatible: WorldInputEditorAdapter,
    ) -> None:
        self.default = default
        self._by_action: dict[str, WorldInputEditorAdapter] = {}
        for adapter in (default, *compatible):
            for action in adapter.actions:
                if action in self._by_action:
                    raise ValueError(f"世界输入操作重复注册：{action}")
                self._by_action[action] = adapter

    @property
    def actions(self) -> frozenset[str]:
        return frozenset(self._by_action)

    def supports(self, action_name: str) -> bool:
        return action_name in self._by_action

    def parse(self, action_name: str, values: dict) -> WorldInputSubmission:
        adapter = self._by_action.get(action_name)
        if adapter is None:
            raise ValueError("这不是当前世界输入操作")
        return adapter.parse(action_name, values)


DEFAULT_WORLD_INPUT_EDITOR = SingleStoryEditorAdapter()
WORLD_INPUT_EDITORS = WorldInputEditorRegistry(
    DEFAULT_WORLD_INPUT_EDITOR,
    LegacySegmentEditorAdapter(),
)
