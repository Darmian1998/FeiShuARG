import unittest
from types import SimpleNamespace

from src.application.capabilities import CapabilityService


class FakeCapabilityStore:
    def __init__(self, *, role="user", phase="lobby", organizer=False):
        self.role = role
        self.phase = phase
        self.organizer = organizer

    def system_role(self, app_id, open_id):
        return self.role

    def active_world_draft(self, open_id):
        return {"draft_id": "d1"} if self.phase == "creating" else None

    def pending_interaction(self, app_id, open_id):
        if self.phase == "selecting_template":
            return {"interaction_type": "template_selection"}
        if self.phase == "describing_world":
            return {"interaction_type": "free_description_input"}
        return None

    def private_scene_context(self, open_id):
        if self.phase != "playing":
            return None
        return {"session_id": "s1", "title": "回声号"}

    def latest_running_session(self, open_id):
        return {"session_id": "s1"} if self.organizer else None

    def system_status_summary(self):
        return {
            "active_sessions": 1,
            "active_drafts": 2,
            "failed_messages": 0,
            "failed_resources": 1,
        }


SETTINGS = SimpleNamespace(app_id="cli_test")


class CapabilityTests(unittest.TestCase):
    def test_regular_lobby_help_hides_debug_commands(self):
        text = CapabilityService(
            SETTINGS, FakeCapabilityStore()
        ).help_text("ou_test")
        self.assertIn("模板创建", text)
        self.assertNotIn("AI测试", text)
        self.assertNotIn("管理员菜单", text)

    def test_admin_gets_compact_admin_entry(self):
        service = CapabilityService(
            SETTINGS, FakeCapabilityStore(role="admin")
        )
        self.assertIn("管理员菜单", service.help_text("ou_test"))
        menu = service.admin_menu_text("ou_test")
        self.assertIn("系统状态", menu)
        self.assertIn("AI测试", menu)

    def test_help_changes_during_world_creation(self):
        text = CapabilityService(
            SETTINGS, FakeCapabilityStore(phase="creating")
        ).help_text("ou_test")
        self.assertIn("查看当前草稿", text)
        self.assertNotIn("模板创建", text)

    def test_organizer_help_keeps_player_identity_without_admin_operation(self):
        text = CapabilityService(
            SETTINGS, FakeCapabilityStore(phase="playing", organizer=True)
        ).help_text("ou_test")
        self.assertIn("回声号", text)
        self.assertIn("本局发起人", text)
        self.assertIn("作为玩家参与", text)
        self.assertIn("游戏主持由 AI 负责", text)
        self.assertNotIn("重置状态", text)

    def test_public_help_projection_hides_admin_entry(self):
        service = CapabilityService(
            SETTINGS, FakeCapabilityStore(role="admin")
        )
        text = service.help_text("ou_test", include_admin_tools=False)
        self.assertNotIn("管理员菜单", text)

    def test_non_admin_cannot_view_system_status(self):
        service = CapabilityService(SETTINGS, FakeCapabilityStore())
        self.assertIn("只对系统管理员", service.system_status_text("ou_test"))


if __name__ == "__main__":
    unittest.main()
