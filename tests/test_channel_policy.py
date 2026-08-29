import unittest
from pathlib import Path

from src.application.channel_policy import ChannelPolicy


ROOT = Path(__file__).resolve().parents[1]


class ChannelPolicyTests(unittest.TestCase):
    def test_only_p2p_is_a_private_operation_channel(self) -> None:
        self.assertTrue(ChannelPolicy.is_private("p2p"))
        self.assertFalse(ChannelPolicy.is_private("group"))
        self.assertFalse(ChannelPolicy.is_private("topic_group"))

    def test_group_boundary_reply_contains_no_admin_instruction(self) -> None:
        reply = ChannelPolicy.public_group_reply()
        self.assertIn("公共剧情频道", reply)
        self.assertNotIn("系统管理员", reply)
        self.assertNotIn("重置状态", reply)
        self.assertNotIn("管理员菜单", reply)

    def test_finished_group_reply_closes_play_without_admin_instructions(self) -> None:
        reply = ChannelPolicy.finished_group_reply("深海失落档案")
        self.assertIn("已经走到结局", reply)
        self.assertIn("不会再接收新的调查或选择", reply)
        self.assertIn("机器人私聊", reply)
        self.assertNotIn("重置", reply)
        self.assertNotIn("管理员", reply)

    def test_group_guard_runs_before_lifecycle_and_creation_routing(self) -> None:
        source = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        guard = source.index("if not is_private_chat:")
        lifecycle = source.index("parse_lifecycle_request(text)", guard)
        template = source.index("is_template_catalog_query(text)", guard)
        self.assertLess(guard, lifecycle)
        self.assertLess(guard, template)

    def test_pending_template_choice_runs_before_global_template_entry(self) -> None:
        source = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        pending_choice = source.index(
            'pending["interaction_type"] == "template_selection"'
        )
        global_entry = source.index("template_entry = (", pending_choice)

        self.assertLess(pending_choice, global_entry)


if __name__ == "__main__":
    unittest.main()
