from __future__ import annotations

import re
from dataclasses import dataclass

from .creation_slots import (
    extract_creation_preference_slots,
    is_immediate_start_request,
)
from .player_limits import MULTIPLAYER_MAX_PLAYERS, MULTIPLAYER_MIN_PLAYERS


HELP_TEXT = (
    "**🎮 开始一局，先选择故事从哪里来**\n\n"
    "**1️⃣ 现成模板（模板创建）**\n"
    "从已经准备好的完整世界中选择，很快就能开局。\n\n"
    "**2️⃣ 自由创建**\n"
    "直接描述你想进入的世界，我会陪你把它整理成一局游戏。\n\n"
    "选好故事后，再单独设置单人或多人，以及轻量、完整或丰富的内容量。"
)

GAME_MODES_TEXT = (
    "玩法不是几种互相排斥的模式，而是三层可以组合的选择。\n\n"
    "进入游戏后，你会调查线索、询问角色并在剧情分支中作出选择；机器人负责主持和推进。\n\n"
    "**1️⃣ 故事来源**\n"
    "- **现成模板（模板创建）**：从五个已经写好的完整世界中选择。\n"
    "- **自由创建**：描述一个新世界，由系统整理角色、线索和剧情。\n\n"
    "**2️⃣ 参与方式**\n"
    "- **单人**：只有你是玩家，机器人主持并扮演其他角色；全部操作都在游戏群聊完成。\n"
    f"- **多人**：{MULTIPLAYER_MIN_PLAYERS}～{MULTIPLAYER_MAX_PLAYERS} 名玩家"
    "分别获得角色和秘密；个人行动在私聊，共同变化进入游戏群聊。\n\n"
    "**3️⃣ 内容量**\n"
    "- **轻量**：每幕保留多种调查方式，减少旁证和场景，更快进入最终选择。\n"
    "- **完整**：按三个阶段展开，包含多条线索和一次重要分支。\n"
    "- **丰富**：加入更多旁证、支线和角色铺垫，让选择更有分量。\n\n"
    "例如“丰富的单人模板”就是：现成模板 + 单人 + 丰富内容。\n\n"
    "想看现成世界，可以问“有哪些模板”；想自己设定，直接说“自由创建”。"
)

CREATION_METHODS_TEXT = (
    "**🌍 先选择故事从哪里来**\n\n"
    "- **现成模板（模板创建）**：选择一个已经写好并配齐角色、线索、场景和结局的世界，开局更快。\n"
    "- **自由创建**：你先描述主题和核心异常，系统再为这一局生成完整世界。\n\n"
    "这是故事来源的区别。单人或多人、轻量或丰富，都在选好故事后另外设置。"
)

PLAY_MODE_TEXT = (
    "**👥 再选择谁来玩**\n\n"
    "- **单人**：只有你是玩家，机器人扮演其他角色；调查、移动和选择都在游戏群完成。\n"
    f"- **多人**：{MULTIPLAYER_MIN_PLAYERS}～{MULTIPLAYER_MAX_PLAYERS} 名玩家"
    "各自拥有角色和秘密；个人行动在机器人私聊，共同结果同步到游戏群。\n\n"
    "单人和多人都可以搭配现成模板或自由创建，也都能选择不同内容量。"
)

CONTENT_SCALE_TEXT = (
    "**📚 最后选择本局内容量**\n\n"
    "- **轻量**：每幕保留多种调查方式，减少旁证和场景，更快进入最终选择。\n"
    "- **完整**：按三个阶段展开，包含多条线索和一次重要分支。\n"
    "- **丰富**：加入更多旁证、支线和角色铺垫，让选择更有分量。\n\n"
    "内容量不会改变你选择的模板或参与人数。"
)

LLM_TEST_COMMAND = "AI测试"
TEMPLATE_CREATE_COMMAND = "模板创建"
FREE_CREATE_PREFIX = "自由创建"
CANCEL_CREATE_COMMAND = "取消创建"
RESET_STATE_COMMAND = "重置状态"
CONFIRM_CREATE_COMMAND = "确认创建"
ADMIN_MENU_COMMAND = "管理员菜单"
SYSTEM_STATUS_COMMAND = "系统状态"


def _normalize_intent(text: str) -> str:
    return re.sub(r"[\s，,。！？!?、：:]+", "", text.strip().lower())


