from __future__ import annotations


class ChannelPolicy:
    """Hard delivery boundary; routing intent cannot override the source channel."""

    @staticmethod
    def is_private(chat_type: str) -> bool:
        return chat_type == "p2p"

    @staticmethod
    def public_group_reply() -> str:
        return (
            "这里是本局的公共剧情频道。需要继续游戏时，请回到机器人私聊；"
            "只有已经公开的剧情结果会回到群里。"
        )

    @staticmethod
    def finished_group_reply(title: str) -> str:
        return (
            f"《{title}》已经走到结局，这个群不会再接收新的调查或选择。"
            "想体验另一种结局或新的世界，请回到机器人私聊开始新一局。"
        )
