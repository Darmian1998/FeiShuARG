import unittest

from src.application.turn_guard import InFlightTurnGuard


class InFlightTurnGuardTests(unittest.TestCase):
    def test_only_one_turn_per_player_can_be_active(self) -> None:
        guard = InFlightTurnGuard()

        self.assertTrue(guard.try_begin("ou_a"))
        self.assertFalse(guard.try_begin("ou_a"))
        self.assertTrue(guard.try_begin("ou_b"))
        self.assertTrue(guard.is_active("ou_a"))

        guard.finish("ou_a")

        self.assertTrue(guard.try_begin("ou_a"))


if __name__ == "__main__":
    unittest.main()