def canonicalize_creation_vocabulary(text: str) -> str:
    """Correct product-term typos without rewriting real story vocabulary."""
    corrected = text.strip().replace("模版", "模板").replace("摸板", "模板")
    corrected = re.sub(
        r"(单人|多人)模块(?=$|模式|玩法|创建|轻量|完整|丰富)",
        r"\1模板",
        corrected,
    )
    corrected = corrected.replace("模块模式", "模板模式")
    return corrected


@dataclass(frozen=True)
class LifecycleRequest:
    exit_game: bool = False
    reset_state: bool = False
    reset_conversation: bool = False


@dataclass(frozen=True)
class TemplateEntryRequest:
    play_mode: str | None = None
    player_count: int | None = None
    content_scale: str | None = None


def is_exit_game_command(text: str) -> bool:
    normalized = _normalize_intent(text)
    if (
        normalized.startswith(("怎么", "如何", "能不能", "是否"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "不想退出",
                "不想离开",
                "不要退出",
                "别退出",
                "不退出",
            )
        )
    ):
        return False
    if normalized in {"退出", "退出游戏", "退出当前游戏", "退了"}:
        return True
    explicit_exit = bool(
        re.fullmatch(
            r"(?:"
            r"(?:我想|我要|我希望|我只想|请|麻烦)?(?:退出|离开|结束)"
            r"(?:当前|当前的|这个|这场|这次|这一局|这局|本局|正在玩的)?"
            r"(?:游戏|这一局|这局)(?:吧|了|啦|谢谢)?"
            r"|(?:我)?不想玩(?:这个|这场|这局|本局)?(?:游戏)?了?"
            r"|(?:这个|这场|这局|本局)?不玩了"
            r")",
            normalized,
        )
    )
    if explicit_exit:
        return True
    return bool(
        re.fullmatch(
            r"(?:"
            r"(?:我)?(?:先)?(?:退|撤)(?:了|啦|吧)?"
            r"|(?:这局|这场|本局)(?:就)?(?:到这|到这里|到此为止)(?:吧|了|啦)?"
            r"|(?:我)?(?:不想|不再|不)(?:继续|接着)(?:玩)?"
            r"(?:这局|这场|本局|游戏)?(?:了|啦|吧)?"
            r"|(?:我)?(?:停止参与|结束参与|不参加)"
            r"(?:这局|这场|本局|游戏)?(?:了|啦|吧)?"
            r"|(?:请|麻烦)?把我(?:移出|踢出)(?:这局|这场|本局|游戏|群聊)(?:吧)?"
            r"|(?:后面|接下来)(?:你们|他们|机器人)?继续(?:吧)?"
            r"(?:我)?(?:先)?(?:退|撤)(?:了|啦)?"
            r")",
            normalized,
        )
    )


def is_reselect_template_request(text: str) -> bool:
    normalized = _normalize_intent(text)
    if (
        normalized.startswith(("怎么", "如何", "能不能", "是否", "可以"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "不想重新选",
                "不要重新选",
                "不想换",
                "不要换",
                "不换模板",
                "别换模板",
            )
        )
    ):
        return False
    if any(
        marker in normalized
        for marker in (
            "重新选模板",
            "重新选择模板",
            "重选模板",
            "换个模板",
            "换一个模板",
            "换个剧本",
            "换一个剧本",
            "换个故事",
            "换一个故事",
            "选别的模板",
            "选其他模板",
            "返回模板列表",
            "回到模板列表",
            "重新选世界",
            "重新选择世界",
            "换个世界",
            "换一个世界",
            "看看别的模板",
            "看看其他模板",
            "看看别的世界",
            "看看其他世界",
        )
    ):
        return True
    return bool(
        re.fullmatch(
            r"(?:"
            r"(?:我想|我要|我想要|请|麻烦)?(?:重新选|重新选择|重选)"
            r"(?:模板|剧本|故事|世界)?(?:吧|了|啦)?"
            r"|(?:我)?(?:想玩|要玩)(?:别的|其他的)(?:模板|剧本|故事|世界)?"
            r"(?:吧|了|啦)?"
            r"|(?:这个|这个模板|这个剧本|这个故事|这个世界)?"
            r"(?:我)?(?:不喜欢|不想玩|不太想玩)(?:了)?"
            r"(?:换个|换一个)(?:模板|剧本|故事|世界)?(?:吧|了|啦)?"
            r")",
            normalized,
        )
    )


