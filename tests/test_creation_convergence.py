import unittest

from src.application.creation_convergence import assess_creation_convergence


class CreationConvergenceTests(unittest.TestCase):
    def test_ready_requires_model_and_code_gate(self) -> None:
        ready = assess_creation_convergence(
            brief={},
            missing=[],
            content_status="ready",
            ready_to_preview=True,
            changed_fields=["theme", "hook"],
            conversation_progress="good",
        )
        model_only = assess_creation_convergence(
            brief={},
            missing=["hook"],
            content_status="ready",
            ready_to_preview=True,
            changed_fields=["theme"],
            conversation_progress="good",
        )

        self.assertTrue(ready.can_generate)
        self.assertEqual(model_only.status, "close")
        self.assertFalse(model_only.can_generate)

    def test_multiple_missing_points_are_far_instead_of_a_questionnaire(self) -> None:
        result = assess_creation_convergence(
            brief={},
            missing=["hook", "player_identity", "player_goal"],
            content_status="needs_clarification",
            ready_to_preview=False,
            changed_fields=["theme"],
            conversation_progress="good",
        )

        self.assertEqual(result.status, "far")

    def test_two_non_progress_turns_force_convergence_checkpoint(self) -> None:
        first = assess_creation_convergence(
            brief={},
            missing=["hook", "player_identity"],
            content_status="needs_clarification",
            ready_to_preview=False,
            changed_fields=[],
            conversation_progress="low",
        )
        second = assess_creation_convergence(
            brief={"_creation_convergence": first.to_internal_state()},
            missing=["hook", "player_identity"],
            content_status="needs_clarification",
            ready_to_preview=False,
            changed_fields=[],
            conversation_progress="low",
        )

        self.assertEqual(first.no_progress_count, 1)
        self.assertEqual(second.status, "divergent")
        self.assertEqual(second.no_progress_count, 2)

    def test_missing_items_growing_counts_as_negative_progress(self) -> None:
        result = assess_creation_convergence(
            brief={
                "_creation_convergence": {
                    "missing_count": 1,
                    "no_progress_count": 1,
                }
            },
            missing=["hook", "player_goal"],
            content_status="needs_clarification",
            ready_to_preview=False,
            changed_fields=["theme"],
            conversation_progress="good",
        )

        self.assertEqual(result.status, "divergent")


if __name__ == "__main__":
    unittest.main()
