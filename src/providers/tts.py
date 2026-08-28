from __future__ import annotations

import base64
from dataclasses import dataclass
import io
import json
from pathlib import Path
import re
import subprocess
from typing import Protocol
from uuid import uuid4
import wave

import httpx
import imageio_ffmpeg

from ..config import Settings
from ..npc import NpcProfile


@dataclass(frozen=True)
class AudioClip:
    path: Path
    duration_ms: int

    def cleanup(self) -> None:
        self.path.unlink(missing_ok=True)


class TTSProvider(Protocol):
    def synthesize(self, profile: NpcProfile, dialogue: str) -> AudioClip: ...


class MiMoTTSProvider:
    sample_rate = 24000
    voice_ids = {
        "female_bright": "冰糖",
        "female_calm": "茉莉",
        "male_warm": "苏打",
        "male_deep": "白桦",
    }

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def _clean_dialogue(text: str) -> str:
        cleaned = re.sub(r"\[([^\]]+)]\([^)]+\)", r"\1", text)
        cleaned = re.sub(r"[*_`>#]", "", cleaned)
        cleaned = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned[:600]

    @classmethod
    def build_synthesis_text(cls, profile: NpcProfile, dialogue: str) -> str:
        cleaned = cls._clean_dialogue(dialogue)
        if not cleaned:
            raise ValueError("没有可以合成的 NPC 文本")
        style = profile.voice.style
        if "唱歌" in style:
            keyword = "唱歌"
        elif "东北话" in style:
            keyword = "东北话"
        elif "紧张" in style:
            keyword = "变快"
        elif "热情" in style:
            keyword = "热情"
        elif "开心" in style:
            keyword = "开心"
        else:
            keyword = "变慢"
        return f"<style>{keyword}</style>{cleaned}"

    @staticmethod
    def _pcm_from_chunks(chunks: list[bytes]) -> bytes:
        pcm_parts: list[bytes] = []
        for chunk in chunks:
            if chunk.startswith(b"RIFF"):
                with wave.open(io.BytesIO(chunk), "rb") as wav:
                    pcm_parts.append(wav.readframes(wav.getnframes()))
            else:
                pcm_parts.append(chunk)
        return b"".join(pcm_parts)

    def synthesize(self, profile: NpcProfile, dialogue: str) -> AudioClip:
        if not self.settings.tts_enabled:
            raise RuntimeError("TTS 当前未开启")
        payload = {
            "model": self.settings.tts_model,
            "stream": True,
            "enable_thinking": False,
            "messages": [
                {
                    "role": "assistant",
                    "content": self.build_synthesis_text(profile, dialogue),
                }
            ],
            "audio": {
                "format": "pcm16",
                "voice": self.voice_ids[profile.voice.voice_key],
            },
        }
        chunks: list[bytes] = []
        with httpx.Client(timeout=90) as client:
            with client.stream(
                "POST",
                f"{self.settings.tts_api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.tts_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    event = json.loads(raw)
                    for choice in event.get("choices", []):
                        audio = choice.get("delta", {}).get("audio") or {}
                        data = audio.get("data")
                        if data:
                            chunks.append(base64.b64decode(data))
        pcm = self._pcm_from_chunks(chunks)
        if not pcm:
            raise RuntimeError("MiMo 没有返回音频")

        output_dir = Path(__file__).resolve().parents[2] / ".tmp" / "tts"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = uuid4().hex
        pcm_path = output_dir / f"{stem}.pcm"
        opus_path = output_dir / f"{stem}.opus"
        pcm_path.write_bytes(pcm)
        try:
            subprocess.run(
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-y",
                    "-f",
                    "s16le",
                    "-ar",
                    str(self.sample_rate),
                    "-ac",
                    "1",
                    "-i",
                    str(pcm_path),
                    "-filter:a",
                    f"atempo={self.settings.tts_speed}",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "48k",
                    str(opus_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except Exception:
            opus_path.unlink(missing_ok=True)
            raise
        finally:
            pcm_path.unlink(missing_ok=True)
        duration_ms = max(
            1,
            round(
                len(pcm)
                / 2
                / self.sample_rate
                / self.settings.tts_speed
                * 1000
            ),
        )
        return AudioClip(path=opus_path, duration_ms=duration_ms)


def create_tts_provider(settings: Settings) -> TTSProvider | None:
    if not settings.tts_enabled:
        return None
    provider_name = getattr(settings, "tts_provider", "mimo")
    if provider_name == "mimo":
        return MiMoTTSProvider(settings)
    raise RuntimeError(f"不支持的 TTS_PROVIDER：{provider_name}")