def is_reset_state_request(text: str) -> bool:
    normalized = _normalize_intent(text)
    if (
        normalized.startswith(
            ("怎么", "如何", "为什么", "能不能", "是否", "我想知道", "介绍")
        )
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "是什么意思",
                "会怎样",
                "会怎么样",
                "有什么影响",
                "不要重置",
                "不想重置",
                "别重置",
                "不清理状态",
                "别清理状态",
            )
        )
    ):
        return False
    return any(
        marker in normalized
        for marker in (
            "重置状态",
            "状态重置",
            "重置当前状态",
            "重置一下状态",
            "把状态重置",
            "重置游戏",
            "重置这局",
            "重置本局",
            "清理当前状态",
            "清空当前状态",
            "结束并清理这局",
            "结束这局并清理",
            "彻底结束并清理",
        )
    )


def is_restart_game_request(text: str) -> bool:
    normalized = _normalize_intent(text)
    if (
        not normalized
        or normalized.startswith(("怎么", "如何", "为什么", "能不能", "是否"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "不要重新开始",
                "别重新开始",
                "不想重新开始",
                "重新开始模板",
                "重新开始选择",
            )
        )
    ):
        return False
    restart_phrase = normalized.rstrip("吧啊呢呀啦了哦")
    return restart_phrase in {
        "重新开始",
        "重新开始游戏",
        "重新开始一下游戏",
        "我想重新开始",
        "我想重新开始游戏",
        "从头开始",
        "从头开始游戏",
        "我想从头开始",
        "把这局从头开始",
        "重新来一局",
        "从头再来一局",
        "再来一局",
    }


def is_reset_conversation_request(text: str) -> bool:
    normalized = _normalize_intent(text)
    if (
        normalized.startswith(("怎么", "如何", "为什么", "能不能", "是否"))
        or normalized.endswith(("吗", "么"))
        or any(
            marker in normalized
            for marker in (
                "不要重置对话",
                "不想重置对话",
                "别重置对话",
                "不要清空对话",
                "别清空对话",
            )
        )
    ):
        return False
    return any(
        marker in normalized
        for marker in (
            "重置对话",
            "重置聊天",
            "清空对话",
            "清除对话",
            "清空聊天记录",
            "清除聊天记录",
            "忘掉这段对话",
            "忘记这段对话",
        )
    )


def parse_lifecycle_request(text: str) -> LifecycleRequest | None:
    normalized = _normalize_intent(text)
    if (
        not normalized
        or normalized.startswith(("怎么", "如何", "为什么", "能不能", "是否"))
        or normalized.endswith(("吗", "么"))
    ):
        return None
    parts = [
        part.strip()
        for part in re.split(
            r"(?:并且|然后|接着|同时|顺便|之后|并|再|[，,。；;])",
            text,
        )
        if part.strip()
    ] or [text]
    normalized_parts = [
        _normalize_intent(part).rstrip("吧啊呢呀啦了哦") for part in parts
    ]
    exit_game = any(is_exit_game_command(part) for part in parts)
    if len(parts) > 1 and any(
        part in {"退出", "离开", "结束", "退", "撤"}
        for part in normalized_parts
    ):
        exit_game = True
    reset_conversation = any(
        is_reset_conversation_request(part) for part in parts
    )
    reset_state = any(is_reset_state_request(part) for part in parts) or any(
        part
        in {
            "重置",
            "请重置",
            "帮我重置",
            "重置状态",
            "清理",
            "清理状态",
            "清空状态",
        }
        for part in normalized_parts
    )
    if exit_game and any(
        part
        in {
            "重置",
            "请重置",
            "帮我重置",
            "重置游戏",
            "重置这局",
            "重置本局",
        }
        for part in normalized_parts
    ):
        reset_state = True
    if not (exit_game or reset_state or reset_conversation):
        return None
    return LifecycleRequest(
        exit_game=exit_game,
        reset_state=reset_state,
        reset_conversation=reset_conversation,
    )


def is_start_game_request(text: str) -> bool:
    normalized = _normalize_intent(text)
    if normalized.endswith(("吗", "么")) or normalized.startswith(("能不能", "是否")):
        return False
    return normalized in {
        "可以",
        "确认",
        "确认创建",
        "开始",
        "开局",
        "现在可以开始游戏",
        "现在可以开始游戏了",
        "可以开始游戏了",
        "开始游戏",
        "开始吧",
        "确认开局",
        "就这样开始",
        "准备好了开始吧",
    }


