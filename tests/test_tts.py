import unittest

from src.npc import NPC_PROFILES, VoiceProfile, resolve_npc
from src.providers.tts import MimoTTSProvider


class TtsTests(unittest.TestCase):
    def test_voice_gender_mismatch_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "声音性别不一致"):
            VoiceProfile("白桦", "female", "深沉")

    def test_all_npc_voices_have_a_matching_gender(self) -> None:
        voice_genders = {
            "冰糖": "female",
            "茉莉": "female",
            "苏打": "male",
            "白桦": "male",
        }
        for profile in NPC_PROFILES.values():
            with self.subTest(profile=profile.id):
                self.assertEqual(
                    profile.voice.gender,
                    voice_genders[profile.voice.voice_id],
                )

    def test_synthesis_text_keeps_style_but_removes_card_markup(self) -> None:
        profile = resolve_npc(
            "summit_signal",
            scene_id="cable_control",
            visibility="public",
            available_knowledge={"public_state"},
        )
        text = MimoTTSProvider.build_synthesis_text(
            profile,
            "🏔️ **不要切断线路**，请查看[记录](https://example.com)。",
        )
        self.assertTrue(text.startswith("<style>变快</style>"))
        self.assertNotIn("紧张 深沉", text)
        self.assertNotIn("🏔️", text)
        self.assertNotIn("**", text)
        self.assertNotIn("https://", text)


if __name__ == "__main__":
    unittest.main()
