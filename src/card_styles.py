from __future__ import annotations

from copy import deepcopy


# Feishu button appearance contract used by every card surface.
CARD_BUTTON_OUTLINE = "primary"
CARD_BUTTON_FILLED = "primary_filled"
CARD_BUTTON_DANGER = "danger"


def _build_button_row(button: dict, *, button_width: str, column_width: str) -> dict:
    normalized = dict(button)
    normalized["width"] = button_width
    return {
        "tag": "column_set",
        "flex_mode": "stretch",
        "horizontal_spacing": "default",
        "columns": [
            {
                "tag": "column",
                "width": column_width,
                "vertical_align": "top",
                "elements": [normalized],
            }
        ],
    }


def build_full_width_button_row(button: dict) -> dict:
    """Place one narrative or choice button in a dedicated full-width row."""

    row = _build_button_row(
        button,
        button_width="fill",
        column_width="weighted",
    )
    row["columns"][0]["weight"] = 1
    return row


def build_compact_button_row(button: dict) -> dict:
    """Keep a short utility action compact while preserving row alignment."""

    return _build_button_row(
        button,
        button_width="default",
        column_width="auto",
    )


def _contains_tag(node, tag: str) -> bool:
    if isinstance(node, dict):
        return node.get("tag") == tag or any(
            _contains_tag(value, tag) for value in node.values()
        )
    if isinstance(node, list):
        return any(_contains_tag(value, tag) for value in node)
    return False


def _schema_v2_element(node):
    if isinstance(node, list):
        return [_schema_v2_element(value) for value in node]
    if not isinstance(node, dict):
        return node
    if node.get("tag") == "note":
        content = "\n".join(
            str(item.get("content") or "").strip()
            for item in node.get("elements", [])
            if isinstance(item, dict) and str(item.get("content") or "").strip()
        )
        return {
            "tag": "markdown",
            "content": content,
            "text_size": "notation",
        }
    converted = {
        key: _schema_v2_element(value)
        for key, value in node.items()
    }
    if converted.get("tag") == "button":
        converted.setdefault("width", "fill")
        if converted.pop("action_type", None) == "form_submit":
            converted["form_action_type"] = "submit"
    return converted


def prepare_card_for_delivery(card: dict) -> dict:
    """Upgrade button cards to schema 2.0 so fill width is actually rendered."""

    if card.get("schema") == "2.0" or not _contains_tag(card, "button"):
        return deepcopy(card)
    converted = deepcopy(card)
    elements = _schema_v2_element(converted.pop("elements", []))
    config = dict(converted.get("config") or {})
    config["width_mode"] = "fill"
    if _contains_tag(card, "form"):
        config["update_multi"] = True
    converted["schema"] = "2.0"
    converted["config"] = config
    converted["body"] = {"elements": elements}
    return converted
