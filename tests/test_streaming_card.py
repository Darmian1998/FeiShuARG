import unittest

from src.feishu import FeishuGateway


class StreamingCardTests(unittest.TestCase):
    def test_streaming_card_is_minimal_and_has_cursor(self) -> None:
        card = FeishuGateway._build_progress_card("正在生成", streaming=True)
        self.assertEqual(len(card["elements"]), 1)
        self.assertEqual(card["elements"][0]["tag"], "markdown")
        self.assertTrue(card["elements"][0]["content"].endswith("▌"))

    def test_final_card_removes_cursor(self) -> None:
        card = FeishuGateway._build_progress_card("生成完成", streaming=False)
        self.assertEqual(card["elements"][0]["content"], "生成完成")


if __name__ == "__main__":
    unittest.main()
