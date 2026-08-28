from __future__ import annotations

import re


GAME_LANGUAGE_MARKERS = (
    "调查",
    "查看",
    "看看",
    "检查",
    "观察",
    "寻找",
    "搜索",
    "线索",
    "日志",
    "场景",
    "房间",
    "角色",
    "npc",
    "对话",
    "询问",
    "问问",
    "提示",
    "目标",
    "秘密",
    "身份",
    "规则",
    "结局",
    "选择",
    "行动",
    "移动",
    "进入",
    "前往",
    "继续前进",
    "下一场景",
    "下一个场景",
    "公开",
    "提交",
    "接入",
    "写入",
    "发送给",
    "下一步",
    "接下来",
    "发生了什么",
    "能做什么",
    "可信吗",
)


def is_action_help_request(text: str) -> bool:
    normalized = re.sub(
        r"[\s，,。！？!?、：:]+",
        "",
        text.strip().lower(),
    )
    if not normalized:
        return False
    return bool(
        re.fullmatch(
            r"(?:(?:我)?(?:现在|目前|接下来|下一步|然后)?"
            r"(?:还)?(?:该|能|可以|应该)?(?:做|干)(?:点)?(?:什么|啥|嘛)"
            r"|(?:接下来|下一步|然后)(?:呢|怎么办|做什么|干什么)?"
            r"|(?:我)?(?:现在|接下来)?怎么办)",
            normalized,
        )
    )


def obvious_external_reply(text: str) -> str | None:
    normalized = text.strip().lower()
    explicit_phrases = (
        "今天天气",
        "天气预报",
        "股票价格",
        "最新新闻",
        "翻译这段",
        "帮我写邮件",
        "帮我回复邮件",
        "替我回复邮件",
        "处理一下邮件",
        "写工作文档",
        "帮我做ppt",
        "帮我改简历",
        "推荐餐厅",
        "给我菜谱",
        "医疗建议",
        "法律意见",
        "投资建议",
        "讲个笑话",
        "写一首诗",
        "写首诗",
    )
    asks_for_code = bool(
        re.search(r"(?:帮我|请|给我).{0,8}(?:写|生成|修改).{0,8}(?:代码|python|java)", normalized)
        or re.search(r"(?:python|java).{0,8}(?:教程|代码|报错)", normalized)
    )
    if asks_for_code or any(phrase in normalized for phrase in explicit_phrases):
        return "这个我帮不上。想玩一局时再叫我。"
    return None


def is_plausible_game_message(text: str, visible_context: dict) -> bool:
    normalized = text.strip().lower()
    if is_action_help_request(text):
        return True
    if any(marker in normalized for marker in GAME_LANGUAGE_MARKERS):
        return True

    context_terms: list[str] = [
        str(visible_context.get("session_title", "")),
        str(visible_context.get("current_scene", "")),
    ]
    role = visible_context.get("role") or {}
    context_terms.extend(
        str(role.get(field, "")) for field in ("id", "name", "public_identity", "goal")
    )
    for clue in visible_context.get("known_clues", []):
        context_terms.extend([str(clue.get("id", "")), str(clue.get("title", ""))])
    for npc in visible_context.get("available_npcs", []):
        context_terms.extend([str(npc.get("id", "")), str(npc.get("name", ""))])
    for action in visible_context.get("allowed_actions", []):
        context_terms.extend(
            [
                str(action.get("label", "")),
                str(action.get("action", "")),
                str(action.get("target", "")),
            ]
        )
    return any(
        len(term.strip()) >= 2 and term.strip().lower() in normalized
        for term in context_terms
    )
