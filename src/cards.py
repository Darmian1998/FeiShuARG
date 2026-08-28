from __future__ import annotations

from .npc import NpcProfile
from .card_styles import (
    CARD_BUTTON_FILLED,
    CARD_BUTTON_OUTLINE,
    build_compact_button_row,
    build_full_width_button_row,
)
from .application.world_input_card import WorldInputState
from .player_limits import (
    MULTIPLAYER_MAX_COMPANIONS,
    MULTIPLAYER_MAX_PLAYERS,
    MULTIPLAYER_MIN_COMPANIONS,
    MULTIPLAYER_MIN_PLAYERS,
)
from .world_input_cards import build_world_story_editor

PLAYER_SELECTION_FIELD = "selected_players"
PLAYER_SINGLE_ACTION = "player_mode_single"
PLAYER_MULTIPLAYER_ACTION = "player_mode_multiplayer"
CONTENT_SCALE_SELECT_ACTION = "content_scale_select"
WORLD_START_CONFIRM = "world_start_confirm"
WORLD_EDIT_STORY_ACTION = "world_edit_story"
GAMEPLAY_STEP_ACTION = "gameplay_step"


def _escape_card_markdown(value: str) -> str:
    escaped = value.replace("\\", "\\\\")
    for marker in ("`", "*", "_", "[", "]", "#", "<", ">"):
        escaped = escaped.replace(marker, f"\\{marker}")
    return escaped


def _plain_card_text(value: str, *, fallback: str) -> str:
    return " ".join(value.split()).strip() or fallback


def _gameplay_step_elements(
    next_steps: list[str],
    action_context: dict[str, str | int] | None = None,
) -> list[dict]:
    elements: list[dict] = []
    for index, raw_step in enumerate(next_steps[:4]):
        step = " ".join(raw_step.split()).strip()
        if not step:
            continue
        value: dict[str, str | int] = {
            "action": GAMEPLAY_STEP_ACTION,
            "step": step,
        }
        if action_context:
            value.update(
                {
                    key: action_context[key]
                    for key in ("session_id", "runtime_version", "scene_id")
                    if key in action_context
                }
            )
        elements.append(
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": GAMEPLAY_STEP_ACTION,
                    "text": {
                        "tag": "plain_text",
                        "content": step[:80],
                    },
                    "value": value,
                }
            )
        )
    return elements


def build_role_card(
    *,
    world_title: str,
    role_name: str,
    public_identity: str,
    secret: str,
    goal: str,
    starting_scene: str,
    opening_options: list[str] | None = None,
    private_role: bool = True,
    action_context: dict[str, str | int] | None = None,
) -> dict:
    world = _escape_card_markdown(world_title.strip())
    public = _escape_card_markdown(public_identity.strip())
    private = _escape_card_markdown(secret.strip())
    objective = _escape_card_markdown(goal.strip())
    scene = _escape_card_markdown(starting_scene.strip())
    clean_options = [
        " ".join(option.split()).strip()
        for option in (opening_options or [])
        if option.strip()
    ]
    opening_copy = (
        "可以直接点击下面的行动，也可以用自己的话告诉我想做什么。"
        if clean_options
        else (
            f"查看第一条{'私人' if private_role else ''}线索后，直接告诉我你想调查什么、"
            "准备问谁，或者想前往哪里。"
        )
    )
    elements: list[dict] = [
            {
                "tag": "markdown",
                "content": (
                    "**🎭 你的角色**\n\n"
                    f"{_escape_card_markdown(role_name.strip())}"
                ),
            },
            {
                "tag": "markdown",
                "content": f"**🌍 所在世界**\n\n{world}",
            },
            {
                "tag": "markdown",
                "content": f"**📍 故事起点**\n\n{scene}",
            },
            {
                "tag": "markdown",
                "content": (
                    f"**{'👁️ 公开身份' if private_role else '🧭 你的职责'}**\n\n"
                    f"{public}"
                ),
            },
            {
                "tag": "markdown",
                "content": (
                    f"**{'🔐 私人档案' if private_role else '🧩 你知道的事'}**\n\n"
                    f"{private}"
                ),
            },
            {
                "tag": "markdown",
                "content": f"**🎯 本局目标**\n\n{objective}",
            },
            {
                "tag": "markdown",
                "content": (
                    "**🧭 你可以从这里开始**\n\n" + opening_copy
                ),
            },
        ]
    if private_role:
        elements.insert(
            5,
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": "这部分只发送给你。是否透露，由你决定。",
                    }
                ],
            },
        )
    elements.extend(_gameplay_step_elements(clean_options, action_context))
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "indigo",
            "title": {
                "tag": "plain_text",
                "content": "🪪 身份卡",
            },
        },
        "elements": elements,
    }


