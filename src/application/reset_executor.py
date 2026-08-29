from __future__ import annotations

from ..cards import (
    build_markdown_info_card,
    build_player_selection_card,
)
from ..cleanup import ResetResult, reset_all_owned_games, reset_current_state
from ..config import Settings
from ..feishu import FeishuGateway
from ..store import Store
from .creation import WorldCreationService
from .lifecycle import clear_active_creation_conversation
from .reset_flow import ResetScope, load_reset_flow_context
from .routing_context import clear_routing_context


class ResetWorkflowExecutor:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        *,
        gateway: FeishuGateway | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.gateway = gateway

    def execute_immediate(
        self,
        open_id: str,
        scope: ResetScope,
        *,
        card_message_id: str | None = None,
        action_token: str | None = None,
    ) -> dict:
        if scope == ResetScope.STORY:
            WorldCreationService(self.settings, self.store).cancel(open_id)
            self._clear_routing(open_id)
            return self._result_card(
                "故事已清空",
                "原来的世界设定已经取消。直接发送新的主题、身份或场景，我会重新理解。",
            )

        if scope == ResetScope.CONFIG:
            WorldCreationService(self.settings, self.store).reset_config(open_id)
            candidates = [
                player.open_id
                for player in self.store.consented_players(limit=50)
                if player.open_id != open_id
            ]
            return build_player_selection_card(candidate_open_ids=candidates)

        if scope == ResetScope.DRAFT:
            reply = WorldCreationService(self.settings, self.store).cancel(open_id)
            self._clear_routing(open_id)
            return self._result_card("创建流程已重置", reply.text)

        if scope == ResetScope.CONVERSATION:
            cleared = self.store.clear_dialog_memory(self.settings.app_id, open_id)
            cleared += clear_active_creation_conversation(self.store, open_id)
            self._clear_routing(open_id)
            return self._result_card(
                "聊天记忆已清除",
                (
                    "之后机器人不会再参考先前的聊天内容；飞书消息仍然保留，"
                    "当前故事、草稿和游戏进度没有变化。"
                    if cleared
                    else "当前没有需要忘记的聊天内容；故事和游戏状态没有变化。"
                ),
            )

        if scope == ResetScope.GAME:
            context = load_reset_flow_context(self.settings, self.store, open_id)
            if not context.has_session:
                reply = WorldCreationService(self.settings, self.store).cancel(open_id)
                self._clear_routing(open_id)
                return self._result_card("整个游戏已重置", reply.text)
        raise ValueError("这个重置范围需要后台处理。")

    def reset_entire_game(
        self,
        requester_open_id: str,
        target_owner_open_id: str,
        *,
        clear_conversation_after: bool = False,
    ) -> tuple[ResetResult, str]:
        if self.gateway is None:
            raise RuntimeError("整局清理需要飞书网关")
        result = reset_current_state(
            self.settings,
            target_owner_open_id,
            store=self.store,
            gateway=self.gateway,
        )
        self._clear_routing(requester_open_id)
        if clear_conversation_after:
            self.store.clear_dialog_memory(
                self.settings.app_id,
                requester_open_id,
            )
        if not result.success:
            return result, (
                "重置已经开始，但仍有部分临时资源没有清理完成。"
                "记录仍然保留，可以安全重试。"
            )
        details: list[str] = []
        if result.cancelled_drafts:
            details.append("当前创建草稿已取消")
        if result.dissolved_chats:
            details.append("临时游戏群已解散")
        if result.deleted_documents:
            details.append(f"{result.deleted_documents} 份临时文档已删除")
        if not details:
            details.append("当前游戏状态已清理")
        return result, "整个游戏已经重置。" + "；".join(details) + "。"

    def reset_all_games(
        self,
        requester_open_id: str,
        *,
        clear_conversation_after: bool = False,
    ) -> tuple[ResetResult, str]:
        if self.gateway is None:
            raise RuntimeError("全部游戏清理需要飞书网关")
        result = reset_all_owned_games(
            self.settings,
            requester_open_id,
            store=self.store,
            gateway=self.gateway,
        )
        self._clear_routing(requester_open_id)
        if clear_conversation_after:
            self.store.clear_dialog_memory(
                self.settings.app_id,
                requester_open_id,
            )
        if not result.success:
            return result, (
                "全部游戏已经开始清理，但仍有部分临时资源没有收好。"
                "其他已经处理完成的游戏不受影响，可以安全重试未完成部分。"
            )
        details: list[str] = []
        if result.sessions_cleaned:
            details.append(f"{result.sessions_cleaned} 局游戏已结束")
        if result.dissolved_chats:
            details.append(f"{result.dissolved_chats} 个临时群已解散")
        if result.deleted_documents:
            details.append(f"{result.deleted_documents} 份临时文档已删除")
        if result.cancelled_drafts:
            details.append("未完成的创建草稿已取消")
        if not details:
            details.append("当前没有需要清理的游戏或草稿")
        return result, "所有游戏已经重置。" + "；".join(details) + "。"

    def _clear_routing(self, open_id: str) -> None:
        clear_routing_context(
            self.store,
            app_id=self.settings.app_id,
            open_id=open_id,
        )

    @staticmethod
    def _result_card(title: str, text: str) -> dict:
        return build_markdown_info_card(
            title=title,
            markdown_content=text,
            template="green",
        )
