import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from src.model_errors import is_model_usage_limit_error
from src.providers.llm import (
    LLMConfigurationError,
    count_volcengine_tokens,
    create_chat_model,
)


class LLMProviderTests(unittest.TestCase):
    @staticmethod
    def _model_settings() -> SimpleNamespace:
        return SimpleNamespace(
            llm_enabled=True,
            llm_provider="volcengine",
            llm_api_key="secret",
            llm_base_url="https://ark.example/api/v3",
            llm_model="doubao-seed-2-0-lite-260428",
            llm_timeout_seconds=20,
            llm_max_retries=2,
            llm_max_output_tokens=240,
        )

    def test_chat_model_explicitly_pins_chat_completions(self) -> None:
        with patch("src.providers.llm.ChatOpenAI") as chat_openai:
            create_chat_model(
                self._model_settings(),
                temperature=0,
                api_mode="chat_completions",
            )

        self.assertFalse(chat_openai.call_args.kwargs["use_responses_api"])

    def test_chat_model_can_route_to_volcengine_responses_api(self) -> None:
        with patch("src.providers.llm.ChatOpenAI") as chat_openai:
            create_chat_model(
                self._model_settings(),
                temperature=0.2,
                api_mode="responses",
                max_output_tokens=4096,
            )

        kwargs = chat_openai.call_args.kwargs
        self.assertTrue(kwargs["use_responses_api"])
        self.assertEqual(kwargs["max_completion_tokens"], 4096)
        self.assertEqual(kwargs["base_url"], "https://ark.example/api/v3")

    def test_chat_model_rejects_unknown_api_mode(self) -> None:
        with self.assertRaises(LLMConfigurationError):
            create_chat_model(
                self._model_settings(),
                temperature=0,
                api_mode="unknown",  # type: ignore[arg-type]
            )

    def test_tokenization_uses_current_model_and_sums_complete_request(self) -> None:
        settings = SimpleNamespace(
            llm_enabled=True,
            llm_provider="volcengine",
            llm_api_key="secret",
            llm_base_url="https://ark.example/api/v3",
            llm_model="doubao-seed-2-0-lite-260428",
            llm_timeout_seconds=20,
            llm_max_retries=2,
        )
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "data": [
                {"total_tokens": 120},
                {"total_tokens": 340},
                {"total_tokens": 560},
            ]
        }

        with patch("src.providers.llm.httpx.post", return_value=response) as post:
            result = count_volcengine_tokens(
                settings,
                ["system", "schema", "payload"],
            )

        self.assertEqual(result.total_tokens, 1020)
        self.assertEqual(result.per_text_tokens, (120, 340, 560))
        kwargs = post.call_args.kwargs
        self.assertEqual(
            kwargs["json"]["model"],
            "doubao-seed-2-0-lite-260428",
        )
        self.assertEqual(kwargs["json"]["text"], ["system", "schema", "payload"])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret")

    def test_tokenization_preserves_usage_limit_response_in_exception_chain(self) -> None:
        settings = self._model_settings()
        request = httpx.Request(
            "POST", "https://ark.example/api/v3/tokenization"
        )
        response = httpx.Response(
            429,
            json={"error": {"code": "SetLimitExceeded"}},
            request=request,
        )

        with patch("src.providers.llm.httpx.post", return_value=response):
            with self.assertRaises(LLMConfigurationError) as raised:
                count_volcengine_tokens(settings, ["payload"])

        self.assertTrue(is_model_usage_limit_error(raised.exception))


if __name__ == "__main__":
    unittest.main()
