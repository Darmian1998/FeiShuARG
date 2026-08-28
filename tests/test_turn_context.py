import unittest

from src.application.turn_context import TurnContext


class TurnContextTests(unittest.TestCase):
    def test_finished_session_routes_new_private_messages_to_lobby(self) -> None:
        context = TurnContext(
            open_id="ou_test",
            active_draft=None,
            ready_draft=None,
            pending=None,
            private_scene=None,
            lifecycle_session={
                "session_id": "finished_session",
                "session_status": "finished",
            },
        )

        self.assertTrue(context.has_lifecycle_session)
        self.assertFalse(context.has_active_game_session)
        self.assertEqual(context.fallback_phase, "lobby")

    def test_running_session_stays_in_playing_phase(self) -> None:
        context = TurnContext(
            open_id="ou_test",
            active_draft=None,
            ready_draft=None,
            pending=None,
            private_scene={"session_id": "running_session"},
            lifecycle_session={
                "session_id": "running_session",
                "session_status": "running",
            },
        )

        self.assertTrue(context.has_active_game_session)
        self.assertEqual(context.fallback_phase, "playing")


if __name__ == "__main__":
    unittest.main()
