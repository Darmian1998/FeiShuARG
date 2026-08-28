from __future__ import annotations

from .application.world_input_card import WORLD_SEGMENT_MAX_CHARS, WorldInputState
from .application.world_input_editor import DEFAULT_WORLD_INPUT_EDITOR
from .card_styles import (
    CARD_BUTTON_FILLED,
    CARD_BUTTON_OUTLINE,
    build_full_width_button_row,
)


def _escape_markdown(value: str) -> str:
    escaped = value.replace("\\", "\\\\")
    for marker in ("`", "*", "_", "[", "]", "#", "<", ">"):
        escaped = escaped.replace(marker, f"\\{marker}")
    return escaped


def build_world_story_editor(state: WorldInputState) -> tuple[list[dict], dict]:
    """Build the single 1000-character editor and legacy-overflow notice."""

    current_text = state.current_text
    legacy_overflow = len(current_text) > WORLD_SEGMENT_MAX_CHARS
    notices: list[dict] = []
    if legacy_overflow:
        notices.append(
            {
                "tag": "markdown",
                "content": (
                    "这份旧草稿超过了当前 1000 字上限，内容仍然完整保留。"
                    "请参考下面的旧稿，整理成 1000 字以内的新版本。\n\n"
                    + _escape_markdown(current_text)
                ),
            }
        )

    editor = {
        "tag": "input",
        "name": DEFAULT_WORLD_INPUT_EDITOR.field_name(),
        "required": False,
        "placeholder": {
            "tag": "plain_text",
            "content": (
                "请将旧稿整理成 1000 字以内"
                if legacy_overflow
                else "写下世界背景、核心异常或其他关键设定"
            ),
        },
        "default_value": "" if legacy_overflow else current_text,
        "max_length": WORLD_SEGMENT_MAX_CHARS,
        "input_type": "multiline_text",
        "width": "fill",
        "rows": 8,
        "auto_resize": True,
        "max_rows": 12,
        "label": {
            "tag": "plain_text",
            "content": "整理后的用户原文" if legacy_overflow else "你写的世界描述",
        },
        "label_position": "top",
    }
    button_rows = [
        build_full_width_button_row(
            {
                "tag": "button",
                "action_type": "form_submit",
                "name": DEFAULT_WORLD_INPUT_EDITOR.save_action,
                "type": CARD_BUTTON_OUTLINE,
                "text": {"tag": "plain_text", "content": "仅保存草稿"},
                "value": {"collection_id": state.collection_id},
            }
        ),
        build_full_width_button_row(
            {
                "tag": "button",
                "action_type": "form_submit",
                "name": DEFAULT_WORLD_INPUT_EDITOR.submit_action,
                "type": CARD_BUTTON_FILLED,
                "text": {"tag": "plain_text", "content": "提交这版"},
                "value": {"collection_id": state.collection_id},
            }
        ),
    ]
    return notices, {
        "tag": "form",
        "name": "world_input_form",
        "elements": [editor, *button_rows],
    }
