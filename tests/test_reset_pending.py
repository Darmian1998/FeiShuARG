import unittest
from types import SimpleNamespace

from src.application.reset_flow import ResetFlowContext, ResetScope
from src.application.reset_pending import (
    RESET_CONFIRMATION_INTERACTION,
    create_reset_confirmation,
    load_reset_confirmation,
    parse_reset_confirmation_reply,
    restore_previous_interaction,
)


class FakeStore:
    def __init__(self) -> None:
        self.pending = {
            "interaction_type": "free_description_input",
            "payload_json": {"collection_id": "c1", "state": "collecting"},
        }

    def pending_interaction(self, app_id, open_id):
        return self.pending

    def set_pending_interaction(
        self,
        app_id,
        open_id,
        interaction_type,
        payload=None,
    ):
        self.pending = {
            "interaction_type": interaction_type,
            "payload_json": payload or {},
        }

    def clear_pending_interaction(self, app_id, open_id):
        self.pending = None


class ResetPendingTests(unittest.TestCase):
    def test_confirmation_temporarily_wraps_and_restores_previous_pending(self) -> None:
        store = FakeStore()
        settings = SimpleNamespace(app_id="app")
        context = ResetFlowContext(
            open_id="ou_test",
            pending_type="free_description_input",
            collection_id="c1",
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="creative",
            session_id=None,
            session_title=None,
            session_owner_open_id=None,
            session_player_count=None,
            is_session_owner=False,
            is_admin=False,
        )

        created = create_reset_confirmation(
            settings,
            store,
            "ou_test",
            context,
            ResetScope.DRAFT,
        )
        loaded = load_reset_confirmation(store.pending)

        self.assertEqual(store.pending["interaction_type"], RESET_CONFIRMATION_INTERACTION)
        self.assertEqual(loaded.confirmation_id, created.confirmation_id)
        self.assertEqual(loaded.scope, ResetScope.DRAFT)
        self.assertEqual(
            loaded.previous_interaction["interaction_type"],
            "free_description_input",
        )

        restore_previous_interaction(settings, store, "ou_test", loaded)

        self.assertEqual(store.pending["interaction_type"], "free_description_input")
        self.assertEqual(store.pending["payload_json"]["collection_id"], "c1")

    def test_replacing_confirmation_keeps_original_editor_pending(self) -> None:
        store = FakeStore()
        settings = SimpleNamespace(app_id="app")
        context = ResetFlowContext(
            open_id="ou_test",
            pending_type="free_description_input",
            collection_id="c1",
            draft_id="d1",
            draft_mode="free_description",
            draft_stage="creative",
            session_id=None,
            session_title=None,
            session_owner_open_id=None,
            session_player_count=None,
            is_session_owner=False,
            is_admin=False,
        )

        create_reset_confirmation(
            settings, store, "ou_test", context, ResetScope.STORY
        )
        replaced = create_reset_confirmation(
            settings, store, "ou_test", context, ResetScope.DRAFT
        )

        self.assertEqual(
            replaced.previous_interaction["interaction_type"],
            "free_description_input",
        )
        restore_previous_interaction(settings, store, "ou_test", replaced)
        self.assertEqual(store.pending["interaction_type"], "free_description_input")

    def test_text_confirmation_only_accepts_short_contextual_replies(self) -> None:
        for message in ("确认重置", "确认执行", "好的", "重置吧"):
            with self.subTest(message=message):
                self.assertEqual(parse_reset_confirmation_reply(message), "confirm")
        for message in ("取消", "不重置", "继续编辑", "算了"):
            with self.subTest(message=message):
                self.assertEqual(parse_reset_confirmation_reply(message), "cancel")
        self.assertIsNone(parse_reset_confirmation_reply("我想玩单人的魔兽世界"))


if __name__ == "__main__":
    unittest.main()
