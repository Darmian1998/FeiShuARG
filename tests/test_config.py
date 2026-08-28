from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from src.config import ConfigError, Settings

class SettingsTests(unittest.TestCase):
    def test_loads_environment(self) -> None:
        values = {
            "FEISHU_APP_ID": "cli_test",
            "FEISHU_APP_SECRET": "secret_test",
            "MYSQL_HOST": "localhost",
            "MYSQL_PORT": "3306",
            "MYSQL_USER": "test",
            "MYSQL_PASSWORD": "test",
            "MYSQL_DATABASE": "feishuarg_test",
            "MYSQL_SSL": "false",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = Settings.load(Path("does-not-exist"))
        self.assertEqual(settings.app_id, "cli_test")
        self.assertEqual(settings.app_secret, "secret_test")
        self.assertEqual(settings.mysql_database, "feishuarg_test")
        self.assertFalse(settings.mysql_ssl)
        self.assertEqual(settings.db_provider, "sqlite")
        self.assertEqual(settings.sqlite_path, "data/feishuarg.db")
        self.assertTrue(settings.image_enabled)
        self.assertTrue(settings.llm_enabled)
        self.assertEqual(settings.llm_model, "doubao-seed-2-1-pro-260628")
        self.assertEqual(
            settings.llm_intent_model, "doubao-seed-2-0-mini-260428"
        )
        self.assertEqual(
            settings.llm_social_model, "doubao-seed-2-0-mini-260428"
        )
        self.assertEqual(settings.social_reply_mode, "model")
        self.assertEqual(settings.llm_compile_timeout_seconds, 180)
        self.assertEqual(settings.llm_compile_max_retries, 0)
        self.assertEqual(settings.world_creation_token_soft_budget, 6000)
        self.assertEqual(settings.llm_compile_max_output_tokens, 8192)
        self.assertEqual(settings.llm_compile_schema_retries, 1)
        self.assertEqual(settings.llm_discovery_timeout_seconds, 60)
        self.assertEqual(settings.world_input_token_soft_budget, 6000)
        self.assertEqual(settings.world_input_model_context_tokens, 256000)
        self.assertEqual(settings.world_input_context_reserve_tokens, 32000)
        self.assertEqual(settings.tts_provider, "mimo")
        self.assertFalse(settings.tts_enabled)
        self.assertEqual(settings.tts_api_base, "https://api.xiaomimimo.com/v1")
        self.assertEqual(settings.tts_model, "mimo-v2.5-tts")
        self.assertEqual(settings.tts_speed, 1.25)
        self.assertFalse(settings.ark_web_search_enabled)
        self.assertFalse(settings.ark_web_search_required_for_existing_works)
        self.assertEqual(settings.ark_web_search_max_sources, 3)
        self.assertEqual(settings.ark_web_search_max_retries, 2)
        self.assertEqual(
            settings.ark_web_search_model,
            "doubao-seed-2-1-pro-260628",
        )
        self.assertEqual(settings.ark_web_search_max_tool_calls, 2)
        self.assertFalse(settings.ark_image_generation_enabled)
        self.assertEqual(
            settings.ark_image_model, "doubao-seedream-5-0-lite-260128"
        )
        self.assertEqual(settings.ark_image_size, "2K")
        self.assertEqual(settings.ark_image_timeout_seconds, 180)
        self.assertFalse(settings.ark_image_watermark)
        self.assertEqual(settings.resource_compile_max_workers, 6)

    def test_rejects_missing_credentials(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ConfigError):
                Settings.load(Path("does-not-exist"))

    def test_accepts_lite_seedream_when_dynamic_images_are_enabled(self) -> None:
        values = {
            "FEISHU_APP_ID": "cli_test",
            "FEISHU_APP_SECRET": "secret_test",
            "ARK_IMAGE_GENERATION_ENABLED": "true",
            "ARK_IMAGE_MODEL": "doubao-seedream-5-0-lite-260128",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = Settings.load(Path("does-not-exist"))
        self.assertEqual(
            settings.ark_image_model,
            "doubao-seedream-5-0-lite-260128",
        )

    def test_loads_generic_tts_configuration_for_mimo_channel(self) -> None:
        values = {
            "FEISHU_APP_ID": "cli_test",
            "FEISHU_APP_SECRET": "secret_test",
            "TTS_PROVIDER": "mimo",
            "TTS_ENABLED": "true",
            "TTS_API_KEY": "tts-key",
            "TTS_API_BASE": "https://api.xiaomimimo.com/v1",
            "TTS_MODEL": "mimo-v2.5-tts",
            "TTS_SPEED": "1.1",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = Settings.load(Path("does-not-exist"))

        self.assertEqual(settings.tts_provider, "mimo")
        self.assertTrue(settings.tts_enabled)
        self.assertEqual(settings.tts_api_key, "tts-key")
        self.assertEqual(settings.tts_model, "mimo-v2.5-tts")
        self.assertEqual(settings.tts_speed, 1.1)

    def test_rejects_unknown_enabled_tts_provider(self) -> None:
        values = {
            "FEISHU_APP_ID": "cli_test",
            "FEISHU_APP_SECRET": "secret_test",
            "TTS_PROVIDER": "unknown",
            "TTS_ENABLED": "true",
            "TTS_API_KEY": "tts-key",
        }
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaisesRegex(ConfigError, "TTS_PROVIDER"):
                Settings.load(Path("does-not-exist"))

    def test_mysql_provider_still_requires_mysql_credentials(self) -> None:
        values = {
            "FEISHU_APP_ID": "cli_test",
            "FEISHU_APP_SECRET": "secret_test",
            "DB_PROVIDER": "mysql",
        }
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaises(ConfigError):
                Settings.load(Path("does-not-exist"))


if __name__ == "__main__":
    unittest.main()
