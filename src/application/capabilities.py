from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..config import Settings
from ..store import Store


ViewerRole = Literal["admin", "user"]


@dataclass(frozen=True)
class ViewerContext:
    role: ViewerRole
    phase: Literal[
        "lobby", "selecting_template", "describing_world", "creating", "playing"
    ]
    title: str | None = None
    is_organizer: bool = False
    play_mode: Literal["single", "multiplayer"] | None = None


class CapabilityService:
    def __init__(self, settings: Settings, store: Store) -> None:
        self.settings = settings
        self.store = store

    def viewer_context(self, open_id: str) -> ViewerContext:
        role = self.store.system_role(self.settings.app_id, open_id)
        pending = self.store.pending_interaction(self.settings.app_id, open_id)
        if pending and pending["interaction_type"] == "template_selection":
            return ViewerContext(role=role, phase="selecting_template")
        if pending and pending["interaction_type"] == "free_description_input":
            return ViewerContext(role=role, phase="describing_world")
        draft = self.store.active_world_draft(open_id)
        if draft is not None:
            return ViewerContext(role=role, phase="creating")
        scene = self.store.private_scene_context(open_id)
        if scene is not None:
            owned = self.store.latest_running_session(open_id)
            return ViewerContext(
                role=role,
                phase="playing",
                title=scene["title"],
                play_mode=(
                    "single"
                    if int((scene.get("game_plan") or {}).get("player_count") or 1)
                    == 1
                    else "multiplayer"
                ),
                is_organizer=bool(
                    owned and owned["session_id"] == scene["session_id"]
                ),
            )
        return ViewerContext(role=role, phase="lobby")

    def help_text(self, open_id: str, *, include_admin_tools: bool = True) -> str:
        viewer = self.viewer_context(open_id)
        if viewer.phase == "selecting_template":
            text = (
                "**🎭 正在选择现成世界**\n\n"
                "直接告诉我序号或名字就可以继续；不想选了，也可以随时取消创建。"
            )
        elif viewer.phase == "describing_world":
            text = (
                "**🌍 正在自由创建**\n\n"
                "直接描述你想玩的世界；可以分几次补充，也可以随时取消。"
            )
        elif viewer.phase == "creating":
            text = (
                "**🧩 世界还在创建中**\n\n"
                "可以继续回答刚才的问题，也可以查看当前草稿或取消创建。"
            )
        elif viewer.phase == "playing":
            channel_note = (
                "这局是单人模式，调查、移动、角色对话和选择都在游戏群里完成。"
                if viewer.play_mode == "single"
                else "个人行动在这里完成；已经进入共同世界的结果会同步到游戏群。"
            )
            text = (
                f"**🎭 你正在《{viewer.title}》里**\n\n"
                "- 调查眼前的线索\n"
                "- 询问当前角色\n"
                "- 作出游戏内选择\n\n"
                f"{channel_note}\n\n"
                "不知道下一步时，可以问我现在能做什么；想离开时直接告诉我就好。"
            )
            if viewer.is_organizer:
                text += (
                    "\n\n你是本局发起人，同时也和其他人一样作为玩家参与；"
                    "游戏主持由 AI 负责。"
                )
        else:
            text = (
                "**🎮 想开始一局，可以选一种方式**\n\n"
                "**1️⃣ 模板创建**：从准备好的世界中选择。\n\n"
                "**2️⃣ 自由创建**：直接描述你想进入的世界。"
            )
        if include_admin_tools and viewer.role == "admin":
            text += "\n\n你还有管理员权限，需要调试工具时可以打开“管理员菜单”。"
        return text

    def admin_menu_text(self, open_id: str) -> str:
        if self.store.system_role(self.settings.app_id, open_id) != "admin":
            return "这个入口只对系统管理员开放。你仍然可以正常创建和参加游戏。"
        return (
            "**🛠️ 管理员入口**\n\n"
            "- **系统状态**：查看运行和失败记录\n"
            "- **AI测试**：检查模型连接\n"
            "- **重置状态**：结束并清理自己的当前测试局"
        )

    def system_status_text(self, open_id: str) -> str:
        if self.store.system_role(self.settings.app_id, open_id) != "admin":
            return "这个入口只对系统管理员开放。"
        summary = self.store.system_status_summary()
        return (
            "**🧭 当前系统状态**\n\n"
            f"- 运行中的世界：**{summary['active_sessions']}**\n"
            f"- 创建中的草稿：**{summary['active_drafts']}**\n"
            f"- 失败消息：**{summary['failed_messages']}**\n"
            f"- 待处理资源异常：**{summary['failed_resources']}**"
        )

    def is_admin(self, open_id: str) -> bool:
        return self.store.system_role(self.settings.app_id, open_id) == "admin"
