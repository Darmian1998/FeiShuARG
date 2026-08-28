from __future__ import annotations

from .application.reset_flow import ResetFlowContext, ResetScope
from .card_styles import (
    CARD_BUTTON_DANGER,
    CARD_BUTTON_OUTLINE,
    build_full_width_button_row,
)


RESET_SCOPE_SELECT_ACTION = "reset_scope_select"
RESET_CONFIRM_ACTION = "reset_scope_confirm"
RESET_CANCEL_ACTION = "reset_scope_cancel"
HISTORICAL_CLEANUP_CONFIRM_ACTION = "historical_cleanup_confirm"
HISTORICAL_CLEANUP_CANCEL_ACTION = "historical_cleanup_cancel"
HISTORICAL_CLEANUP_SELECT_ACTION = "historical_cleanup_select"
HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION = "historical_cleanup_many_confirm"
HISTORICAL_CLEANUP_MANY_CANCEL_ACTION = "historical_cleanup_many_cancel"


_SCOPE_COPY: dict[ResetScope, tuple[str, str]] = {
    ResetScope.STORY: (
        "清空当前故事",
        "保留自由创建入口，把当前故事移入内部历史后重新填写。",
    ),
    ResetScope.CONFIG: (
        "重置本局设置",
        "保留故事，重新选择参与成员、内容量、图片和避雷设置。",
    ),
    ResetScope.DRAFT: (
        "放弃本次创建",
        "取消当前草稿和输入卡，返回创建入口。",
    ),
    ResetScope.GAME: (
        "结束并清理，不重新开始",
        "结束当前游戏并清理临时群、文档和权限；完成后停在大厅。",
    ),
    ResetScope.RESTART: (
        "用同一世界重新开始",
        "清理当前资源，沿用当前内容量和设定，直接创建一个新开场。",
    ),
    ResetScope.RECONFIGURE: (
        "保留世界，重新选择内容量",
        "结束当前局并保留世界设定，重新选择轻量、完整或丰富；确认预览后再开新局。",
    ),
    ResetScope.CONVERSATION: (
        "让机器人忘记之前的聊天",
        "之后不再参考先前的个人聊天内容；不会删除飞书消息，也不改变故事、草稿或游戏进度。",
    ),
}


def _context_value(
    context: ResetFlowContext,
    scope: ResetScope,
    *,
    clear_conversation: bool = False,
) -> dict[str, str | bool]:
    return {
        "scope": scope.value,
        "draft_id": context.draft_id or "",
        "session_id": context.session_id or "",
        "collection_id": context.collection_id or "",
        "clear_conversation": clear_conversation,
    }


def _build_compact_action_pair(first: dict, second: dict) -> dict:
    spacer = {
        "tag": "column",
        "width": "weighted",
        "weight": 1,
        "vertical_align": "top",
        "elements": [{"tag": "markdown", "content": "\u200b"}],
    }
    columns: list[dict] = [spacer]
    for button in (first, second):
        compact = dict(button)
        compact["width"] = "default"
        columns.append(
            {
                "tag": "column",
                "width": "auto",
                "vertical_align": "top",
                "elements": [compact],
            }
        )
    columns.append(dict(spacer))
    return {
        "tag": "column_set",
        "flex_mode": "none",
        "horizontal_spacing": "default",
        "columns": columns,
    }


def build_reset_scope_card(
    context: ResetFlowContext,
    scopes: tuple[ResetScope, ...],
    *,
    notice: str | None = None,
) -> dict:
    intro = "选择要重置的范围。没有确认前，当前内容和游戏状态都不会改变。"
    if notice:
        intro = f"**{notice}**\n\n{intro}"
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": intro,
        }
    ]
    for scope in scopes:
        title, description = _SCOPE_COPY[scope]
        elements.append(
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": RESET_SCOPE_SELECT_ACTION,
                    "text": {"tag": "plain_text", "content": title},
                    "value": {
                        **_context_value(context, scope),
                        "action": RESET_SCOPE_SELECT_ACTION,
                    },
                }
            )
        )
        elements.append({"tag": "markdown", "content": description})
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "yellow",
            "title": {"tag": "plain_text", "content": "想重置哪一部分？"},
        },
        "elements": elements,
    }


def build_historical_cleanup_confirmation_card(
    *,
    session_id: str,
    title: str,
) -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "red",
            "title": {"tag": "plain_text", "content": "确认清理这局历史游戏？"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    f"将清理《{title}》的临时群、线索文档和权限。\n\n"
                    "只处理这一个已结束的 Session；当前运行中的游戏和正在编译的草稿不会改变。"
                ),
            },
            _build_compact_action_pair(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_DANGER,
                    "name": HISTORICAL_CLEANUP_CONFIRM_ACTION,
                    "text": {"tag": "plain_text", "content": "清理这局"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_CONFIRM_ACTION,
                        "session_id": session_id,
                        "title": title,
                    },
                },
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": HISTORICAL_CLEANUP_CANCEL_ACTION,
                    "text": {"tag": "plain_text", "content": "保留记录"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_CANCEL_ACTION,
                        "session_id": session_id,
                        "title": title,
                    },
                },
            ),
        ],
    }


