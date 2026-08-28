import unittest

from src.application.routing_context import (
    clear_routing_context,
    load_routing_context,
    remember_routing_context,
)


class FakeStore:
    def __init__(self):
        self.pending = None

    def pending_interaction(self, app_id, open_id):
        return self.pending

    def set_pending_interaction(
        self, app_id, open_id, interaction_type, payload=None
    ):
        self.pending = {
            "interaction_type": interaction_type,
            "payload_json": payload or {},
        }

    def clear_pending_interaction(self, app_id, open_id):
        self.pending = None


class RoutingContextTests(unittest.TestCase):
    def test_external_turn_is_isolated_then_promoted_after_reclassification(self):
        store = FakeStore()
        remember_routing_context(
            store,
            app_id="cli_test",
            open_id="ou_test",
            phase="creation:creative",
            domain_key="d1",
            intent="external",
            user_message="帮我回复邮件",
            assistant_reply="我不能处理现实邮件。",
        )

        routing = load_routing_context(
            store,
            app_id="cli_test",
            open_id="ou_test",
            phase="creation:creative",
            domain_key="d1",
        )

        self.assertIsNotNone(routing)
        self.assertTrue(routing.should_promote("我是说游戏里的"))
        self.assertFalse(routing.should_promote("调查下一条线索"))
        self.assertIn("帮我回复邮件", routing.promote("我是说游戏里的"))
        self.assertIn("我是说游戏里的", routing.promote("我是说游戏里的"))
        clear_routing_context(store, app_id="cli_test", open_id="ou_test")
        self.assertIsNone(store.pending)

    def test_routing_context_never_overwrites_an_active_product_interaction(self):
        store = FakeStore()
        store.pending = {
            "interaction_type": "template_selection",
            "payload_json": {},
        }

        saved = remember_routing_context(
            store,
            app_id="cli_test",
            open_id="ou_test",
            phase="lobby",
            domain_key="lobby",
            intent="external",
            user_message="帮我写邮件",
            assistant_reply="不处理外部任务。",
        )

        self.assertFalse(saved)
        self.assertEqual(store.pending["interaction_type"], "template_selection")

    def test_social_bridge_is_never_promoted_into_domain_context(self):
        store = FakeStore()
        remember_routing_context(
            store,
            app_id="cli_test",
            open_id="ou_test",
            phase="creation:creative",
            domain_key="d1",
            intent="social_bridge",
            user_message="今天工作好累",
            assistant_reply="听起来今天不太轻松。",
        )

        routing = load_routing_context(
            store,
            app_id="cli_test",
            open_id="ou_test",
            phase="creation:creative",
            domain_key="d1",
        )

        self.assertEqual(routing.promotion_policy, "never")
        self.assertFalse(routing.should_promote("我想让游戏里的角色也很累"))


if __name__ == "__main__":
    unittest.main()
