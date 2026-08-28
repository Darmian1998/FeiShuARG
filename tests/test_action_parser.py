import unittest

from src.agents.action_parser_agent import ActionCandidate, ActionParserAgent


class ActionParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.candidates = [
            ActionCandidate("investigate", "flight_log", "来自未来的航行日志"),
            ActionCandidate("choose", "return", "原坐标返航"),
            ActionCandidate("choose", "divert", "相信未来并改道"),
        ]

    def test_accepts_only_exact_candidate(self) -> None:
        proposal = ActionParserAgent._parse_output(
            "choose:divert|0.97",
            self.candidates,
        )
        self.assertEqual(proposal.action, "choose")
        self.assertEqual(proposal.target, "divert")
        self.assertEqual(proposal.confidence, 0.97)

    def test_rejects_invented_action(self) -> None:
        proposal = ActionParserAgent._parse_output(
            "delete:session|0.99",
            self.candidates,
        )
        self.assertIsNone(proposal.action)

    def test_none_is_not_an_action(self) -> None:
        proposal = ActionParserAgent._parse_output(
            "NONE|0.95",
            self.candidates,
        )
        self.assertIsNone(proposal.action)
        self.assertEqual(proposal.confidence, 0.95)


if __name__ == "__main__":
    unittest.main()