def build_opening_choice_card(
    *,
    next_steps: list[str],
    action_context: dict[str, str | int] | None = None,
) -> dict:
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": (
                "场景和起始线索都已经出现。先看完它们，再选择你想采取的第一步；"
                "也可以直接用自己的话告诉我。"
            ),
        }
    ]
    elements.extend(_gameplay_step_elements(next_steps, action_context))
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": "🎮 你想先做什么？"},
        },
        "elements": elements,
    }


def build_game_host_welcome_card(
    *,
    world_title: str,
    single_player: bool = False,
) -> dict:
    world = _escape_card_markdown(world_title.strip())
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "indigo",
            "title": {"tag": "plain_text", "content": "🎭 AI 主持人已就位"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    f"欢迎进入 **《{world}》**。\n\n"
                    "我会负责主持、叙事和扮演这个世界里的角色。"
                    "发起人也和大家一样是玩家，不会提前知道答案。\n\n"
                    + (
                        "这就是你的游戏主界面。可以使用档案卡按钮，或在本群 @我，"
                        "直接说想调查、移动、询问角色还是作出选择；"
                        "创建新游戏和管理操作仍在机器人私聊完成。"
                        if single_player
                        else (
                            "接下来请留意群里的世界广播；要执行个人行动时，"
                            "回到机器人私聊，直接告诉我你想做什么。"
                        )
                    )
                ),
            }
        ],
    }


def build_scene_arrival_card(
    *,
    scene_name: str,
    description: str,
    guidance: str,
    next_steps: list[str] | None = None,
    action_context: dict[str, str | int] | None = None,
) -> dict:
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": (
                "**🎬 眼前所见**\n\n"
                + _escape_card_markdown(description.strip())
            ),
        },
        {
            "tag": "markdown",
            "content": (
                "**🧭 接下来**\n\n"
                + _escape_card_markdown(guidance.strip())
            ),
        },
    ]
    elements.extend(
        _gameplay_step_elements(list(next_steps or []), action_context)
    )
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "blue",
            "title": {
                "tag": "plain_text",
                "content": (
                    f"📍 {_plain_card_text(scene_name, fallback='新的场景')[:50]}"
                ),
            },
        },
        "elements": elements,
    }


def build_private_action_card(
    *,
    title: str,
    summary: str,
    scene_name: str,
    next_steps: list[str],
    detail_title: str | None = None,
    detail: str | None = None,
    status: str = "success",
    action_context: dict[str, str | int] | None = None,
) -> dict:
    template = {
        "success": "green",
        "rejected": "yellow",
        "info": "blue",
    }.get(status, "blue")
    icon = {
        "success": "✅",
        "rejected": "🧭",
        "info": "🎮",
    }.get(status, "🎮")
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": _escape_card_markdown(summary.strip()),
        },
        {
            "tag": "markdown",
            "content": (
                "**📍 所在场景**\n\n" + _escape_card_markdown(scene_name)
            ),
        },
    ]
    if detail_title and detail:
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    f"**🔐 {_escape_card_markdown(detail_title)}**\n\n"
                    f"{_escape_card_markdown(detail.strip())}"
                ),
            }
        )
    if next_steps:
        elements.append(
            {
                "tag": "markdown",
                "content": "**➡️ 你想先做哪件事？**\n\n可以点击，也可以直接发送文字。",
            }
        )
        elements.extend(_gameplay_step_elements(next_steps, action_context))
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": template,
            "title": {
                "tag": "plain_text",
                "content": f"{icon} {_plain_card_text(title, fallback='行动结果')[:50]}",
            },
        },
        "elements": elements,
    }