def is_template_create_request(text: str) -> bool:
    return parse_template_entry_request(text) is not None


def parse_template_entry_request(text: str) -> TemplateEntryRequest | None:
    normalized = _normalize_intent(canonicalize_creation_vocabulary(text))
    if any(
        word in normalized
        for word in (
            "是什么",
            "怎么",
            "如何",
            "介绍",
            "区别",
            "有哪些",
            "有什么",
            "怎么样",
            "能不能",
            "是否",
        )
    ) or normalized.endswith(("吗", "么")):
        return None
    mentions_template = "模板" in normalized or "固定剧本" in normalized
    wants_to_start = any(
        marker in normalized
        for marker in (
            "我想",
            "我要",
            "我选",
            "我玩",
            "想玩",
            "开始",
            "使用",
            "选择",
            "来个",
            "玩下",
        )
    )
    exact_template = bool(
        re.fullmatch(
            r"(?:(?:我想|我要|我选|我玩|想玩|开始|使用|用|选择)?(?:玩)?)"
            r"模板(?:创建|模式|玩法)?(?:吧|了|啦)?",
            normalized,
        )
    )
    slots = extract_creation_preference_slots(normalized)
    if not mentions_template or not (wants_to_start or exact_template or slots.has_any):
        return None
    return TemplateEntryRequest(
        play_mode=slots.play_mode,
        player_count=slots.player_count,
        content_scale=slots.content_scale,
    )


def is_template_catalog_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    mentions_template = "模板" in normalized or "固定剧本" in normalized
    if any(
        marker in normalized
        for marker in (
            "模板创建是什么",
            "模板模式是什么",
            "模板玩法是什么",
            "模板和自由创建",
            "模板与自由创建",
            "模板创建和自由创建",
            "模板创建与自由创建",
        )
    ):
        return False
    asks_catalog = any(
        marker in normalized
        for marker in ("哪些", "有什么", "有几个", "列表", "可选", "介绍")
    )
    return mentions_template and asks_catalog


def is_other_templates_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    mentions_template = "模板" in normalized or "固定剧本" in normalized
    asks_other = any(
        marker in normalized
        for marker in ("其他", "别的", "更多", "只有一个", "就一个")
    )
    return mentions_template and asks_other


def parse_free_create_request(text: str) -> str | None:
    normalized = text.strip()
    match = re.fullmatch(
        r"(?:我想|我要|我想玩|我选择|请)?自由创建(?:一个|个)?[\s：:]*(.*)",
        normalized,
    )
    if match is None:
        return None
    description = match.group(1).strip().lstrip("，,：: ")
    description = description.rstrip("吧啊呀啦呢呗嘛").strip()
    if description.startswith(("是什么", "怎么", "如何", "介绍")):
        return None
    return description


def extract_custom_world_subject(text: str) -> str | None:
    """Return the user-named theme after removing generic creation wording."""
    normalized = _normalize_intent(
        canonicalize_creation_vocabulary(text)
    ).rstrip("吧啊呢吗呀啦")
    if not normalized or any(
        marker in normalized
        for marker in ("有哪些", "有什么", "怎么", "如何", "能不能", "是否")
    ):
        return None
    if "模板" in normalized or "固定剧本" in normalized:
        return None
    explicit_world_marker = any(
        marker in normalized for marker in ("主题", "背景", "世界观", "设定")
    )
    if not explicit_world_marker and (
        "选择" in normalized
        or "我选" in normalized
        or re.search(r"第?[一二三四五六七八九十\d]+个", normalized)
        or any(marker in normalized for marker in ("这个", "那个", "有关的"))
    ):
        return None
    if not any(
        marker in normalized
        for marker in ("我想", "我要", "想玩", "来个", "来一个", "创建", "做一个")
    ):
        return None

    subject = re.sub(
        r"^(?:我想玩?|我要玩?|想玩|给我来|来|请帮我|帮我|创建|做)"
        r"(?:一个|个|一场|场|一局|局)?",
        "",
        normalized,
    )
    subject = re.sub(
        r"(?:主题|背景|世界观|设定)(?:的)?(?:单人|多人)?(?:游戏|冒险|世界)?$",
        "",
        subject,
    )
    generic_suffix = re.compile(
        r"(?:单人|多人|[二两俩三四五六2-6]人|轻量|完整|丰富|短篇|标准|长篇|游戏|冒险)$"
    )
    while generic_suffix.search(subject):
        subject = generic_suffix.sub("", subject)
    subject = subject.strip("的一个场局")
    return subject if len(subject) >= 2 else None


