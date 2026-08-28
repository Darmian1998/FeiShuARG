import unittest

from src.npc import NPC_PROFILES, VoiceProfile, resolve_npc
from src.providers.tts import MiMoTTSProvider


class TtsTests(unittest.TestCase):
    def test_voice_gender_mismatch_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "声音性别不一致"):
            VoiceProfile("male_deep", "female", "深沉")

    def test_mimo_channel_maps_generic_voice_keys(self) -> None:
        self.assertEqual(MiMoTTSProvider.voice_ids["female_bright"], "冰糖")
        self.assertEqual(MiMoTTSProvider.voice_ids["female_calm"], "茉莉")
        self.assertEqual(MiMoTTSProvider.voice_ids["male_warm"], "苏打")
        self.assertEqual(MiMoTTSProvider.voice_ids["male_deep"], "白桦")

    def test_all_npc_voices_have_a_matching_gender(self) -> None:
        voice_genders = {
            "female_bright": "female",
            "female_calm": "female",
            "male_warm": "male",
            "male_deep": "male",
        }
        for profile in NPC_PROFILES.values():
            with self.subTest(profile=profile.id):
                self.assertEqual(
                    profile.voice.gender,
                    voice_genders[profile.voice.voice_key],
                )

    def test_synthesis_text_keeps_style_but_removes_card_markup(self) -> None:
        profile = resolve_npc(
            "summit_signal",
            scene_id="cable_control",
            visibility="public",
            available_knowledge={"public_state"},
        )
        text = MiMoTTSProvider.build_synthesis_text(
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
