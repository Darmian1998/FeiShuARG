from __future__ import annotations


PROGRESS_COPY = {
    "lobby": "🎮 让我听听——你是想先看看玩法，还是已经准备开一局？",
    "creating": "🧩 我把你刚才那句话放回这个世界里理一理…",
    "creating_question": "🧭 等我一下，我想先弄清你是在问玩法，还是要继续补充这个世界。",
    "playing_intent": "🧭 让我对照一下这一局，看看你的意思会让哪里发生变化…",
    "playing_scene": "🔎 我去看看你现在在哪、手里又有了哪些线索…",
    "compiling_world": "🧩 好，设定定下来了。我正在把它变成一个真正能玩的世界，稍等我一下…",
    "deploying": "🚀 世界已经成形了。我正在并行准备场景、线索和声音，再布置游戏群…",
}

INTENT_PROGRESS_COPY = {
    "start_free": "✍️ 已识别为自定义世界。我正在保留你的主题和游玩偏好，准备世界描述。",
    "start_template": "🎭 已识别为现成世界。我正在打开模板目录并保留你的游玩偏好。",
    "template_catalog": "🎭 已识别为查看现成世界。我正在整理可选目录。",
    "creation_modify": "🧩 已识别为修改当前世界。我正在把改动放回现有设定。",
    "creation_advance": "🧭 已识别为继续创建。我正在核对设定是否足够进入下一步。",
    "creation_question": "🧭 已识别为创建过程中的问题。我正在结合当前进度回答。",
    "scene": "🔎 已识别为游戏内行动。我正在核对当前场景、线索和可执行动作。",
    "exit_game": "🚪 已识别为退出当前游戏。我正在核对参与状态和需要收回的权限。",
    "game_modes": "🎮 已识别为玩法咨询。我正在整理与你当前阶段相关的说明。",
    "help": "🧭 已识别为使用帮助。我正在整理你现在可以执行的操作。",
    "external": "🧭 已识别为游戏之外的请求。我正在确认产品边界。",
    "unclear": "🧭 这句话可能有不止一种含义。我正在结合当前阶段确认你的意图。",
}


def progress_copy(key: str) -> str:
    return PROGRESS_COPY.get(key, "🧭 让我想想这句话在眼前这件事里意味着什么…")


def gameplay_progress_copy(step: str) -> str:
    """Describe the selected action instead of emitting generic receipt copy."""
    clean = " ".join(step.split()).strip()
    if any(marker in clean for marker in ("前往", "进入", "来到", "走进")):
        return f"🧭 正在确认通往目标场景的路径：{clean[:48]}"
    if any(marker in clean for marker in ("调查", "检查", "核对", "观察", "分析")):
        return f"🔎 正在执行这项调查：{clean[:48]}"
    if any(marker in clean for marker in ("确认", "提交", "公开", "分享")):
        return f"🧩 正在让这项证据影响当前剧情：{clean[:48]}"
    if any(marker in clean for marker in ("选择", "决定")):
        return f"⚖️ 正在提交你的选择：{clean[:48]}"
    return f"🎮 正在执行：{clean[:48]}"


def intent_progress_copy(
    intent: str,
    *,
    phase: str,
    system_actions: list[str] | tuple[str, ...] = (),
) -> str:
    """Return an action-aligned status label, never hidden model reasoning."""
    actions = set(system_actions)
    if "reset_state" in actions:
        return "🧹 已识别为重置请求。我正在核对影响范围；确认前不会改变当前内容。"
    if "reset_conversation" in actions:
        return "🧹 已识别为忘记聊天记录。我正在确认哪些旧内容不再继续参考。"
    return INTENT_PROGRESS_COPY.get(
        intent,
        progress_copy(
            "playing_intent"
            if phase == "playing"
            else ("creating" if phase.startswith("creation:") else "lobby")
        ),
    )