def looks_like_custom_world_request(text: str) -> bool:
    """Distinguish a user-specified world from a request for bundled templates."""
    return extract_custom_world_subject(text) is not None


def free_create_description_from_intent(text: str) -> str:
    """Keep concrete lobby wording when Mini routes it to free creation."""

    parsed = parse_free_create_request(text)
    if parsed is not None:
        return parsed
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    if normalized in {
        "开始自由创建",
        "进入自由创建",
        "我想自由创建",
        "我要自由创建",
        "我想玩自由创建",
        "自由模式",
    }:
        return ""
    return text.strip()


def is_creation_methods_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    if "模板" in normalized and "自由创建" in normalized:
        return any(
            marker in normalized
            for marker in ("区别", "不同", "怎么选", "哪个好", "介绍", "什么")
        )
    return normalized in {
        "模板创建是什么",
        "模板模式是什么",
        "模板玩法是什么",
        "自由创建是什么",
        "自由模式是什么",
    }


def is_play_mode_help_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    if "单人" in normalized and "多人" in normalized:
        return any(
            marker in normalized
            for marker in ("区别", "不同", "怎么选", "哪个好", "介绍", "什么")
        )
    return normalized in {
        "支持几个人",
        "可以几个人玩",
        "能几个人玩",
        "最多几个人",
        "单人怎么玩",
        "多人怎么玩",
    }


def is_content_scale_help_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    scale_mentions = sum(
        marker in normalized for marker in ("轻量", "完整", "丰富")
    )
    mentions_scale = (
        "剧情规模" in normalized or "内容量" in normalized or scale_mentions >= 2
    )
    return mentions_scale and any(
        marker in normalized
        for marker in ("区别", "不同", "怎么选", "哪个好", "介绍", "什么")
    )


def product_help_reply(text: str, *, image_enabled: bool = True) -> str | None:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    if is_creation_methods_query(text):
        return CREATION_METHODS_TEXT
    if is_play_mode_help_query(text):
        return PLAY_MODE_TEXT
    if is_content_scale_help_query(text):
        return CONTENT_SCALE_TEXT
    if is_game_modes_query(text) or normalized in {
        "有什么游戏模式",
        "有哪些游戏模式",
        "游戏模式有哪些",
        "有什么玩法",
        "现在有什么玩法",
        "有哪些玩法",
        "玩法介绍",
        "介绍一下游戏模式",
        "现在能玩什么",
        "游戏怎么玩",
        "怎么创建游戏",
        "怎么开始游戏",
    }:
        return GAME_MODES_TEXT
    if normalized in {"帮助", "使用帮助", "菜单", "你能做什么", "有什么功能"}:
        return HELP_TEXT
    if normalized in {"怎么加入游戏", "如何加入游戏", "我怎么加入"}:
        return "想加入测试局，发送“加入游戏 我的代号”，把“我的代号”换成你想用的名字。"
    if normalized in {"怎么退出游戏", "如何退出游戏", "怎么离开游戏"}:
        return (
            "想离开正在玩的游戏，直接告诉我你的意思就可以，不需要固定说法。"
            "退出后会停止场景私聊、移出本局群聊，并把角色交给机器人代管。"
        )
    if normalized in {"能生成图片", "可以生成图片", "支持生图", "有图片"}:
        state = "默认开启" if image_enabled else "当前关闭"
        return f"支持场景图片，现在是{state}。创建世界时也可以单独选择开启或关闭。"
    if normalized in {
        "会读取我的工作数据",
        "会用我的工作数据",
        "会读取隐私",
        "隐私安全",
    }:
        return "不会用你的真实工作内容生成游戏秘密。游戏只使用你主动提供的设定和本局状态。"
    if normalized in {"你好", "嗨", "hello", "在吗"}:
        return "我在。想玩一局时，直接叫我就好。👋"
    if normalized in {"谢谢", "好的", "明白了", "知道了"}:
        return "不客气。"
    return None


