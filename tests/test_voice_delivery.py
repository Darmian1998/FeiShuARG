import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.application.voice_delivery import (
    VoiceDeliveryService,
    voice_asset_cache_key,
)
from src.cards import build_npc_card
from src.npc import NPC_PROFILES
from src.providers.tts import AudioClip


class FakeStore:
    def __init__(self) -> None:
        self.resources = []
        self.game_plans = {}

    def record_resource(self, *args):
        self.resources.append(args)

    def session_resources(self, session_id):
        return [
            {
                "resource_type": args[1],
                "resource_id": args[2],
                "metadata": args[3],
            }
            for args in reversed(self.resources)
            if args[0] == session_id
        ]

    def session_by_id(self, session_id):
        game_plan = self.game_plans.get(session_id)
        return {"game_plan": game_plan} if game_plan is not None else None


class FakeGateway:
    def upload_audio(self, path, duration_ms):
        self.uploaded = (path, duration_ms)
        return "file_key"

    def reply_audio(self, message_id, file_key):
        self.replied = (message_id, file_key)
        return "audio_message_id"


class FakeProvider:
    def __init__(self, path: Path) -> None:
        self.path = path

    def synthesize(self, profile, dialogue):
        return AudioClip(path=self.path, duration_ms=1250)


class UsageLimitedProvider:
    def synthesize(self, profile, dialogue):
        raise RuntimeError("code=SetLimitExceeded")


class VoiceDeliveryTests(unittest.TestCase):
    def test_game_level_voice_switch_blocks_tts_and_audio_delivery(self) -> None:
        store = FakeStore()
        store.game_plans["s1"] = {"voice_enabled": False}
        gateway = Mock()
        provider = Mock()
        service = VoiceDeliveryService(
            SimpleNamespace(tts_enabled=True, tts_speed=1.25),
            store,
            gateway,
            provider=provider,
        )

        result = service.attach(
            session_id="s1",
            card_message_id="card1",
            profile=NPC_PROFILES["summit_signal"],
            dialogue="不要切断线路。",
        )

        self.assertIsNone(result)
        provider.synthesize.assert_not_called()
        gateway.upload_audio.assert_not_called()
        gateway.reply_audio.assert_not_called()

    def test_audio_is_attached_to_card_and_temp_file_is_removed(self) -> None:
        handle = tempfile.NamedTemporaryFile(suffix=".opus", delete=False)
        handle.write(b"OggS-test")
        handle.close()
        path = Path(handle.name)
        store = FakeStore()
        gateway = FakeGateway()
        settings = SimpleNamespace(tts_enabled=True, tts_speed=1.25)
        service = VoiceDeliveryService(
            settings,
            store,
            gateway,
            provider=FakeProvider(path),
        )

        result = service.attach(
            session_id="s1",
            card_message_id="card1",
            profile=NPC_PROFILES["summit_signal"],
            dialogue="不要切断线路。",
        )

        self.assertEqual(result, "audio_message_id")
        self.assertEqual(gateway.replied, ("card1", "file_key"))
        self.assertFalse(path.exists())
        metadata = store.resources[0][3]
        self.assertEqual(metadata["voice_gender"], "male")
        self.assertEqual(metadata["speaking_rate"], 1.25)

    def test_followup_npc_card_can_attach_the_same_voice_path(self) -> None:
        handle = tempfile.NamedTemporaryFile(suffix=".opus", delete=False)
        handle.write(b"OggS-test")
        handle.close()
        path = Path(handle.name)
        store = FakeStore()
        gateway = FakeGateway()
        service = VoiceDeliveryService(
            SimpleNamespace(tts_enabled=True, tts_speed=1.25),
            store,
            gateway,
            provider=FakeProvider(path),
        )
        card = build_npc_card(
            NPC_PROFILES["summit_signal"],
            dialogue="救援窗口只够再启动一次。",
            scene_name="封闭山顶站",
            visibility="public",
        )

        result = service.attach_card(
            session_id="s1",
            card_message_id="followup_card",
            card=card,
        )

        self.assertEqual(result, "audio_message_id")
        self.assertEqual(gateway.replied, ("followup_card", "file_key"))

    def test_precompiled_audio_is_reused_without_new_tts_generation(self) -> None:
        settings = SimpleNamespace(
            tts_enabled=True,
            tts_speed=1.25,
            tts_model="mimo-v2.5-tts",
        )
        profile = NPC_PROFILES["summit_signal"]
        dialogue = "不要切断线路。"
        cache_key = voice_asset_cache_key(settings, profile, dialogue)
        store = FakeStore()
        store.record_resource(
            "s1",
            "npc_audio_asset",
            "cached_file_key",
            {"cache_key": cache_key},
        )
        gateway = FakeGateway()
        provider = Mock()
        service = VoiceDeliveryService(
            settings,
            store,
            gateway,
            provider=provider,
        )

        result = service.attach(
            session_id="s1",
            card_message_id="card_cached",
            profile=profile,
            dialogue=dialogue,
        )

        self.assertEqual(result, "audio_message_id")
        self.assertEqual(gateway.replied, ("card_cached", "cached_file_key"))
        provider.synthesize.assert_not_called()

    def test_voice_usage_limit_is_explained_once_per_session(self) -> None:
        store = FakeStore()
        gateway = Mock()
        service = VoiceDeliveryService(
            SimpleNamespace(tts_enabled=True, tts_speed=1.25),
            store,
            gateway,
            provider=UsageLimitedProvider(),
        )

        for card_message_id in ("card1", "card2"):
            result = service.attach(
                session_id="s1",
                card_message_id=card_message_id,
                profile=NPC_PROFILES["summit_signal"],
                dialogue="不要切断线路。",
            )
            self.assertIsNone(result)

        gateway.reply_text.assert_called_once()
        notice = gateway.reply_text.call_args.args[1]
        self.assertIn("角色语音额度当前已经用完", notice)
        self.assertNotIn("SetLimitExceeded", notice)
        self.assertEqual(
            [
                args
                for args in store.resources
                if args[1] == "model_usage_limit_notice"
            ][0][3],
            {"surface": "voice"},
        )


if __name__ == "__main__":
    unittest.main()