def build_world_event_card(
    *,
    world_title: str,
    event_title: str,
    public_beat: str,
    next_prompt: str | None = None,
    next_steps: list[str] | None = None,
    ending: bool = False,
    action_context: dict[str, str | int] | None = None,
) -> dict:
    if ending:
        ending_parts = [
            part.strip()
            for part in public_beat.split("\n\n")
            if part.strip()
        ]
        section_titles = (
            "📖 故事的结果",
            "⚖️ 这次选择的代价",
            "🎞️ 最后一幕",
        )
        ending_elements: list[dict] = [
            {
                "tag": "markdown",
                "content": (
                    "**🌍 世界**\n\n"
                    + _escape_card_markdown(world_title.strip())
                ),
            },
            {
                "tag": "markdown",
                "content": (
                    "**🎬 最终选择**\n\n"
                    + _escape_card_markdown(event_title.strip())
                ),
            },
        ]
        ending_elements.extend(
            {
                "tag": "markdown",
                "content": (
                    f"**{section_titles[index] if index < len(section_titles) else '结局'}**\n\n"
                    + _escape_card_markdown(part)
                ),
            }
            for index, part in enumerate(ending_parts)
        )
        ending_elements.append(
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": (
                            "这个故事已经走到结局。想体验另一种选择或新的世界，"
                            "请回到机器人私聊开始新一局。"
                        ),
                    }
                ],
            }
        )
        return {
            "config": {"wide_screen_mode": True, "update_multi": False},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "🏁 本局结束"},
            },
            "elements": ending_elements,
        }
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": (
                f"**{_escape_card_markdown(event_title)}**\n\n"
                f"{_escape_card_markdown(public_beat.strip())}"
            ),
        },
    ]
    if next_steps:
        elements.append(
            {
                "tag": "markdown",
                "content": "**接下来**\n\n可以点击行动，也可以直接发送文字。",
            }
        )
        elements.extend(_gameplay_step_elements(next_steps, action_context))
    elif next_prompt:
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    "**接下来**\n\n"
                    + _escape_card_markdown(next_prompt.strip())
                ),
            }
        )
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "indigo",
            "title": {
                "tag": "plain_text",
                "content": (
                    f"📡 {_plain_card_text(world_title, fallback='当前世界')[:42]}"
                ),
            },
        },
        "elements": elements,
    }


def build_markdown_info_card(
    *,
    title: str,
    markdown_content: str,
    template: str = "blue",
) -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": [
            {"tag": "markdown", "content": markdown_content},
        ],
    }


def build_npc_card(
    profile: NpcProfile,
    *,
    dialogue: str,
    scene_name: str,
    visibility: str,
    message_type: str = "npc_dialogue",
) -> dict:
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": profile.card_template,
            "title": {
                "tag": "plain_text",
                "content": f"{profile.emoji} {profile.name}",
            },
        },
        "elements": [
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": profile.entrance_cue,
                    },
                ],
            },
            {"tag": "markdown", "content": dialogue},
        ],
    }


def build_document_clue_card(
    *,
    title: str,
    document_url: str,
    summary: str | None = None,
    private_clue: bool = True,
) -> dict:
    preview = f"**《{title}》**"
    if summary:
        preview += f"\n\n{summary.strip()}"
    elements: list[dict] = [{"tag": "markdown", "content": preview}]
    elements.extend(
        [
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": (
                            "这份线索只对当前游戏所在的飞书企业开放。"
                            "如果浏览器登录了其他企业，请切回后再打开。"
                        ),
                    }
                ],
            },
            build_compact_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "text": {"tag": "plain_text", "content": "打开线索"},
                    "url": document_url,
                }
            ),
        ]
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "turquoise",
            "title": {
                "tag": "plain_text",
                "content": (
                    "🔓 私人线索已解锁" if private_clue else "🔎 调查线索"
                ),
            },
        },
        "elements": elements,
    }


def build_world_preview_card(
    markdown_content: str,
    *,
    world_title: str | None = None,
    draft_id: str | None = None,
) -> dict:
    display_title = (world_title or "准备进入这个世界").strip()
    card = build_markdown_info_card(
        title=f"🌍 {display_title[:50]}",
        markdown_content=markdown_content,
        template="indigo",
    )
    if draft_id:
        card["elements"].append(
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_FILLED,
                    "name": WORLD_START_CONFIRM,
                    "text": {
                        "tag": "plain_text",
                        "content": "开始游戏",
                    },
                    "value": {
                        "action": WORLD_START_CONFIRM,
                        "draft_id": draft_id,
                    },
                }
            )
        )
    return card


def build_world_deployment_failure_card(
    markdown_content: str,
    *,
    world_title: str,
    draft_id: str,
) -> dict:
    card = build_markdown_info_card(
        title=f"⚠️ 《{world_title[:40]}》没有完成开局",
        markdown_content=markdown_content,
        template="red",
    )
    card["elements"].extend(
        [
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_FILLED,
                    "name": WORLD_START_CONFIRM,
                    "text": {"tag": "plain_text", "content": "重新编译"},
                    "value": {
                        "action": WORLD_START_CONFIRM,
                        "draft_id": draft_id,
                    },
                }
            ),
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": CARD_BUTTON_OUTLINE,
                    "name": WORLD_EDIT_STORY_ACTION,
                    "text": {"tag": "plain_text", "content": "返回修改"},
                    "value": {
                        "action": WORLD_EDIT_STORY_ACTION,
                        "draft_id": draft_id,
                    },
                }
            ),
        ]
    )
    return card