def is_game_modes_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    if "模板" in normalized or "固定剧本" in normalized:
        return False
    if "游戏模式" in normalized and any(
        marker in normalized for marker in ("什么", "哪些", "介绍", "有", "怎么玩")
    ):
        return True
    if "玩法" in normalized and any(
        marker in normalized for marker in ("什么", "哪些", "介绍", "有", "怎么玩")
    ):
        return True
    if re.fullmatch(
        r"(?:(?:你们)?(?:这|这个)?游戏)?(?:具体)?(?:是)?怎么玩(?:的)?",
        normalized,
    ):
        return True
    return normalized in {"现在能玩什么", "游戏怎么玩", "怎么玩"}


def looks_like_product_question(text: str) -> bool:
    normalized = _normalize_intent(text)
    product_terms = (
        "玩法",
        "游戏模式",
        "模板",
        "功能",
        "模型",
        "图片",
        "生图",
        "隐私",
        "加入游戏",
        "退出游戏",
        "管理员",
        "单人",
        "多人",
        "参与人数",
        "剧情规模",
    )
    question_terms = ("什么", "哪些", "怎么", "如何", "为什么", "能不能", "是否", "吗")
    return any(term in normalized for term in product_terms) and any(
        term in normalized for term in question_terms
    )


def product_intent_label(text: str, *, image_enabled: bool = True) -> str | None:
    reply = product_help_reply(text, image_enabled=image_enabled)
    if reply is None:
        return None
    if reply in {
        GAME_MODES_TEXT,
        CREATION_METHODS_TEXT,
        PLAY_MODE_TEXT,
        CONTENT_SCALE_TEXT,
    }:
        return "game_modes"
    if "加入测试局" in reply:
        return "join_help"
    if "退出后会停止场景私聊" in reply:
        return "exit_help"
    if "场景图片" in reply:
        return "image_capability"
    if "真实工作内容" in reply:
        return "privacy"
    return "help"


def is_help_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    return normalized in {"帮助", "使用帮助", "菜单", "你能做什么", "有什么功能"}


def is_admin_menu_query(text: str) -> bool:
    return _normalize_intent(text).rstrip("吧啊呢吗呀啦") == ADMIN_MENU_COMMAND


def is_model_identity_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    return normalized in {
        "你是什么模型",
        "你用的什么模型",
        "底层是什么模型",
        "你是谁",
        "介绍一下你自己",
        "介绍你自己",
        "自我介绍",
        "你能介绍一下自己",
    }


def is_self_identity_query(text: str) -> bool:
    normalized = _normalize_intent(text).rstrip("吧啊呢吗呀啦")
    return normalized in {
        "我是谁",
        "我现在是谁",
        "这局我是谁",
        "我是什么角色",
        "我的角色是谁",
        "我扮演谁",
        "我在这里是什么身份",
        "我的身份是什么",
        "这局给我分了谁",
        "我现在是哪一位",
    }


def model_identity_reply(model_name: str) -> str:
    display_name = {
        "doubao-seed-2-0-lite-260428": "火山方舟的豆包 Seed 2.0 Lite",
        "doubao-seed-2-0-mini-260428": "火山方舟的豆包 Seed 2.0 Mini",
        "doubao-seed-2-1-pro-260628": "火山方舟的豆包 Seed 2.1 Pro",
    }.get(model_name, model_name)
    return (
        f"我是飞书剧本杀的 AI 游戏主持人，底层现在使用{display_name}。"
        "我会陪你创建世界，开局后负责主持、叙事和扮演 NPC；"
        "发起人也会作为玩家一起入局。🎭"
    )


def parse_join_command(text: str) -> str | None:
    normalized = text.strip()
    prefixes = ("加入游戏，我的代号是", "加入游戏,我的代号是", "加入游戏 ")
    for prefix in prefixes:
        if normalized.startswith(prefix):
            codename = normalized[len(prefix) :].strip(" ：:")
            return codename[:32] or None
    return None


def demo_narrative(text: str) -> str | None:
    command = text.strip()
    replies = {
        "当前状态": "📡 现在是第三幕前夕。未来日志已经公开，接下来需要决定是否修改返航坐标。",
        "调查 航行日志": "🔎 你把日志签名核对了三遍——没错，就是你的密钥。但时间戳来自七分钟后。这个事实已经被系统锁定，我也改不了。",
        "选择 返航": "🛰️ 你保留了原坐标。回声号顺利跃迁，可舷窗外已经停着另一艘回声号……它看起来比你们早到了很多年。",
        "选择 改道": "🌌 你信了未来的自己，临时改掉坐标。飞船躲开了时间闭环，但原来的时间线也从导航图上彻底消失了。",
    }
    return replies.get(command)
