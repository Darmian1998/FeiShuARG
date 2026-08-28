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


def _compact_spacer_column() -> dict:
    return {
        "tag": "column",
        "width": "weighted",
        "weight": 1,
        "vertical_align": "top",
        "elements": [{"tag": "markdown", "content": "\u200b"}],
    }


def _build_centered_compact_buttons(buttons: tuple[dict, ...]) -> dict:
    columns: list[dict] = [_compact_spacer_column()]
    for button in buttons:
        normalized = dict(button)
        normalized["width"] = "default"
        columns.append(
            {
                "tag": "column",
                "width": "auto",
                "vertical_align": "top",
                "elements": [normalized],
            }
        )
    columns.append(_compact_spacer_column())
    return {
        "tag": "column_set",
        "flex_mode": "none",
        "horizontal_spacing": "default",
        "columns": columns,
    }


def build_compact_button_row(button: dict) -> dict:
    """Center one compact utility action without stretching it."""

    return _build_centered_compact_buttons((button,))


def build_compact_button_pair(first: dict, second: dict) -> dict:
    """Center a confirmation/cancel pair at intrinsic button width."""

    return _build_centered_compact_buttons((first, second))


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
        # Width is a product decision made by the card factory. Utility buttons
        # stay compact unless the caller explicitly opts into a full row.
        converted.setdefault("width", "default")
        if converted.pop("action_type", None) == "form_submit":
            converted["form_action_type"] = "submit"
    return converted


def _deduplicate_button_names(node, counts: dict[str, int] | None = None) -> None:
    if counts is None:
        counts = {}
    if isinstance(node, dict):
        if node.get("tag") == "button":
            name = str(node.get("name") or "").strip()
            if name:
                count = counts.get(name, 0) + 1
                counts[name] = count
                if count > 1:
                    node["name"] = f"{name}__{count}"
        for value in node.values():
            _deduplicate_button_names(value, counts)
    elif isinstance(node, list):
        for value in node:
            _deduplicate_button_names(value, counts)


def prepare_card_for_delivery(
    card: dict,
    *,
    force_schema_v2: bool = False,
) -> dict:
    """Upgrade button cards to schema 2.0 so fill width is actually rendered."""

    if card.get("schema") == "2.0":
        return deepcopy(card)
    if not force_schema_v2 and not _contains_tag(card, "button"):
        return deepcopy(card)
    converted = deepcopy(card)
    elements = _schema_v2_element(converted.pop("elements", []))
    config = dict(converted.get("config") or {})
    config["width_mode"] = "fill"
    # Feishu rejects schema 2.0 interactive cards when update_multi is false,
    # including ordinary button rows that are not wrapped in a form.
    config["update_multi"] = True
    _deduplicate_button_names(elements)
    converted["schema"] = "2.0"
    converted["config"] = config
    converted["body"] = {"elements": elements}
    return converted
