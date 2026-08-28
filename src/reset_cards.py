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


def build_reset_scope_card(
    context: ResetFlowContext,
    scopes: tuple[ResetScope, ...],
) -> dict:
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": "选择要重置的范围。没有确认前，当前内容和游戏状态都不会改变。",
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
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_DANGER,
                    "name": HISTORICAL_CLEANUP_CONFIRM_ACTION,
                    "text": {"tag": "plain_text", "content": "确认清理"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_CONFIRM_ACTION,
                        "session_id": session_id,
                        "title": title,
                    },
                }
            ),
            build_full_width_button_row(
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
                }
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
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_DANGER,
                    "name": HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION,
                    "text": {"tag": "plain_text", "content": "确认全部清理"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION,
                        "session_ids": session_ids,
                    },
                }
            ),
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": HISTORICAL_CLEANUP_MANY_CANCEL_ACTION,
                    "text": {"tag": "plain_text", "content": "保留这些记录"},
                    "value": {
                        "action": HISTORICAL_CLEANUP_MANY_CANCEL_ACTION,
                        "session_ids": session_ids,
                    },
                }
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
    warning = {
        ResetScope.STORY: "当前故事会清空，但会在内部历史中保留上一版。",
        ResetScope.DRAFT: "当前创建草稿和输入卡会被取消。",
        ResetScope.GAME: (
            "当前草稿会取消；已经开局时，还会清理临时群、文档和权限。"
        ),
        ResetScope.RESTART: (
            "当前游戏资源会先清理，再部署同一世界的新 Session。"
        ),
        ResetScope.RECONFIGURE: (
            "当前游戏资源会先清理；世界设定保留，随后返回内容量选择，暂时不会直接开局。"
        ),
    }.get(scope, description)
    if clear_conversation:
        warning += "\n\n同时会清空你的个人对话上下文。"
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "red" if scope in {ResetScope.GAME, ResetScope.DRAFT} else "yellow",
            "title": {"tag": "plain_text", "content": f"尚未重置：确认{title}？"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    "**当前内容还没有变化。** 点击“确认重置”后才会执行；"
                    "也可以直接回复“确认重置”或“取消”。\n\n" + warning
                ),
            },
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": (
                        CARD_BUTTON_DANGER
                        if scope in {ResetScope.GAME, ResetScope.DRAFT}
                        else CARD_BUTTON_OUTLINE
                    ),
                    "name": RESET_CONFIRM_ACTION,
                    "text": {"tag": "plain_text", "content": "确认重置"},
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
            ),
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": RESET_CANCEL_ACTION,
                    "text": {"tag": "plain_text", "content": "取消"},
                    "value": {
                        "action": RESET_CANCEL_ACTION,
                        "scope": scope.value,
                        "confirmation_id": confirmation_id or "",
                    },
                }
            ),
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