def build_historical_cleanup_selection_card(candidates) -> dict:
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": "找到多局可能符合描述的已结束游戏。请选择具体要清理哪一局。",
        }
    ]
    for candidate in candidates:
        elements.append(
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": HISTORICAL_CLEANUP_SELECT_ACTION,
                    "text": {
                        "tag": "plain_text",
                        "content": str(candidate.title)[:48],
                    },
                    "value": {
                        "action": HISTORICAL_CLEANUP_SELECT_ACTION,
                        "session_id": candidate.session_id,
                        "title": candidate.title,
                    },
                }
            )
        )
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "yellow",
            "title": {"tag": "plain_text", "content": "选择要清理的历史游戏"},
        },
        "elements": elements,
    }


def build_historical_cleanup_many_confirmation_card(candidates) -> dict:
    titles = [str(candidate.title) for candidate in candidates]
    session_ids = ",".join(str(candidate.session_id) for candidate in candidates)
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "red",
            "title": {"tag": "plain_text", "content": "确认清理这类历史游戏？"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    "将清理以下已结束游戏的群、文档和权限：\n"
                    + "\n".join(f"- 《{title}》" for title in titles)
                    + "\n\n当前运行中的游戏不会改变。"
                ),
            },
            _build_compact_action_pair(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_DANGER,
                    "name": HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION,
                    "text": {"tag": "plain_text", "content": "全部清理"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION,
                        "session_ids": session_ids,
                    },
                },
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": HISTORICAL_CLEANUP_MANY_CANCEL_ACTION,
                    "text": {"tag": "plain_text", "content": "保留记录"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_MANY_CANCEL_ACTION,
                        "session_ids": session_ids,
                    },
                },
            ),
        ],
    }


def build_reset_confirmation_card(
    context: ResetFlowContext,
    scope: ResetScope,
    *,
    clear_conversation: bool = False,
    confirmation_id: str | None = None,
) -> dict:
    title, description = _SCOPE_COPY[scope]
    question = {
        ResetScope.STORY: "要重新整理这个故事吗？",
        ResetScope.DRAFT: "要放弃这次创建吗？",
        ResetScope.GAME: "要结束并清理这一局吗？",
        ResetScope.RESTART: "要用同一个世界重新开始吗？",
        ResetScope.RECONFIGURE: "要保留世界并重新选择内容量吗？",
    }.get(scope, f"要{title}吗？")
    confirm_label = {
        ResetScope.STORY: "重新整理",
        ResetScope.DRAFT: "放弃创建",
        ResetScope.GAME: "结束并清理",
        ResetScope.RESTART: "重新开始",
        ResetScope.RECONFIGURE: "重新选择",
    }.get(scope, "确认")
    cancel_label = {
        ResetScope.STORY: "保留故事",
        ResetScope.DRAFT: "继续创建",
        ResetScope.GAME: "继续游戏",
        ResetScope.RESTART: "继续当前局",
        ResetScope.RECONFIGURE: "继续当前局",
    }.get(scope, "先不重置")
    warning = {
        ResetScope.STORY: "我会收起当前版本，带你重新整理故事。",
        ResetScope.DRAFT: "我会取消当前草稿和尚未完成的输入。",
        ResetScope.GAME: (
            "我会取消未完成的草稿；如果游戏已经开始，还会收好临时群、"
            "线索文档和权限。"
        ),
        ResetScope.RESTART: (
            "我会先收好当前游戏资源，再用同一个世界创建新的游戏群和开场。"
        ),
        ResetScope.RECONFIGURE: (
            "我会收好当前游戏资源并保留世界设定，然后让你重新选择内容量。"
        ),
    }.get(scope, description)
    if clear_conversation:
        warning += "\n\n同时，我也会忘记此前与你的个人聊天。"
    confirm_button = {
        "tag": "button",
        "type": (
            CARD_BUTTON_DANGER
            if scope in {ResetScope.GAME, ResetScope.DRAFT}
            else CARD_BUTTON_OUTLINE
        ),
        "name": RESET_CONFIRM_ACTION,
        "text": {"tag": "plain_text", "content": confirm_label},
        "value": {
            **_context_value(
                context,
                scope,
                clear_conversation=clear_conversation,
            ),
            "action": RESET_CONFIRM_ACTION,
            "confirmation_id": confirmation_id or "",
        },
    }
    cancel_button = {
        "tag": "button",
        "type": CARD_BUTTON_OUTLINE,
        "name": RESET_CANCEL_ACTION,
        "text": {"tag": "plain_text", "content": cancel_label},
        "value": {
            "action": RESET_CANCEL_ACTION,
            "scope": scope.value,
            "confirmation_id": confirmation_id or "",
        },
    }
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "red" if scope in {ResetScope.GAME, ResetScope.DRAFT} else "yellow",
            "title": {"tag": "plain_text", "content": question},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": f"确认后，{warning}",
            },
            _build_compact_action_pair(confirm_button, cancel_button),
        ],
    }


def build_reset_cancelled_card() -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "grey",
            "title": {"tag": "plain_text", "content": "没有进行重置"},
        },
        "elements": [
            {"tag": "markdown", "content": "当前故事、草稿和游戏状态都没有变化。"}
        ],
    }