def build_world_input_card(
    state: WorldInputState,
    *,
    error: str | None = None,
) -> dict:
    if state.state == "processing":
        return build_world_input_processing_card(state)
    if state.state == "compacting":
        return build_world_input_compacting_card(state)
    if state.state == "context_blocked":
        return build_world_input_submitted_card(state, status="context_limit")
    elements: list[dict] = []
    prompt = state.prompt
    if state.source_segments and state.mode == "initial" and prompt.startswith("先描述"):
        prompt = "直接修改下面的当前描述。觉得已经说清楚，就提交这版。"
    elements.append(
        {
            "tag": "markdown",
            "content": (
                f"**AI 整理出的方案与下一步**\n\n{prompt}"
                if state.source_segments
                else prompt
            ),
        }
    )
    if state.source_segments:
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    "**你写的原文**\n\n输入框保留的是你提交的文字，不是 AI 改写后的故事。"
                    "可以直接增加、删除或改写；保存后会重新整理上面的方案。"
                ),
            }
        )
    if error:
        elements.append({"tag": "markdown", "content": f"⚠️ {error}"})

    editor_notices, editor_form = build_world_story_editor(state)
    elements.extend(editor_notices)
    elements.append(editor_form)
    return {
        "config": {
            "wide_screen_mode": True,
            "width_mode": "fill",
            "update_multi": False,
        },
        "header": {
            "template": "indigo",
            "title": {
                "tag": "plain_text",
                "content": (
                    "继续完善这个世界"
                    if state.source_segments
                    else "创建一局飞书剧本杀"
                ),
            },
        },
        "elements": elements,
    }


def build_world_input_processing_card(state: WorldInputState) -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "indigo",
            "title": {"tag": "plain_text", "content": "正在理解你的世界"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    "你的世界描述已经收到。\n\n"
                    "我正在把它整理成可以预览的世界。完成后会主动发送下一步，"
                    "不用重复点击。"
                ),
            }
        ],
    }


def build_world_input_submitted_card(
    state: WorldInputState,
    *,
    status: str = "processing",
) -> dict:
    status_copy = {
        "processing": (
            "indigo",
            "世界描述已提交",
            "我正在整理这些设定。完成后会把下一步作为新消息发给你，不用重复提交。",
        ),
        "accepted": (
            "green",
            "世界描述已保存",
            "世界设定已经整理完成，下一步已作为新消息发送。",
        ),
        "needs_revision": (
            "yellow",
            "世界描述已保存",
            "当前设定还需要一处关键补充，新的输入卡片已经发送。",
        ),
        "failed": (
            "red",
            "世界描述已保存",
            "这次整理没有完成，原始内容仍然保留，新的重试卡片已经发送。",
        ),
        "context_limit": (
            "red",
            "世界描述已保存",
            "这份描述内容太多，暂时无法继续整理。已保存的内容不会丢失，"
            "请精简设定后重新创建。",
        ),
    }
    template, title, message = status_copy.get(status, status_copy["processing"])
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": f"已保存你提交的内容。\n\n{message}",
            }
        ],
    }


def build_world_input_expired_card() -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "grey",
            "title": {"tag": "plain_text", "content": "这张输入卡已经更新"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": "请使用聊天中最新的一张输入卡。这里的按钮已经停用。",
            }
        ],
    }


def build_world_input_compacting_card(state: WorldInputState) -> dict:
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "yellow",
            "title": {"tag": "plain_text", "content": "内容较多，正在帮你整理"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    "我会合并重复表达，同时保留已经说清楚的设定。\n\n"
                    "整理完成后，这张卡会自动恢复。你可以继续补充，也可以完成描述。"
                ),
            }
        ],
    }


