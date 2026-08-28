import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.application.game_runtime import GameRuntimeService
from src.application.game_channel_router import (
    GameChannelRouter,
    GameplayChannelRoute,
)
from src.application.private_turn_orchestrator import PrivateTurnOrchestrator
from src.store import Store
from src.world_schema import GamePlan


ROOT = Path(__file__).resolve().parents[1]


class FakeRuntimeGateway:
    def __init__(self) -> None:
        self.cards = []
        self.documents = []
        self.permissions = []
        self.clue_cards = []
        self.uploaded_images = []

    def create_document(self, **kwargs):
        self.documents.append(kwargs)
        return f"doc_{len(self.documents)}"

    def grant_document_view(self, document_id, open_id):
        self.permissions.append((document_id, open_id))

    def get_document_url(self, document_id):
        return f"https://example/{document_id}"

    def send_document_clue_card(self, receive_id_type, receive_id, **kwargs):
        self.clue_cards.append((receive_id_type, receive_id, kwargs))
        return f"clue_message_{len(self.clue_cards)}"

    def upload_message_image(self, image_path):
        self.uploaded_images.append(image_path)
        return f"clue_image_{len(self.uploaded_images)}"

    def send_card(self, receive_id_type, receive_id, card):
        self.cards.append((receive_id_type, receive_id, card))
        return f"card_{len(self.cards)}"

    def get_chat_user_count(self, chat_id):
        return 1


class NoopActionParser:
    def parse(self, **kwargs):
        return SimpleNamespace(
            proposal=SimpleNamespace(action=None, target=None, confidence=0.0),
            usage=SimpleNamespace(
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
            ),
        )


