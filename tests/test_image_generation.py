import base64
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.providers.image_generation import (
    ImageGenerationError,
    VolcengineImageGenerationProvider,
)


def settings(**overrides):
    values = {
        "ark_image_generation_enabled": True,
        "ark_image_model": "doubao-seedream-5-0-260128",
        "ark_image_size": "2K",
        "ark_image_timeout_seconds": 180,
        "ark_image_watermark": False,
        "llm_api_key": "secret",
        "llm_base_url": "https://ark.example/api/v3",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class VolcengineImageGenerationTests(unittest.TestCase):
    def test_generates_local_image_and_cleans_scoped_temp_directory(self) -> None:
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "model": "doubao-seedream-5-0-260128",
            "data": [
                {
                    "b64_json": base64.b64encode(
                        b"\x89PNG\r\n\x1a\n" + b"image-data"
                    ).decode("ascii"),
                    "size": "3136x1344",
                }
            ],
            "usage": {
                "generated_images": 1,
                "output_tokens": 100,
                "total_tokens": 100,
            },
        }

        with patch(
            "src.providers.image_generation.httpx.post",
            return_value=response,
        ) as post:
            image = VolcengineImageGenerationProvider(settings()).generate(
                "中性世界入口，无文字",
                purpose="scene",
            )

        try:
            self.assertTrue(image.path.is_file())
            self.assertEqual(image.path.suffix, ".png")
            self.assertEqual((image.width, image.height), (3136, 1344))
            self.assertEqual(image.total_tokens, 100)
            request = post.call_args.kwargs
            self.assertEqual(
                request["json"]["model"],
                "doubao-seedream-5-0-260128",
            )
            self.assertEqual(request["json"]["response_format"], "b64_json")
            self.assertFalse(request["json"]["watermark"])
            self.assertNotIn("secret", str(request["json"]))
        finally:
            temp_dir = image.temp_dir
            image.cleanup()
        self.assertFalse(temp_dir.exists())

    def test_http_error_does_not_include_prompt_or_key(self) -> None:
        response = Mock()
        response.status_code = 400
        response.headers = {"x-request-id": "req_1"}
        response.json.return_value = {
            "error": {"code": "InputTextSensitiveContentDetected"}
        }
        prompt = "不应进入错误信息的世界正文"

        with patch(
            "src.providers.image_generation.httpx.post",
            return_value=response,
        ):
            with self.assertRaises(ImageGenerationError) as raised:
                VolcengineImageGenerationProvider(settings()).generate(
                    prompt,
                    purpose="clue",
                )

        message = str(raised.exception)
        self.assertIn("InputTextSensitiveContentDetected", message)
        self.assertEqual(raised.exception.code, "InputTextSensitiveContentDetected")
        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.request_id, "req_1")
        self.assertNotIn(prompt, message)
        self.assertNotIn("secret", message)

    def test_rejects_unsupported_image_bytes(self) -> None:
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": [
                {
                    "b64_json": base64.b64encode(b"not-an-image").decode(
                        "ascii"
                    )
                }
            ]
        }

        with patch(
            "src.providers.image_generation.httpx.post",
            return_value=response,
        ):
            with self.assertRaisesRegex(ImageGenerationError, "图片格式"):
                VolcengineImageGenerationProvider(settings()).generate(
                    "测试",
                    purpose="scene",
                )


if __name__ == "__main__":
    unittest.main()