def build_player_selection_card(
    *,
    candidate_open_ids: list[str],
    error: str | None = None,
) -> dict:
    form_elements: list[dict] = []
    if candidate_open_ids:
        form_elements.append(
            {
                "tag": "multi_select_person",
                "name": PLAYER_SELECTION_FIELD,
                "required": False,
                "width": "fill",
                "placeholder": {
                    "tag": "plain_text",
                    "content": (
                        f"选择 {MULTIPLAYER_MIN_COMPANIONS}～"
                        f"{MULTIPLAYER_MAX_COMPANIONS} 名已同意参加的成员"
                    ),
                },
                "options": [
                    {"value": open_id} for open_id in candidate_open_ids
                ],
            }
        )
    else:
        form_elements.append(
            {
                "tag": "markdown",
                "content": (
                    "目前还没有其他已同意参加的成员。朋友先私聊机器人报名后，"
                    "重新打开这张组队卡片即可选择。"
                ),
            }
        )
    form_elements.extend(
        [
            build_full_width_button_row(
                {
                    "tag": "button",
                    "action_type": "form_submit",
                    "name": PLAYER_SINGLE_ACTION,
                    "type": CARD_BUTTON_OUTLINE,
                    "text": {
                        "tag": "plain_text",
                        "content": "单人体验",
                    },
                }
            ),
            build_full_width_button_row(
                {
                    "tag": "button",
                    "action_type": "form_submit",
                    "name": PLAYER_MULTIPLAYER_ACTION,
                    "type": CARD_BUTTON_FILLED,
                    "text": {
                        "tag": "plain_text",
                        "content": "确认多人体验",
                    },
                }
            ),
        ]
    )
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": (
                "你会作为玩家自动加入，游戏由 AI 主持。多人体验再选择 "
                f"**{MULTIPLAYER_MIN_COMPANIONS}～{MULTIPLAYER_MAX_COMPANIONS} 名**"
                "一起玩的成员，总人数为 "
                f"{MULTIPLAYER_MIN_PLAYERS}～{MULTIPLAYER_MAX_PLAYERS} 人。"
                "这里只显示已经主动同意参加的成员。"
            ),
        }
    ]
    if error:
        elements.append({"tag": "markdown", "content": f"⚠️ {error}"})
    elements.append(
        {
            "tag": "form",
            "name": "player_selection_form",
            "elements": form_elements,
        }
    )
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": "这次和谁一起玩？"},
        },
        "elements": elements,
    }


def build_player_selection_confirmed_card(
    *,
    player_count: int,
) -> dict:
    mode = "这局你自己来" if player_count == 1 else f"这局一共 {player_count} 人"
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "green",
            "title": {"tag": "plain_text", "content": "好，人数定了"},
        },
        "elements": [
            {
                "tag": "markdown",
                "content": (
                    f"**{mode}**。你会作为玩家参与，我来主持。\n\n"
                    "接下来选一下内容量。"
                ),
            }
        ],
    }


def build_content_scale_card(
    *,
    draft_id: str,
    play_mode: str,
    player_count: int,
    selected_scale: str | None = None,
    image_enabled: bool = True,
    voice_enabled: bool = False,
    forbidden_topics: list[str] | None = None,
    error: str | None = None,
) -> dict:
    mode = "单人体验" if play_mode == "single" else f"多人体验，共 {player_count} 人"
    options = (
        ("short", "轻量", "每幕保留多种调查方式，减少支线和场景，较快进入最后选择"),
        ("standard", "完整", "三个阶段、多条线索和一次主要分支"),
        ("long", "丰富", "加入额外线索和支线，铺垫更充分"),
    )
    elements: list[dict] = [
        {
            "tag": "markdown",
            "content": (
                "好，参与方式定下来了。最后选一下这局的内容量。\n\n"
                "**✅ 已确认**\n"
                f"- 游玩方式：{mode}\n"
                f"- 会避开：{'、'.join(forbidden_topics or []) or '无'}\n"
                f"- 场景图片：{'开启（按本局设定动态生成）' if image_enabled else '关闭'}\n"
                f"- 角色语音：{'开启' if voice_enabled else '关闭'}\n\n"
                "**📚 本局节奏**\n\n"
                "第一次玩可以选完整；想快一点选轻量，想多探索一些就选丰富。"
            ),
        }
    ]
    if error:
        elements.append({"tag": "markdown", "content": f"⚠️ {error}"})
    for scale, label, description in options:
        index = {"short": "1️⃣", "standard": "2️⃣", "long": "3️⃣"}[scale]
        elements.append(
            {
                "tag": "markdown",
                "content": f"**{index} {label}**\n{description}",
            }
        )
        elements.append(
            build_full_width_button_row(
                {
                    "tag": "button",
                    "type": (
                        CARD_BUTTON_FILLED
                        if selected_scale == scale
                        else CARD_BUTTON_OUTLINE
                    ),
                    "name": CONTENT_SCALE_SELECT_ACTION,
                    "text": {"tag": "plain_text", "content": f"选择{label}"},
                    "value": {
                        "action": CONTENT_SCALE_SELECT_ACTION,
                        "draft_id": draft_id,
                        "content_scale": scale,
                    },
                }
            )
        )
    return {
        "config": {"wide_screen_mode": True, "update_multi": False},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": "🎮 这局想怎么玩？"},
        },
        "elements": elements,
    }
