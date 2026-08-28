from __future__ import annotations

import logging

from .play_mode_policy import PlayModePolicy


LOGGER = logging.getLogger(__name__)


class IdentityService:
    def __init__(self, store, gateway) -> None:
        self.store = store
        self.gateway = gateway

    def reply(
        self,
        *,
        open_id: str,
        chat_type: str,
        chat_id: str | None = None,
    ) -> str:
        group_scene = None
        if chat_type != "p2p":
            group_lookup = getattr(self.store, "group_scene_context", None)
            if callable(group_lookup) and chat_id:
                group_scene = group_lookup(chat_id, open_id)
            if (
                group_scene is not None
                and PlayModePolicy.from_plan(
                    group_scene["game_plan"]
                ).allows_group_gameplay()
            ):
                try:
                    if self.gateway.get_chat_user_count(chat_id) != 1:
                        return (
                            "这局按单人模式创建，但群成员已经发生变化。"
                            "为了避免角色信息泄漏，身份信息已暂停展示。"
                        )
                except Exception:
                    return "暂时无法确认单人游戏群的成员状态，因此没有展示角色信息。"
                return self._role_reply(group_scene, single_player=True)
            if self.store.private_scene_context(open_id) is not None:
                return "角色身份属于私人信息。我会在私聊里告诉你。"
            return "为了保护身份信息，请在私聊里问我。"

        scene = self.store.private_scene_context(open_id)
        if scene is not None:
            if PlayModePolicy.from_plan(scene["game_plan"]).allows_group_gameplay():
                return "这局是单人模式，角色设定和剧情都在游戏群里。回到游戏群问我“我是谁”就能查看。"
            return self._role_reply(scene, single_player=False)

        display_name = self._display_name(open_id)
        name_text = (
            f"你在飞书里的名字是“{display_name}”。"
            if display_name
            else "我暂时没拿到你的飞书显示名称。"
        )
        draft = self.store.active_world_draft(open_id)
        if draft is not None:
            theme = draft["brief_json"].get("theme")
            suffix = f"《{theme}》" if theme else "一个新世界"
            return name_text + f"你正在创建{suffix}，游戏角色会在开局时分配。"
        return name_text + "你现在还没有游戏角色，开局后我会单独告诉你。"

    @staticmethod
    def _role_reply(scene: dict, *, single_player: bool) -> str:
        plan = scene["game_plan"]
        role = next(
            role for role in plan["roles"] if role["id"] == scene["role_id"]
        )
        if single_player:
            return (
                f"你是《{scene['title']}》里的{role['name']}。\n\n"
                f"你的身份：{role['public_identity']}\n"
                f"你知道的事：{role['secret']}\n"
                f"这一局要做的事：{role['goal']}"
            )
        return (
            f"你是《{scene['title']}》里的{role['name']}。\n\n"
            f"大家知道的：{role['public_identity']}\n"
            f"只有你知道：{role['secret']}\n"
            f"这一局要做的事：{role['goal']}"
        )

    def _display_name(self, open_id: str) -> str | None:
        try:
            return self.gateway.get_user_display_name(open_id)
        except Exception as exc:
            LOGGER.warning("读取飞书显示名称失败：%s", exc)
            return None
