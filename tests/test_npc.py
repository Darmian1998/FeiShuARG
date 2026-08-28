import unittest

from src.cards import build_npc_card
from src.npc import NpcAccessError, resolve_npc


class NpcTests(unittest.TestCase):
    def test_resolves_allowed_public_speaker_and_builds_card(self) -> None:
        profile = resolve_npc(
            "echo_system",
            scene_id="bridge",
            visibility="public",
            available_knowledge={"public_state", "ship_status"},
        )
        card = build_npc_card(
            profile,
            dialogue="稳定度正在下降。",
            scene_name="驾驶舱",
            visibility="public",
        )

        self.assertIn("舰载系统", card["header"]["title"]["content"])
        self.assertNotIn("角色对话", card["header"]["title"]["content"])
        self.assertNotIn("消息类型", card["header"]["title"]["content"])
        self.assertNotIn("\u00b7", card["header"]["title"]["content"])
        self.assertEqual(card["header"]["template"], "blue")
        self.assertEqual(len(card["elements"]), 2)
        cue = card["elements"][0]["elements"][0]["content"]
        self.assertIn("舰桥扬声器", cue)
        self.assertEqual(card["elements"][1]["content"], "稳定度正在下降。")
        serialized = str(card)
        self.assertNotIn("消息类型", serialized)
        self.assertNotIn("说话身份", serialized)
        self.assertNotIn("所在场景", serialized)

    def test_remote_signal_names_and_cues_explain_who_is_speaking(self) -> None:
        summit = resolve_npc(
            "summit_signal",
            scene_id="summit_station",
            visibility="public",
            available_knowledge={"public_state"},
        )
        self.assertEqual(summit.name, "山顶站·旧线路广播")
        self.assertIn("五个陌生人", summit.entrance_cue)

    def test_rejects_npc_outside_allowed_scene(self) -> None:
        with self.assertRaises(NpcAccessError):
            resolve_npc(
                "captain_lin",
                scene_id="medical_bay",
                visibility="private",
                available_knowledge={"captain_memory"},
            )

    def test_rejects_knowledge_npc_does_not_have(self) -> None:
        with self.assertRaises(NpcAccessError):
            resolve_npc(
                "echo_system",
                scene_id="bridge",
                visibility="public",
                available_knowledge={"route_secret"},
            )

    def test_new_template_speakers_are_scene_scoped(self) -> None:
        radio = resolve_npc(
            "fog_station",
            scene_id="broadcast_booth",
            visibility="public",
            available_knowledge={"public_state"},
        )
        archive = resolve_npc(
            "abyss_archive",
            scene_id="archive_control",
            visibility="public",
            available_knowledge={"public_state"},
        )
        self.assertIn("电台", radio.name)
        self.assertIn("深海", archive.name)
        museum = resolve_npc(
            "museum_clock",
            scene_id="chronology_hall",
            visibility="public",
            available_knowledge={"public_state"},
        )
        cable = resolve_npc(
            "cable_station",
            scene_id="cable_control",
            visibility="public",
            available_knowledge={"public_state"},
        )
        self.assertIn("博物馆", museum.name)
        self.assertIn("缆车", cable.name)

    def test_free_world_speakers_are_neutral_and_scene_scoped(self) -> None:
        guide = resolve_npc(
            "world_guide",
            scene_id="world_threshold",
            visibility="public",
            available_knowledge={"public_state"},
        )
        signal = resolve_npc(
            "anomaly_signal",
            scene_id="world_threshold",
            visibility="public",
            available_knowledge={"public_state"},
        )

        self.assertEqual(guide.name, "世界引路人")
        self.assertEqual(signal.name, "异常回声")
        self.assertNotIn("飞船", guide.name + signal.name)

    def test_template_speakers_follow_players_into_registered_scenes(self) -> None:
        cases = (
            ("echo_system", "reactor_gallery"),
            ("fog_station", "tape_archive"),
            ("abyss_archive", "memory_vault"),
            ("museum_clock", "restoration_workshop"),
            ("cable_station", "suspended_cabin"),
        )
        for speaker_id, scene_id in cases:
            with self.subTest(speaker_id=speaker_id, scene_id=scene_id):
                profile = resolve_npc(
                    speaker_id,
                    scene_id=scene_id,
                    visibility="private",
                    available_knowledge={"public_state"},
                )
                self.assertEqual(profile.id, speaker_id)


if __name__ == "__main__":
    unittest.main()
