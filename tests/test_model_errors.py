import unittest

from src.model_errors import (
    friendly_usage_limit_message,
    is_model_usage_limit_error,
)


class ModelErrorTests(unittest.TestCase):
    def test_detects_usage_limit_through_exception_chain(self) -> None:
        provider_error = RuntimeError(
            "Your account has reached the set inference limit"
        )
        wrapper = RuntimeError("request failed")
        wrapper.__cause__ = provider_error

        self.assertTrue(is_model_usage_limit_error(wrapper))

    def test_does_not_treat_transient_rate_limit_as_exhausted_quota(self) -> None:
        self.assertFalse(
            is_model_usage_limit_error(
                RuntimeError("429 RateLimitExceeded: retry later")
            )
        )

    def test_friendly_messages_hide_provider_internals(self) -> None:
        for surface in (
            "world_input",
            "world_compilation",
            "intent",
            "narrative",
            "lore_search",
            "image",
            "voice",
            "social",
        ):
            text = friendly_usage_limit_message(surface)
            self.assertNotIn("SetLimitExceeded", text)
            self.assertNotIn("QuotaExceeded", text)
            self.assertNotIn("HTTP", text)
            self.assertNotIn("429", text)


if __name__ == "__main__":
    unittest.main()
