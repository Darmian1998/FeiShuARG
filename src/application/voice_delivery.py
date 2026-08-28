from __future__ import annotations

from hashlib import sha256
import json
import logging

from ..config import Settings
from ..feishu import FeishuGateway
from ..model_errors import (
    friendly_usage_limit_message,
    is_model_usage_limit_error,
)
from ..npc import NpcProfile, npc_delivery_from_card
from ..providers.tts import TTSProvider, create_tts_provider
from ..store import Store

LOGGER = logging.getLogger(__name__)


def voice_asset_cache_key(
    settings: Settings,
    profile: NpcProfile,
    dialogue: str,
) -> str:
    material = json.dumps(
        {
            "provider": getattr(settings, "tts_provider", ""),
            "model": getattr(settings, "tts_model", ""),
            "speed": getattr(settings, "tts_speed", 1.25),
            "voice": profile.voice.voice_key,
            "style": profile.voice.style,
            "text": dialogue,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return sha256(material.encode("utf-8")).hexdigest()[:32]


class VoiceDeliveryService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        gateway: FeishuGateway,
        provider: TTSProvider | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.gateway = gateway
        self.provider = provider

    def attach(
        self,
        *,
        session_id: str,
        card_message_id: str,
        profile: NpcProfile,
        dialogue: str,
    ) -> str | None:
        if not getattr(self.settings, "tts_enabled", False):
            return None
        session_loader = getattr(self.store, "session_by_id", None)
        if session_loader is not None:
            session = session_loader(session_id)
            game_plan = session.get("game_plan") if session else None
            if isinstance(game_plan, str):
                try:
                    game_plan = json.loads(game_plan)
                except ValueError:
                    game_plan = None
            if isinstance(game_plan, dict) and not bool(
                game_plan.get("voice_enabled", True)
            ):
                return None
        cache_key = voice_asset_cache_key(self.settings, profile, dialogue)
        provider_name = getattr(self.settings, "tts_provider", "custom")
        clip = None
        try:
            file_key = self._cached_audio_file(session_id, cache_key)
            if not file_key:
                provider = self.provider or create_tts_provider(self.settings)
                if provider is None:
                    return None
                clip = provider.synthesize(profile, dialogue)
                file_key = self.gateway.upload_audio(clip.path, clip.duration_ms)
                self.store.record_resource(
                    session_id,
                    "npc_audio_asset",
                    file_key,
                    {
                        "cache_key": cache_key,
                        "speaker_id": profile.id,
                        "voice_key": profile.voice.voice_key,
                        "voice_gender": profile.voice.gender,
                        "speaking_rate": self.settings.tts_speed,
                        "tts_provider": provider_name,
                        "duration_ms": clip.duration_ms,
                        "source": "runtime",
                    },
                )
            audio_message_id = self.gateway.reply_audio(card_message_id, file_key)
            self.store.record_resource(
                session_id,
                "npc_audio_message",
                audio_message_id,
                {
                    "speaker_id": profile.id,
                    "voice_key": profile.voice.voice_key,
                    "voice_gender": profile.voice.gender,
                    "speaking_rate": self.settings.tts_speed,
                    "tts_provider": provider_name,
                    "cache_key": cache_key,
                },
            )
            return audio_message_id
        except Exception as exc:
            LOGGER.exception("生成或发送 NPC 语音失败：speaker_id=%s", profile.id)
            if is_model_usage_limit_error(exc):
                self._send_usage_limit_notice_once(
                    session_id=session_id,
                    card_message_id=card_message_id,
                )
            return None
        finally:
            if clip is not None:
                clip.cleanup()

    def _cached_audio_file(self, session_id: str, cache_key: str) -> str | None:
        load_resources = getattr(self.store, "session_resources", None)
        if load_resources is None:
            return None
        for resource in load_resources(session_id):
            if resource.get("resource_type") != "npc_audio_asset":
                continue
            metadata = resource.get("metadata") or {}
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except ValueError:
                    continue
            if metadata.get("cache_key") == cache_key:
                return str(resource["resource_id"])
        return None

    def _send_usage_limit_notice_once(
        self,
        *,
        session_id: str,
        card_message_id: str,
    ) -> None:
        try:
            for resource in self.store.session_resources(session_id):
                if resource.get("resource_type") != "model_usage_limit_notice":
                    continue
                metadata = resource.get("metadata") or {}
                if isinstance(metadata, str):
                    try:
                        metadata = json.loads(metadata)
                    except ValueError:
                        continue
                if metadata.get("surface") == "voice":
                    return
            self.gateway.reply_text(
                card_message_id,
                friendly_usage_limit_message("voice"),
            )
            self.store.record_resource(
                session_id,
                "model_usage_limit_notice",
                f"voice:{card_message_id}",
                {"surface": "voice"},
            )
        except Exception:
            LOGGER.exception("发送语音额度提示失败：session_id=%s", session_id)

    def attach_card(
        self,
        *,
        session_id: str,
        card_message_id: str,
        card: dict,
    ) -> str | None:
        delivery = npc_delivery_from_card(card)
        if delivery is None:
            return None
        profile, dialogue = delivery
        return self.attach(
            session_id=session_id,
            card_message_id=card_message_id,
            profile=profile,
            dialogue=dialogue,
        )
