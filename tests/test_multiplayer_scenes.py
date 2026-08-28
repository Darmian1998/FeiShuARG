import unittest

from src.multiplayer_scenes import (
    MULTIPLAYER_SCENE_TEMPLATES,
    plan_scene_memberships,
)


PLAYERS = ["ou_1", "ou_2", "ou_3", "ou_4"]


class MultiplayerSceneTests(unittest.TestCase):
    def test_catalog_contains_three_event_driven_scene_templates(self):
        self.assertEqual(len(MULTIPLAYER_SCENE_TEMPLATES), 3)
        for template in MULTIPLAYER_SCENE_TEMPLATES.values():
            self.assertTrue(template.trigger_event)
            self.assertTrue(template.close_events)
            self.assertEqual(template.cleanup_action, "delete_chat")

    def test_selected_pair_is_isolated(self):
        plan = plan_scene_memberships(
            "temporary_isolation_room",
            PLAYERS,
            selected_open_ids=["ou_2", "ou_4"],
        )
        self.assertEqual(plan.groups, [["ou_2", "ou_4"]])

    def test_two_player_session_can_use_pair_scene(self):
        two_players = ["ou_1", "ou_2"]
        plan = plan_scene_memberships(
            "temporary_isolation_room",
            two_players,
            selected_open_ids=two_players,
        )
        self.assertEqual(plan.groups, [two_players])

    def test_parallel_search_balances_players(self):
        plan = plan_scene_memberships("parallel_investigation_rooms", PLAYERS)
        self.assertEqual(plan.groups, [["ou_1", "ou_3"], ["ou_2", "ou_4"]])

    def test_scene_rejects_cross_session_member(self):
        with self.assertRaisesRegex(ValueError, "当前 Session"):
            plan_scene_memberships(
                "faction_secret_room",
                PLAYERS,
                selected_open_ids=["ou_1", "ou_other"],
            )


if __name__ == "__main__":
    unittest.main()