class GameRuntimeTests(unittest.TestCase):
    def test_player_activity_rearms_a_timer_already_claimed_by_worker(self) -> None:
        self.service.try_action(
            "ou_test",
            "查看一下航行日志",
            action_token="race_investigate",
        )
        self.service.try_action(
            "ou_test",
            "将未来日志写入舰桥导航系统",
            action_token="race_commit",
        )
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE scheduled_events SET due_at = %s WHERE session_id = %s",
                ("2000-01-01 00:00:00", "s1"),
            )
        scheduled = self.store.claim_due_scheduled_event()
        self.assertIsNotNone(scheduled)

        self.store.postpone_pending_scheduled_events("s1", idle_minutes=3)
        self.service.process_scheduled_event(scheduled)

        self.assertNotIn(
            "future_echo",
            self.runtime()["completed_timed_events"],
        )
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM scheduled_events WHERE id = %s",
                (scheduled["id"],),
            )
            self.assertEqual(cursor.fetchone()["status"], "pending")

    def test_every_fixed_ending_name_wins_over_generic_action_cues(self) -> None:
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for filename in filenames:
            plan = json.loads((ROOT / "content" / filename).read_text(encoding="utf-8"))
            validated = GamePlan.model_validate(plan)
            choices = [
                action
                for action in validated.actions
                if action.action.value == "choose"
            ]
            for ending in validated.endings:
                with self.subTest(template=filename, ending=ending.name):
                    binding = self.service._resolve_deterministic(
                        f"“{ending.name}”",
                        validated,
                        choices,
                    )
                    self.assertIsNotNone(binding)
                    self.assertEqual(binding.action.value, "choose")
                    self.assertEqual(
                        binding.target,
                        ending.trigger.bindings["choice"],
                    )

    def test_every_template_optional_clues_are_real_runtime_actions(self) -> None:
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for index, filename in enumerate(filenames):
            with self.subTest(template=filename):
                plan = json.loads(
                    (ROOT / "content" / filename).read_text(encoding="utf-8")
                )
                session_id = f"optional_{index}"
                open_id = f"ou_optional_{index}"
                role_id = plan["roles"][0]["id"]
                self.store.register_player(open_id, f"旁证玩家{index}")
                self.store.create_session(
                    session_id,
                    open_id,
                    plan["title"],
                    plan,
                )
                self.store.assign_session_player(
                    session_id,
                    open_id,
                    role_id,
                    plan["presentation"]["scene_id"],
                )
                self.store.record_resource(
                    session_id,
                    "chat",
                    f"optional_chat_{index}",
                    {},
                )
                self.store.set_session_status(session_id, "running")
                service = GameRuntimeService(
                    self.settings,
                    self.store,
                    FakeRuntimeGateway(),
                )

                c04 = next(clue for clue in plan["clues"] if clue["id"] == "C04")
                first = service.try_action(
                    open_id,
                    f"调查《{c04['title']}》",
                    action_token=f"{session_id}:c04",
                )
                self.assertEqual(first.event_type, "clue_unlocked")
                self.assertEqual(len(first.private_followup_cards), 1)

                c01 = next(clue for clue in plan["clues"] if clue["id"] == "C01")
                service.try_action(
                    open_id,
                    f"调查《{c01['title']}》",
                    action_token=f"{session_id}:c01",
                )
                first_commit = service.try_action(
                    open_id,
                    next(
                        action["bindings"]["player_label"]
                        for action in plan["actions"]
                        if action["action"] == "commit"
                        and action["bindings"].get("clue_id") == "C01"
                    ),
                    action_token=f"{session_id}:reveal",
                )
                c05 = next(clue for clue in plan["clues"] if clue["id"] == "C05")
                second = service.try_action(
                    open_id,
                    f"调查《{c05['title']}》",
                    action_token=f"{session_id}:c05",
                )
                self.assertEqual(second.event_type, "clue_unlocked")
                self.assertEqual(len(second.private_followup_cards), 1)
                runtime = self.store.session_runtime_snapshot(session_id)[
                    "runtime_json"
                ]
                self.assertTrue(
                    {"C04", "C05"}
                    <= set(runtime["known_clues_by_role"][role_id])
                )

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = Store(
            SimpleNamespace(
                db_provider="sqlite",
                sqlite_path=str(Path(self.temp_dir.name) / "runtime.db"),
            )
        )
        self.plan = json.loads(
            (ROOT / "content" / "echo_ship_single.json").read_text(
                encoding="utf-8"
            )
        )
        self.store.register_player("ou_test", "北极星")
        self.store.create_session("s1", "ou_test", self.plan["title"], self.plan)
        self.store.assign_session_player(
            "s1",
            "ou_test",
            self.plan["roles"][0]["id"],
            self.plan["presentation"]["scene_id"],
        )
        self.store.record_resource("s1", "chat", "chat1", {"temporary": True})
        self.store.set_session_status("s1", "running")
        self.gateway = FakeRuntimeGateway()
        self.settings = SimpleNamespace(
            image_enabled=False,
            llm_intent_model="fake-mini",
        )
        self.service = GameRuntimeService(
            self.settings,
            self.store,
            self.gateway,
        )

    def tearDown(self) -> None:
        self.store.close()
        self.temp_dir.cleanup()

    def runtime(self) -> dict:
        return self.store.session_runtime_snapshot("s1")["runtime_json"]

    def test_action_question_returns_private_guide_without_state_change(self) -> None:
        before = self.store.session_runtime_snapshot("s1")

        result = self.service.try_action(
            "ou_test",
            "我要怎么探索啊，不太懂玩法",
            action_token="m_help",
        )

        after = self.store.session_runtime_snapshot("s1")
        self.assertTrue(result.handled)
        self.assertEqual(result.event_type, "action_help")
        self.assertEqual(before["version"], after["version"])
        self.assertIn("检查", str(result.private_card))

    def test_colloquial_what_now_question_returns_runtime_guide(self) -> None:
        result = self.service.try_action(
            "ou_test",
            "我还能干什么",
            action_token="m_what_now",
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.event_type, "action_help")
        self.assertIn("你现在可以这样推进", str(result.private_card))

    def test_natural_unlock_request_never_requires_english_command(self) -> None:
        plan = json.loads(
            (ROOT / "content" / "deep_sea_archive_single.json").read_text(
                encoding="utf-8"
            )
        )
        self.store.create_session("deep", "ou_test", plan["title"], plan)
        self.store.assign_session_player(
            "deep",
            "ou_test",
            plan["roles"][0]["id"],
            plan["presentation"]["scene_id"],
        )
        self.store.record_resource("deep", "chat", "deep_chat", {})
        self.store.set_session_status("deep", "running")
        service = GameRuntimeService(
            self.settings,
            self.store,
            FakeRuntimeGateway(),
        )

        result = service.try_action(
            "ou_test",
            "解锁一下线索",
            action_token="deep:unlock",
        )
        runtime = self.store.session_runtime_snapshot("deep")["runtime_json"]

        self.assertTrue(result.handled)
        self.assertEqual(result.event_type, "clue_unlocked")
        self.assertIn("C01", runtime["known_clues_by_role"]["archivist"])
        serialized = str(result.private_card)
        self.assertNotIn("investigate", serialized)
        self.assertNotIn("sealed_archive", serialized)

    def test_investigate_reveal_timer_and_choice_form_a_complete_loop(self) -> None:
        investigated = self.service.try_action(
            "ou_test",
            "查看一下航行日志",
            action_token="m_investigate",
        )
        runtime = self.runtime()

        self.assertEqual(investigated.event_type, "clue_unlocked")
        self.assertIn("C01", runtime["known_clues_by_role"]["navigator"])
        self.assertEqual(runtime["state_variables"]["phase"], "act_1")
        investigation_card = json.dumps(
            investigated.private_card, ensure_ascii=False
        )
        self.assertIn("完整证据文档", investigation_card)
        self.assertNotIn("完整内容已经放在线索卡中", investigation_card)
        self.assertEqual(len(self.gateway.documents), 1)
        self.assertEqual(self.gateway.permissions, [("doc_1", "ou_test")])

        too_early = self.service.try_action(
            "ou_test",
            "先返回原坐标吧",
            action_token="m_early_choice",
        )
        self.assertEqual(too_early.event_type, "action_rejected")
        self.assertEqual(self.runtime()["state_variables"]["final_choice"], "")

        revealed = self.service.try_action(
            "ou_test",
            "将未来日志写入舰桥导航系统",
            action_token="m_reveal",
        )
        runtime = self.runtime()

        self.assertEqual(revealed.event_type, "clue_committed")
        self.assertEqual(runtime["state_variables"]["phase"], "act_2")
        self.assertIn("C01", runtime["committed_clue_ids"])
        self.assertEqual(revealed.group_chat_id, "chat1")
        self.assertIsNone(revealed.group_card)
        self.assertEqual(len(revealed.private_followup_cards), 0)
        self.assertNotIn(self.plan["roles"][0]["secret"], str(revealed.private_card))
        public_card = json.dumps(revealed.private_card, ensure_ascii=False)
        self.assertIn("将未来日志写入舰桥导航系统", public_card)
        self.assertIn("受限日志解锁", public_card)
        self.assertNotIn(self.plan["clues"][1]["content"], public_card)
        self.assertNotIn("所有人都看到了", public_card)
        self.assertNotIn("私人线索进入了公共世界", public_card)
        self.assertNotIn("被公开：", public_card)
        self.assertNotIn("Runtime", public_card)
        self.assertIn("核对反应堆事故前后的功率记录", public_card)
        self.assertIn("检查舰长座椅下的未登记文件", public_card)
        self.assertNotIn("沿能量记录追查", public_card)
        self.assertNotIn("管理员", public_card)
        self.assertNotIn("重置状态", public_card)
        self.assertNotIn("世界将在约", public_card)
        self.assertNotIn("分钟后继续变化", public_card)
        self.assertFalse(
            any(
                card["header"].get("template") == "orange"
                for receive_type, _, card in self.gateway.cards
                if receive_type == "chat_id"
            )
        )
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload_json FROM scheduled_events WHERE session_id = %s",
                ("s1",),
            )
            scheduled_payload = cursor.fetchone()["payload_json"]
        if isinstance(scheduled_payload, str):
            scheduled_payload = json.loads(scheduled_payload)
        self.assertEqual(scheduled_payload["delay_minutes"], 3)

        self.store.update_player_scene("s1", "ou_test", "reactor_gallery")
        self.settings.image_enabled = True
        second_clue = self.service.try_action(
            "ou_test",
            "调查反应堆逆向功率记录",
            action_token="m_c02",
        )
        self.assertEqual(second_clue.event_type, "clue_unlocked")
        self.assertEqual(len(second_clue.private_followup_cards), 0)
        self.assertNotIn("image_key", self.gateway.clue_cards[-1][2])
        self.assertEqual(
            self.gateway.documents[-1]["image_path"].name,
            "echo-reactor-reverse-power-v1.png",
        )
        self.assertEqual(self.gateway.uploaded_images, [])
        self.assertIn(
            "C02",
            self.runtime()["known_clues_by_role"]["navigator"],
        )
        # A real player action must not accelerate the inactivity fallback.
        scheduled = self.store.claim_due_scheduled_event()
        self.assertIsNone(scheduled)
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE scheduled_events SET due_at = %s WHERE session_id = %s",
                ("2000-01-01 00:00:00", "s1"),
            )
        scheduled = self.store.claim_due_scheduled_event()
        self.assertIsNotNone(scheduled)
        self.store.update_player_scene("s1", "ou_test", "navigation_observatory")
        third_clue = self.service.try_action(
            "ou_test",
            "调查分裂星路观测结果",
            action_token="m_c03",
        )
        self.assertEqual(third_clue.event_type, "clue_unlocked")

        self.service.process_scheduled_event(scheduled)
        runtime = self.runtime()

        self.assertEqual(runtime["state_variables"]["phase"], "act_2")
        self.assertEqual(runtime["state_variables"]["stability"], 61)
        self.assertIn("future_echo", runtime["completed_timed_events"])
        timer_card = next(
            card
            for receive_type, _, card in self.gateway.cards
            if receive_type == "chat_id"
            and card["header"]["template"] == "indigo"
        )

        timer_card_text = json.dumps(timer_card, ensure_ascii=False)
        self.assertIn("反应堆波形唤回未来回声", timer_card_text)
        self.assertIn("反应堆逆向功率记录", timer_card_text)
        self.assertNotIn("判断未来的自己", timer_card_text)
        self.assertNotIn("稳定度", timer_card_text)
        self.assertNotIn("当前局势", timer_card_text)
        self.assertNotIn("世界再次发生了变化", timer_card_text)
        action_card = next(
            card
            for receive_type, _, card in self.gateway.cards
            if receive_type == "chat_id"
            and "新的行动窗口已经打开"
            in card["header"]["title"]["content"]
        )
        action_card_text = json.dumps(action_card, ensure_ascii=False)
        self.assertIn("锁定分裂星路观测结果", action_card_text)
        self.assertIn('"action": "gameplay_step"', action_card_text)

        final_evidence = self.service.try_action(
            "ou_test",
            "锁定分裂星路观测结果",
            action_token="m_reveal_c03",
        )
        self.assertEqual(final_evidence.event_type, "clue_committed")
        self.assertEqual(self.runtime()["state_variables"]["phase"], "act_3")

        ending = self.service.try_action(
            "ou_test",
            "先返回原坐标吧",
            action_token="m_ending",
        )
        runtime = self.runtime()
        session = self.store.session_by_id("s1")

        self.assertEqual(ending.event_type, "ending_reached")
        self.assertEqual(runtime["state_variables"]["phase"], "ended")
        self.assertEqual(runtime["state_variables"]["final_choice"], "return")
        self.assertEqual(session["status"], "finished")
        self.assertTrue(ending.private_card)
        self.assertIsNone(ending.group_card)
        postgame = GameChannelRouter(self.store).resolve(
            chat_type="group",
            open_id="ou_test",
            chat_id="chat1",
        )
        self.assertEqual(postgame.route, GameplayChannelRoute.POSTGAME_GROUP)

    def test_runtime_unlock_delivers_precompiled_document_without_recreating_it(self) -> None:
        self.store.record_resource(
            "s1",
            "docx",
            "doc_precompiled_c01",
            {"clue_id": "C01", "precompiled": True},
        )

        result = self.service.try_action(
            "ou_test",
            "查看一下航行日志",
            action_token="precompiled:c01",
        )

        self.assertEqual(result.event_type, "clue_unlocked")
        self.assertEqual(self.gateway.documents, [])
        self.assertEqual(
            self.gateway.permissions,
            [("doc_precompiled_c01", "ou_test")],
        )
        self.assertEqual(len(self.gateway.clue_cards), 1)
        self.assertIn(
            "doc_precompiled_c01",
            self.gateway.clue_cards[0][2]["document_url"],
        )

    def test_runtime_commit_is_idempotent_by_action_token(self) -> None:
        snapshot = self.store.session_runtime_snapshot("s1")
        runtime = snapshot["runtime_json"]
        first = self.store.commit_session_runtime_event(
            session_id="s1",
            actor_open_id="ou_test",
            action_token="same-token",
            event_type="test_event",
            payload={"value": 1},
            runtime=runtime,
            expected_version=snapshot["version"],
        )
        duplicate = self.store.commit_session_runtime_event(
            session_id="s1",
            actor_open_id="ou_test",
            action_token="same-token",
            event_type="test_event",
            payload={"value": 1},
            runtime=runtime,
            expected_version=snapshot["version"],
        )

        self.assertTrue(first)
        self.assertFalse(duplicate)
        self.assertEqual(self.store.session_runtime_snapshot("s1")["version"], 1)

    def test_single_timer_stops_before_story_output_when_group_has_extra_user(self) -> None:
        self.service.try_action(
            "ou_test",
            "调查《来自未来的航行日志》",
            action_token="guard:c01",
        )
        self.service.try_action(
            "ou_test",
            "将未来日志写入舰桥导航系统",
            action_token="guard:commit",
        )
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE scheduled_events SET due_at = %s WHERE session_id = %s",
                ("2000-01-01 00:00:00", "s1"),
            )
        scheduled = self.store.claim_due_scheduled_event()
        self.gateway.get_chat_user_count = lambda chat_id: 2

        self.service.process_scheduled_event(scheduled)

        runtime = self.runtime()
        self.assertNotIn("future_echo", runtime["completed_timed_events"])
        with self.store.connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM scheduled_events WHERE id = %s",
                (scheduled["id"],),
            )
            self.assertEqual(cursor.fetchone()["status"], "retry")

    def test_single_action_stops_before_state_change_when_group_is_not_exclusive(self) -> None:
        self.gateway.get_chat_user_count = lambda chat_id: 2

        result = self.service.try_action(
            "ou_test",
            "调查《来自未来的航行日志》",
            action_token="guarded:action",
        )

        self.assertEqual(result.event_type, "single_group_guarded")
        self.assertNotIn(
            "C01",
            self.runtime()["known_clues_by_role"]["navigator"],
        )
        self.assertEqual(self.gateway.documents, [])

    def test_all_fixed_templates_complete_the_same_runtime_loop(self) -> None:
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for index, filename in enumerate(filenames, start=1):
            with self.subTest(filename=filename):
                plan = json.loads(
                    (ROOT / "content" / filename).read_text(encoding="utf-8")
                )
                session_id = f"cross_{index}"
                open_id = f"ou_cross_{index}"
                self.store.register_player(open_id, f"玩家{index}")
                self.store.create_session(
                    session_id,
                    open_id,
                    plan["title"],
                    plan,
                )
                self.store.assign_session_player(
                    session_id,
                    open_id,
                    plan["roles"][0]["id"],
                    plan["presentation"]["scene_id"],
                )
                self.store.record_resource(
                    session_id,
                    "chat",
                    f"chat_{index}",
                    {"temporary": True},
                )
                self.store.set_session_status(session_id, "running")
                service = GameRuntimeService(
                    self.settings,
                    self.store,
                    FakeRuntimeGateway(),
                )

                first_investigation = service.try_action(
                    open_id,
                    "调查一下",
                    action_token=f"{session_id}:investigate",
                )
                c01 = next(clue for clue in plan["clues"] if clue["id"] == "C01")
                investigation_card = json.dumps(
                    first_investigation.private_card,
                    ensure_ascii=False,
                )
                self.assertIn(c01["title"], investigation_card)
                self.assertNotIn(c01["content"], investigation_card)
                self.assertEqual(first_investigation.private_followup_cards, ())
                after_investigate = self.store.session_runtime_snapshot(
                    session_id
                )["runtime_json"]
                self.assertIn(
                    "C01",
                    after_investigate["known_clues_by_role"][
                        plan["roles"][0]["id"]
                    ],
                )

                first_commit = service.try_action(
                    open_id,
                    next(
                        action["bindings"]["player_label"]
                        for action in plan["actions"]
                        if action["action"] == "commit"
                        and action["bindings"].get("clue_id") == "C01"
                    ),
                    action_token=f"{session_id}:reveal",
                )
                first_commit_card = json.dumps(
                    first_commit.private_card,
                    ensure_ascii=False,
                )
                self.assertNotIn(c01["content"], first_commit_card)
                self.assertIn(plan["acts"][1]["entry_beat"], first_commit_card)
                self.assertEqual(first_commit.private_followup_cards, ())
                self.assertEqual(
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "state_variables"
                    ]["phase"],
                    "act_2",
                )
                self.store.update_player_scene(
                    session_id,
                    open_id,
                    plan["locations"][1]["id"],
                )
                service.try_action(
                    open_id,
                    f"调查{plan['clues'][2]['title']}",
                    action_token=f"{session_id}:c02",
                )
                self.assertIn(
                    "C02",
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "known_clues_by_role"
                    ][plan["roles"][0]["id"]],
                )
                self.store.update_player_scene(
                    session_id,
                    open_id,
                    plan["locations"][2]["id"],
                )
                third_result = service.try_action(
                    open_id,
                    f"调查{plan['clues'][3]['title']}",
                    action_token=f"{session_id}:c03",
                )
                self.assertIn(
                    "C03",
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "known_clues_by_role"
                    ][plan["roles"][0]["id"]],
                )
                third_card = json.dumps(third_result.private_card, ensure_ascii=False)
                self.assertIn(plan["clues"][3]["title"], third_card)
                self.assertNotIn("留意群公告", third_card)
                self.assertNotIn("留意群里的定时事件卡", third_card)
                self.assertNotIn("当前阶段", third_card)
                self.assertNotIn("当前角色", third_card)
                self.assertNotIn("个人行动回执", third_card)
                self.assertEqual(len(third_result.private_followup_cards), 0)
                with self.store.connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE scheduled_events SET due_at = %s WHERE session_id = %s",
                        ("2000-01-01 00:00:00", session_id),
                    )
                scheduled = self.store.claim_due_scheduled_event()
                self.assertEqual(scheduled["session_id"], session_id)
                service.process_scheduled_event(scheduled)
                self.assertEqual(
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "state_variables"
                    ]["phase"],
                    "act_2",
                )

                service.try_action(
                    open_id,
                    next(
                        action["bindings"]["player_label"]
                        for action in plan["actions"]
                        if action["action"] == "commit"
                        and action["bindings"].get("clue_id") == "C03"
                    ),
                    action_token=f"{session_id}:reveal_c03",
                )
                self.assertEqual(
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "state_variables"
                    ]["phase"],
                    "act_3",
                )

                service.try_action(
                    open_id,
                    f"选择{plan['endings'][0]['name']}",
                    action_token=f"{session_id}:ending",
                )
                self.assertEqual(
                    self.store.session_runtime_snapshot(session_id)["runtime_json"][
                        "state_variables"
                    ]["phase"],
                    "ended",
                )
                self.assertEqual(
                    self.store.session_by_id(session_id)["status"],
                    "finished",
                )

    def test_both_endings_of_every_fixed_template_are_reachable(self) -> None:
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for template_index, filename in enumerate(filenames):
            plan = json.loads(
                (ROOT / "content" / filename).read_text(encoding="utf-8")
            )
            for ending_index, ending in enumerate(plan["endings"]):
                with self.subTest(template=filename, ending=ending["name"]):
                    session_id = f"ending_{template_index}_{ending_index}"
                    open_id = f"ou_ending_{template_index}_{ending_index}"
                    role_id = plan["roles"][0]["id"]
                    self.store.register_player(open_id, "结局测试玩家")
                    self.store.create_session(
                        session_id,
                        open_id,
                        plan["title"],
                        plan,
                    )
                    self.store.assign_session_player(
                        session_id,
                        open_id,
                        role_id,
                        plan["presentation"]["scene_id"],
                    )
                    self.store.record_resource(
                        session_id,
                        "chat",
                        f"chat_{session_id}",
                        {},
                    )
                    self.store.set_session_status(session_id, "running")
                    runtime = {
                        "state_variables": {
                            **plan["state_variables"],
                            "phase": "act_3",
                        },
                        "known_clues_by_role": {
                            role_id: ["C00", "C01", "C02", "C03"]
                        },
                        "committed_clue_ids": ["C01", "C03"],
                        "public_clue_ids": ["C01", "C03"],
                        "completed_timed_events": [plan["timed_events"][0]["id"]],
                    }
                    with self.store.connection.cursor() as cursor:
                        cursor.execute(
                            "UPDATE session_runtime SET runtime_json = %s "
                            "WHERE session_id = %s",
                            (json.dumps(runtime, ensure_ascii=False), session_id),
                        )
                    service = GameRuntimeService(
                        self.settings,
                        self.store,
                        FakeRuntimeGateway(),
                    )
                    result = service.try_action(
                        open_id,
                        f"选择{ending['name']}",
                        action_token=f"{session_id}:choose",
                    )
                    self.assertEqual(result.event_type, "ending_reached")
                    self.assertEqual(
                        self.store.session_runtime_snapshot(session_id)[
                            "runtime_json"
                        ]["state_variables"]["phase"],
                        "ended",
                    )
                    self.assertEqual(
                        self.store.session_by_id(session_id)["status"],
                        "finished",
                    )

    def test_every_displayed_single_player_path_reaches_both_endings(self) -> None:
        filenames = (
            "echo_ship_single.json",
            "fog_harbor_radio_single.json",
            "deep_sea_archive_single.json",
            "time_museum_single.json",
            "snow_cable_car_single.json",
        )
        for template_index, filename in enumerate(filenames):
            plan = json.loads(
                (ROOT / "content" / filename).read_text(encoding="utf-8")
            )
            for ending_index, ending in enumerate(plan["endings"]):
                with self.subTest(template=filename, ending=ending["name"]):
                    session_id = f"displayed_{template_index}_{ending_index}"
                    open_id = f"ou_displayed_{template_index}_{ending_index}"
                    role_id = plan["roles"][0]["id"]
                    self.store.register_player(open_id, "路径测试玩家")
                    self.store.create_session(
                        session_id,
                        open_id,
                        plan["title"],
                        plan,
                    )
                    self.store.assign_session_player(
                        session_id,
                        open_id,
                        role_id,
                        plan["presentation"]["scene_id"],
                    )
                    self.store.record_resource(
                        session_id,
                        "chat",
                        f"chat_{session_id}",
                        {},
                    )
                    self.store.set_session_status(session_id, "running")
                    orchestrator = PrivateTurnOrchestrator(
                        self.settings,
                        self.store,
                        FakeRuntimeGateway(),
                        action_parser=NoopActionParser(),
                    )

                    for turn_index in range(20):
                        snapshot = self.store.session_runtime_snapshot(session_id)
                        runtime = snapshot["runtime_json"]
                        phase = runtime["state_variables"]["phase"]
                        if phase == "ended":
                            break
                        steps = orchestrator.runtime.runtime_affordances.next_steps(
                            GamePlan.model_validate(plan),
                            runtime,
                            role_id,
                        )
                        if not steps:
                            with self.store.connection.cursor() as cursor:
                                cursor.execute(
                                    "UPDATE scheduled_events SET due_at = %s "
                                    "WHERE session_id = %s AND status = 'pending'",
                                    ("2000-01-01 00:00:00", session_id),
                                )
                            scheduled = self.store.claim_due_scheduled_event()
                            self.assertIsNotNone(
                                scheduled,
                                f"{filename} 没有可执行动作，也没有待触发事件",
                            )
                            orchestrator.runtime.process_scheduled_event(scheduled)
                            continue
                        step = (
                            f"选择“{ending['name']}”"
                            if phase == "act_3"
                            else steps[0]
                        )
                        before_version = int(snapshot["version"])
                        result = orchestrator.execute(
                            open_id,
                            step,
                            action_token=f"{session_id}:{turn_index}",
                        )
                        self.assertTrue(result.handled, f"无法执行展示动作：{step}")
                        after = self.store.session_runtime_snapshot(session_id)
                        self.assertGreater(
                            int(after["version"]),
                            before_version,
                            f"展示动作没有推动状态：{step}",
                        )
                    else:
                        self.fail(f"{filename} 在 20 个展示动作内没有到达结局")

                    final = self.store.session_runtime_snapshot(session_id)[
                        "runtime_json"
                    ]
                    self.assertEqual(final["state_variables"]["phase"], "ended")
                    self.assertEqual(
                        final["state_variables"]["final_choice"],
                        ending["trigger"]["bindings"]["choice"],
                    )


if __name__ == "__main__":
    unittest.main()
