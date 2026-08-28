import json
import unittest
from types import SimpleNamespace

from pydantic import ValidationError

from src.agents.template_selection_agent import (
    TemplateSelectionAgent,
    TemplateSelectionResult,
)


class FakeStructuredModel:
    def __init__(self, result):
        self.result = result
        self.messages = None

    def invoke(self, messages):
        self.messages = messages
        return {
            "parsed": self.result,
            "parsing_error": None,
            "raw": SimpleNamespace(
                usage_metadata={
                    "input_tokens": 40,
                    "output_tokens": 10,
                    "total_tokens": 50,
                }
            ),
        }


class FakePlainModel:
    def __init__(self, text):
        self.text = text
        self.messages = None

    def invoke(self, messages):
        self.messages = messages
        return SimpleNamespace(
            content=self.text,
            usage_metadata={
                "input_tokens": 30,
                "output_tokens": 5,
                "total_tokens": 35,
            },
        )


class TemplateSelectionAgentTests(unittest.TestCase):
    def test_returns_structured_candidate_selection(self):
        model = FakeStructuredModel(
            TemplateSelectionResult(
                action="select",
                preset_id="time_museum",
                confidence=0.95,
            )
        )
        agent = TemplateSelectionAgent(
            SimpleNamespace(),
            structured_model=model,
        )
        candidates = [
            {
                "preset_id": "time_museum",
                "sort_order": 4,
                "name": "时间博物馆闭馆后",
                "mood": "时间奇想与历史谜题",
            }
        ]

        response = agent.classify(
            user_message="我想玩那个和时间有关的",
            candidates=candidates,
        )

        payload = json.loads(model.messages[1].content)
        self.assertEqual(payload["candidates"], candidates)
        self.assertEqual(response.result.preset_id, "time_museum")
        self.assertEqual(response.usage.total_tokens, 50)

    def test_select_requires_preset_id(self):
        with self.assertRaises(ValidationError):
            TemplateSelectionResult(
                action="select",
                preset_id=None,
                confidence=0.9,
            )

    def test_non_select_cannot_smuggle_preset_id(self):
        with self.assertRaises(ValidationError):
            TemplateSelectionResult(
                action="unclear",
                preset_id="time_museum",
                confidence=0.4,
            )

    def test_plain_protocol_selects_only_an_allowed_candidate(self):
        selected = TemplateSelectionAgent._parse_output(
            "SELECT|time_museum|0.96",
            allowed_preset_ids={"time_museum"},
        )
        invented = TemplateSelectionAgent._parse_output(
            "SELECT|invented_world|0.99",
            allowed_preset_ids={"time_museum"},
        )
        unclear = TemplateSelectionAgent._parse_output(
            "UNCLEAR||0.72",
            allowed_preset_ids={"time_museum"},
        )

        self.assertEqual(selected.preset_id, "time_museum")
        self.assertEqual(invented.action, "unclear")
        self.assertIsNone(invented.preset_id)
        self.assertEqual(unclear.action, "unclear")
        self.assertIsNone(unclear.preset_id)


if __name__ == "__main__":
    unittest.main()
