from __future__ import annotations

import base64
import binascii
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from ..config import Settings


MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PROMPT_CHARS = 2400


class ImageGenerationError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.request_id = request_id


@dataclass(frozen=True)
class GeneratedImage:
    path: Path
    temp_dir: Path
    model: str
    width: int | None
    height: int | None
    generated_images: int
    output_tokens: int
    total_tokens: int

    def cleanup(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)


class ImageGenerationProvider(Protocol):
    def generate(self, prompt: str, *, purpose: str) -> GeneratedImage: ...


class VolcengineImageGenerationProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(self, prompt: str, *, purpose: str) -> GeneratedImage:
        if not getattr(self.settings, "ark_image_generation_enabled", False):
            raise ImageGenerationError("火山动态生图尚未开启")
        if not self.settings.llm_api_key:
            raise ImageGenerationError("缺少火山方舟 API Key")
        normalized_prompt = prompt.strip()
        if not normalized_prompt:
            raise ImageGenerationError("生图提示不能为空")
        if len(normalized_prompt) > MAX_PROMPT_CHARS:
            raise ImageGenerationError("生图提示超过安全长度")

        response = httpx.post(
            self.settings.llm_base_url.rstrip("/") + "/images/generations",
            headers={
                "Authorization": f"Bearer {self.settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.settings.ark_image_model,
                "prompt": normalized_prompt,
                "size": self.settings.ark_image_size,
                "response_format": "b64_json",
                "watermark": self.settings.ark_image_watermark,
            },
            timeout=self.settings.ark_image_timeout_seconds,
        )
        if response.status_code >= 400:
            try:
                error_payload = response.json()
            except ValueError:
                error_payload = {}
            error = error_payload.get("error") or {}
            code = error.get("code") or error_payload.get("code") or "unknown"
            request_id = response.headers.get("x-request-id", "")
            raise ImageGenerationError(
                f"火山生图失败：HTTP {response.status_code}, code={code}, "
                f"request_id={request_id or 'unknown'}",
                code=str(code),
                status_code=response.status_code,
                request_id=request_id or None,
            )

        payload = response.json()
        images = payload.get("data") or []
        if len(images) != 1 or not isinstance(images[0], dict):
            raise ImageGenerationError("火山生图没有返回唯一图片")
        encoded = images[0].get("b64_json")
        if not isinstance(encoded, str) or not encoded:
            raise ImageGenerationError("火山生图没有返回 Base64 图片")
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ImageGenerationError("火山生图返回了损坏的 Base64 图片") from exc
        if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
            raise ImageGenerationError("火山生图文件为空或超过飞书 20MB 上限")

        extension = self._detect_extension(image_bytes)
        safe_purpose = re.sub(r"[^a-z0-9_-]", "-", purpose.lower())[:32] or "image"
        temp_dir = Path(tempfile.mkdtemp(prefix=f"feishuarg-{safe_purpose}-"))
        image_path = temp_dir / f"{safe_purpose}.{extension}"
        try:
            image_path.write_bytes(image_bytes)
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

        width, height = self._parse_size(images[0].get("size"))
        usage = payload.get("usage") or {}
        return GeneratedImage(
            path=image_path,
            temp_dir=temp_dir,
            model=str(payload.get("model") or self.settings.ark_image_model),
            width=width,
            height=height,
            generated_images=int(usage.get("generated_images", 1)),
            output_tokens=int(usage.get("output_tokens", 0)),
            total_tokens=int(usage.get("total_tokens", 0)),
        )

    @staticmethod
    def _detect_extension(image_bytes: bytes) -> str:
        if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if image_bytes.startswith(b"\xff\xd8\xff"):
            return "jpg"
        raise ImageGenerationError("火山生图返回了不支持的图片格式")

    @staticmethod
    def _parse_size(value: object) -> tuple[int | None, int | None]:
        if not isinstance(value, str):
            return None, None
        match = re.fullmatch(r"(\d+)x(\d+)", value)
        if match is None:
            return None, None
        return int(match.group(1)), int(match.group(2))
