import unittest

from src.narrative import LLM_NARRATIVE_SYSTEM_PROMPT


class NarrativeStyleTests(unittest.TestCase):
    def test_prompt_enforces_chat_style_and_state_boundary(self) -> None:
        self.assertIn("像在群里和熟人说话", LLM_NARRATIVE_SYSTEM_PROMPT)
        self.assertIn("不能修改阶段", LLM_NARRATIVE_SYSTEM_PROMPT)
        self.assertIn("0～2 个", LLM_NARRATIVE_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
