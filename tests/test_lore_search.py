import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.providers.lore_search import (
    LoreSearchAccountLimitError,
    LoreSearchNotActivatedError,
    LoreSearchRateLimitedError,
    VolcengineLoreSearchProvider,
    looks_like_existing_work_reference,
)


class LoreSearchTests(unittest.TestCase):
    def test_successful_search_logs_model_query_attempt_sources_and_tokens(self) -> None:
        response = Mock(status_code=200)
        response.json.return_value = {
            "id": "resp_search_1",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "text": "已经核对相关设定。",
                            "annotations": [{"url": "https://example.com/source"}],
                        }
                    ],
                }
            ],
            "usage": {"total_tokens": 88},
        }
        settings = SimpleNamespace(
            ark_web_search_enabled=True,
            ark_web_search_max_retries=0,
            ark_web_search_max_tool_calls=2,
            ark_web_search_model="doubao-pro-search",
            ark_web_search_max_sources=3,
            llm_api_key="test-key",
            llm_base_url="https://ark.example/api/v3",
            llm_model="fallback-model",
        )

        with patch("src.providers.lore_search.httpx.post", return_value=response):
            with self.assertLogs("src.providers.lore_search", level="INFO") as logs:
                result = VolcengineLoreSearchProvider(settings).search(
                    "斗破苍穹 萧炎退婚时间线"
                )

        combined = "\n".join(logs.output)
        self.assertEqual(result.total_tokens, 88)
        self.assertIn("web_search.request_start", combined)
        self.assertIn("doubao-pro-search", combined)
        self.assertIn("斗破苍穹", combined)
        self.assertIn("web_search.request_attempt", combined)
        self.assertIn("web_search.request_complete", combined)
        self.assertIn("sources=1", combined)
        self.assertIn("tokens=88", combined)

    def test_detects_explicit_existing_work_reference(self) -> None:
        self.assertTrue(looks_like_existing_work_reference("我想玩斗罗大陆里的角色"))
        self.assertTrue(looks_like_existing_work_reference("我想玩斗罗大陆的角色"))
        self.assertTrue(looks_like_existing_work_reference("基于《三体》的世界观"))
        self.assertTrue(
            looks_like_existing_work_reference("我想玩一个魔兽时间主题的单人游戏")
        )
        self.assertFalse(looks_like_existing_work_reference("没有太阳的原创城市"))
        self.assertFalse(
            looks_like_existing_work_reference("我想玩一个原创赛博城市主题的游戏")
        )

    def test_parses_compact_summary_and_unique_sources(self) -> None:
        provider = VolcengineLoreSearchProvider(
            SimpleNamespace(ark_web_search_max_sources=2)
        )
        result = provider.parse_response(
            "斗罗大陆角色",
            {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "text": "唐三和小舞是重要角色。",
                                "annotations": [
                                    {"url": "https://example.com/a"},
                                    {"url": "https://example.com/a"},
                                    {"url_citation": {"url": "https://example.com/b"}},
                                ],
                            }
                        ],
                    }
                ],
                "usage": {"total_tokens": 123},
            },
        )
        self.assertIn("唐三", result.summary)
        self.assertEqual(
            result.sources,
            ["https://example.com/a", "https://example.com/b"],
        )
        self.assertEqual(result.total_tokens, 123)

    def test_rejects_uncited_search_summary(self) -> None:
        provider = VolcengineLoreSearchProvider(
            SimpleNamespace(ark_web_search_max_sources=2)
        )

        with self.assertRaisesRegex(RuntimeError, "来源链接"):
            provider.parse_response(
                "斗罗大陆设定",
                {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"text": "没有来源的模型摘要"}],
                        }
                    ]
                },
            )

    def test_tool_not_open_is_reported_as_activation_error(self) -> None:
        response = Mock(status_code=404)
        response.json.return_value = {
            "error": {"code": "ToolNotOpen", "message": "not activated"}
        }
        settings = SimpleNamespace(
            ark_web_search_enabled=True,
            llm_api_key="test-key",
            llm_base_url="https://ark.example/api/v3",
            llm_model="test-model",
            ark_web_search_max_sources=3,
        )

        with patch("src.providers.lore_search.httpx.post", return_value=response):
            with self.assertRaisesRegex(
                LoreSearchNotActivatedError,
                "尚未开通",
            ):
                VolcengineLoreSearchProvider(settings).search("作品设定")

    def test_rate_limit_retries_then_returns_distinct_error(self) -> None:
        responses = []
        for _ in range(3):
            response = Mock(status_code=429)
            response.headers = {}
            responses.append(response)
        settings = SimpleNamespace(
            ark_web_search_enabled=True,
            ark_web_search_max_retries=2,
            llm_api_key="test-key",
            llm_base_url="https://ark.example/api/v3",
            llm_model="test-model",
            ark_web_search_max_sources=3,
        )

        with patch("src.providers.lore_search.httpx.post", side_effect=responses) as post:
            with patch("src.providers.lore_search.time.sleep") as sleep:
                with self.assertRaisesRegex(
                    LoreSearchRateLimitedError,
                    "稍后重试",
                ):
                    VolcengineLoreSearchProvider(settings).search("作品设定")

        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(post.call_args.kwargs["json"]["max_tool_calls"], 2)

    def test_account_inference_limit_does_not_retry(self) -> None:
        response = Mock(status_code=429)
        response.headers = {}
        response.json.return_value = {
            "error": {"code": "SetLimitExceeded", "message": "safe mode limit"}
        }
        settings = SimpleNamespace(
            ark_web_search_enabled=True,
            ark_web_search_max_retries=2,
            llm_api_key="test-key",
            llm_base_url="https://ark.example/api/v3",
            llm_model="test-model",
            ark_web_search_max_sources=3,
        )

        with patch("src.providers.lore_search.httpx.post", return_value=response) as post:
            with self.assertRaisesRegex(
                LoreSearchAccountLimitError,
                "账户推理额度",
            ):
                VolcengineLoreSearchProvider(settings).search("作品设定")

        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
