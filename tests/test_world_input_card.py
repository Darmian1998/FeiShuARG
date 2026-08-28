import json
import unittest

from src.application.world_input_card import (
    FREE_DESCRIPTION_INTERACTION,
    WORLD_DESCRIPTION_SAVE_ACTION,
    WORLD_DESCRIPTION_SUBMIT_ACTION,
    WORLD_SEGMENT_MAX_CHARS,
    WorldInputCollectionService,
    WorldInputContextLimitError,
    WorldInputError,
    is_finish_world_input_text,
    world_description_parts_from_form,
)
from src.cards import (
    build_world_input_card,
    build_world_input_compacting_card,
    build_world_input_expired_card,
    build_world_input_processing_card,
    build_world_input_submitted_card,
)


def card_buttons(node) -> list[dict]:
    if isinstance(node, dict):
        found = [node] if node.get("tag") == "button" else []
        for value in node.values():
            found.extend(card_buttons(value))
        return found
    if isinstance(node, list):
        found: list[dict] = []
        for value in node:
            found.extend(card_buttons(value))
        return found
    return []


class FakePendingStore:
    def __init__(self) -> None:
        self.pending = None

    def set_pending_interaction(
        self, app_id, open_id, interaction_type, payload=None
    ) -> None:
        self.pending = {
            "interaction_type": interaction_type,
            "payload_json": payload or {},
        }

    def pending_interaction(self, app_id, open_id):
        return self.pending

    def clear_pending_interaction(self, app_id, open_id) -> None:
        self.pending = None


class WorldInputCollectionTests(unittest.TestCase):
    def test_multiple_segments_are_collected_before_finish(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")
        state = service.bind_card_message(
            "ou_test",
            "om_card",
            collection_id=state.collection_id,
        )

        state = service.append(
            "ou_test",
            "城市漂浮在云层上。",
            action_token="t1",
            collection_id=state.collection_id,
        )
        state = service.append(
            "ou_test",
            "居民必须交出记忆才能居住。",
            action_token="t2",
            collection_id=state.collection_id,
        )
        finished = service.begin_finish(
            "ou_test",
            "最近这些记忆开始出现在陌生人的梦里。",
            action_token="t3",
            collection_id=state.collection_id,
        )

        self.assertEqual(len(finished.state.segments), 3)
        self.assertIn("\n\n", finished.state.combined_text)
        self.assertEqual(finished.state.state, "processing")
        self.assertEqual(finished.state.card_message_id, "om_card")
        self.assertTrue(finished.should_process)

    def test_repeated_callback_token_does_not_append_twice(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")

        first = service.append(
            "ou_test",
            "第一段",
            action_token="same-token",
            collection_id=state.collection_id,
        )
        repeated = service.append(
            "ou_test",
            "第一段",
            action_token="same-token",
            collection_id=state.collection_id,
        )

        self.assertEqual(first.segments, repeated.segments)
        self.assertEqual(
            tuple(segment.text for segment in repeated.segments),
            ("第一段",),
        )

        finished = service.begin_finish(
            "ou_test",
            action_token="finish-token",
            collection_id=state.collection_id,
        )
        repeated_finish = service.begin_finish(
            "ou_test",
            action_token="finish-token",
            collection_id=state.collection_id,
        )
        self.assertTrue(finished.should_process)
        self.assertFalse(repeated_finish.should_process)

    def test_stale_card_cannot_write_to_new_collection(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        old = service.start("ou_test", prompt="旧卡片")
        service.start("ou_test", prompt="新卡片")

        with self.assertRaisesRegex(WorldInputError, "最新"):
            service.append(
                "ou_test",
                "不应写入",
                collection_id=old.collection_id,
            )

        expired = build_world_input_expired_card()
        self.assertEqual(expired["header"]["title"]["content"], "这张输入卡已经更新")
        self.assertTrue(
            all(element.get("tag") != "form" for element in expired["elements"])
        )

    def test_only_one_card_message_can_remain_active(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")
        service.bind_card_message(
            "ou_test",
            "om_first",
            collection_id=state.collection_id,
        )

        with self.assertRaisesRegex(WorldInputError, "最新"):
            service.bind_card_message(
                "ou_test",
                "om_old",
                collection_id=state.collection_id,
            )

        replaced = service.bind_card_message(
            "ou_test",
            "om_retry",
            collection_id=state.collection_id,
            replace_existing=True,
        )
        self.assertEqual(replaced.card_message_id, "om_retry")

    def test_legacy_segment_payload_migrates_to_current_editable_description(self) -> None:
        store = FakePendingStore()
        store.pending = {
            "interaction_type": FREE_DESCRIPTION_INTERACTION,
            "payload_json": {
                "collection_id": "legacy_collection",
                "mode": "initial",
                "prompt": "描述世界",
                "segments": [
                    {"segment_id": "s1", "text": "第一段"},
                    {"segment_id": "s2", "text": "第二段"},
                ],
                "source_segments": [
                    {"segment_id": "s1", "text": "第一段"},
                    {"segment_id": "s2", "text": "第二段"},
                ],
                "state": "collecting",
            },
        }
        state = WorldInputCollectionService("app", store).current("ou_test")

        self.assertEqual(state.current_text, "第一段\n\n第二段")
        self.assertEqual(state.revision, 1)
        self.assertEqual(state.revision_history, ())

    def test_segment_limit_and_safety_fast_path_are_enforced(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")

        with self.assertRaisesRegex(WorldInputError, "每次最多补充"):
            service.append(
                "ou_test",
                "设" * (WORLD_SEGMENT_MAX_CHARS + 1),
                collection_id=state.collection_id,
            )
        with self.assertRaisesRegex(WorldInputError, "敏感方向"):
            service.append(
                "ou_test",
                "设计一个以血腥虐杀为核心的世界",
                collection_id=state.collection_id,
            )

    def test_card_uses_multiline_input_and_two_submit_actions(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")

        card = build_world_input_card(state)
        self.assertEqual(
            card["header"]["title"]["content"],
            "创建一局飞书剧本杀",
        )
        form = card["elements"][-1]
        input_component = form["elements"][0]
        button_rows = form["elements"][1:]
        buttons = card_buttons(form)

        self.assertEqual(store.pending["interaction_type"], FREE_DESCRIPTION_INTERACTION)
        self.assertEqual(input_component["input_type"], "multiline_text")
        self.assertEqual(input_component["width"], "fill")
        self.assertEqual(input_component["max_length"], 1000)
        self.assertEqual(input_component["default_value"], "")
        self.assertEqual(card["config"]["width_mode"], "fill")
        self.assertEqual(len(button_rows), 2)
        self.assertTrue(all(row["tag"] == "column_set" for row in button_rows))
        self.assertTrue(all(row["flex_mode"] == "stretch" for row in button_rows))
        self.assertTrue(all(len(row["columns"]) == 1 for row in button_rows))
        self.assertEqual(
            {button["action_type"] for button in buttons}, {"form_submit"}
        )
        self.assertEqual(
            {button["name"] for button in buttons},
            {WORLD_DESCRIPTION_SAVE_ACTION, WORLD_DESCRIPTION_SUBMIT_ACTION},
        )

        state = service.append(
            "ou_test",
            "第一段",
            collection_id=state.collection_id,
        )
        supplement_card = build_world_input_card(state)
        supplement_input = supplement_card["elements"][-1]["elements"][0]
        supplement_copy = json.dumps(supplement_card, ensure_ascii=False)
        self.assertEqual(supplement_input["label"]["content"], "你写的世界描述")
        self.assertEqual(supplement_input["default_value"], "第一段")
        self.assertEqual(
            supplement_card["header"]["title"]["content"],
            "继续完善这个世界",
        )
        self.assertIn("你写的原文", supplement_copy)
        self.assertIn("不是 AI 改写后的故事", supplement_copy)
        self.assertIn("仅保存草稿", supplement_copy)
        self.assertIn("提交这版", supplement_copy)
        self.assertNotIn("tokens", supplement_copy)
        self.assertNotIn("模型上下文", supplement_copy)
        self.assertNotIn("结构化整理", supplement_copy)

        processing = build_world_input_processing_card(
            service.begin_finish_description("ou_test", ["第一段"]).state
        )
        self.assertIn("正在理解", processing["header"]["title"]["content"])
        submitted = build_world_input_submitted_card(
            service.current("ou_test"),
            status="processing",
        )
        self.assertIn("已提交", submitted["header"]["title"]["content"])
        self.assertTrue(
            all(element.get("tag") != "form" for element in submitted["elements"])
        )

    def test_text_finish_phrases_are_deterministic(self) -> None:
        self.assertTrue(is_finish_world_input_text("完成描述"))
        self.assertTrue(is_finish_world_input_text("我写完了。"))
        self.assertFalse(is_finish_world_input_text("我还想继续写"))

    def test_soft_token_budget_compacts_context_but_preserves_raw_segments(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService(
            "app",
            store,
            token_soft_budget=1000,
        )
        state = service.start("ou_test", prompt="描述世界")
        state = service.append(
            "ou_test",
            "设" * 1000,
            collection_id=state.collection_id,
        )

        self.assertTrue(state.needs_compaction)
        started = service.begin_compaction(
            "ou_test",
            collection_id=state.collection_id,
        )
        self.assertTrue(started.should_process)
        self.assertEqual(started.state.state, "compacting")

        compacted = service.apply_compaction(
            "ou_test",
            collection_id=state.collection_id,
            compact_state={
                "world": "测试世界",
                "core_anomaly": "世界设定重复出现",
                "locked_facts": ["保留原始设定"],
            },
        )

        self.assertEqual(compacted.state, "collecting")
        self.assertEqual(compacted.compact_version, 1)
        self.assertEqual(compacted.segments, ())
        self.assertEqual(len(compacted.source_segments), 1)
        self.assertEqual(compacted.total_chars, 1000)
        self.assertIn("测试世界", compacted.model_input_text)
        self.assertEqual(
            compacted.compact_state["source_segment_ids"],
            [compacted.source_segments[0].segment_id],
        )

        card = build_world_input_card(compacted)
        card_copy = json.dumps(card, ensure_ascii=False)
        self.assertIn('"default_value": "' + "设" * 1000 + '"', card_copy)
        self.assertNotIn("结构化整理", card_copy)
        self.assertNotIn("tokens", card_copy)

    def test_editor_replaces_current_text_and_keeps_history_internal(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start(
            "ou_test",
            prompt="描述世界",
            segments=["云上城市，居民交换记忆。"],
        )

        edited = service.save_description(
            "ou_test",
            ["海底城市，居民交换梦境。"],
            action_token="edit-1",
            collection_id=state.collection_id,
        )
        repeated = service.save_description(
            "ou_test",
            ["海底城市，居民交换梦境。"],
            action_token="edit-1",
            collection_id=state.collection_id,
        )

        self.assertEqual(edited.current_text, "海底城市，居民交换梦境。")
        self.assertEqual(edited.revision_history, ("云上城市，居民交换记忆。",))
        self.assertEqual(repeated.revision, edited.revision)
        card_copy = json.dumps(build_world_input_card(edited), ensure_ascii=False)
        self.assertIn("海底城市，居民交换梦境。", card_copy)
        self.assertNotIn("云上城市，居民交换记忆。", card_copy)
        self.assertNotIn("revision_history", card_copy)
        self.assertNotIn("segment_id", card_copy)

    def test_clear_story_preserves_previous_version_only_in_internal_history(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start(
            "ou_test",
            prompt="描述世界",
            segments=["云上城市，居民交换记忆。"],
        )

        cleared = service.clear_story(
            "ou_test",
            action_token="reset-story",
            collection_id=state.collection_id,
        )

        self.assertEqual(cleared.current_text, "")
        self.assertEqual(cleared.revision_history, ("云上城市，居民交换记忆。",))
        card_copy = json.dumps(build_world_input_card(cleared), ensure_ascii=False)
        self.assertNotIn("云上城市，居民交换记忆。", card_copy)
        self.assertIn("当前故事已经清空", card_copy)

    def test_legacy_multi_field_form_is_combined_but_current_story_is_capped_at_1000(self) -> None:
        parts = world_description_parts_from_form(
            {
                "world_description_2": "第三部分",
                "world_description_0": "第一部分",
                "world_description_1": "第二部分",
            }
        )
        self.assertEqual(parts, ["第一部分", "第二部分", "第三部分"])

        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")
        with self.assertRaisesRegex(WorldInputError, "最多 1000"):
            service.save_description(
                "ou_test",
                ["设" * 1000, "定"],
                collection_id=state.collection_id,
            )

        short = service.save_description(
            "ou_test",
            ["第一段", "第二段"],
            collection_id=state.collection_id,
        )
        short_form = build_world_input_card(short)["elements"][-1]
        short_inputs = [
            element for element in short_form["elements"] if element["tag"] == "input"
        ]
        self.assertEqual(len(short_inputs), 1)
        self.assertEqual(short_inputs[0]["default_value"], "第一段\n\n第二段")

    def test_overlong_legacy_story_is_preserved_read_only_until_rewritten(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start(
            "ou_test",
            prompt="描述世界",
            segments=["设" * 1000, "旧稿补充"],
        )

        card = build_world_input_card(state)
        card_copy = json.dumps(card, ensure_ascii=False)
        form = card["elements"][-1]
        editor = next(element for element in form["elements"] if element["tag"] == "input")

        self.assertIn("旧草稿超过了当前 1000 字上限", card_copy)
        self.assertIn("旧稿补充", card_copy)
        self.assertEqual(editor["default_value"], "")
        self.assertIn("整理", editor["label"]["content"])

    def test_editing_compacted_description_invalidates_old_compaction(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store, token_soft_budget=1000)
        state = service.start("ou_test", prompt="描述世界", segments=["设" * 1000])
        compacting = service.begin_compaction(
            "ou_test", collection_id=state.collection_id
        ).state
        compacted = service.apply_compaction(
            "ou_test",
            collection_id=state.collection_id,
            compact_state={"world": "旧整理"},
        )

        edited = service.save_description(
            "ou_test",
            ["新的完整世界描述"],
            collection_id=compacted.collection_id,
        )

        self.assertIsNone(edited.compact_state)
        self.assertEqual(edited.compact_version, 0)
        self.assertEqual(edited.current_text, "新的完整世界描述")

    def test_compaction_failure_can_restore_all_uncompressed_segments(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService(
            "app", store, token_soft_budget=1000
        )
        state = service.start("ou_test", prompt="描述世界")
        state = service.append(
            "ou_test", "设" * 1000, collection_id=state.collection_id
        )
        compacting = service.begin_compaction(
            "ou_test", collection_id=state.collection_id
        ).state

        restored = service.restore("ou_test", compacting)

        self.assertEqual(restored.state, "collecting")
        self.assertEqual(len(restored.segments), 1)
        self.assertEqual(len(restored.source_segments), 1)
        compacting_card = build_world_input_compacting_card(compacting)
        compacting_copy = json.dumps(compacting_card, ensure_ascii=False)
        self.assertIn("正在帮你整理", compacting_card["header"]["title"]["content"])
        self.assertIn("这张卡会自动恢复", compacting_copy)
        self.assertNotIn("软预算", compacting_copy)
        self.assertNotIn("tokens", compacting_copy)

    def test_finish_can_force_compaction_before_context_hard_block(self) -> None:
        store = FakePendingStore()
        service = WorldInputCollectionService("app", store)
        state = service.start("ou_test", prompt="描述世界")
        state = service.append(
            "ou_test", "第一段", collection_id=state.collection_id
        )
        processing = service.begin_finish(
            "ou_test", collection_id=state.collection_id
        ).state

        forced = service.force_compaction_for_finish(
            "ou_test", collection_id=processing.collection_id
        )

        self.assertTrue(forced.should_process)
        self.assertEqual(forced.state.state, "compacting")
        blocked = service.mark_context_blocked("ou_test", forced.state)
        self.assertEqual(blocked.state, "context_blocked")
        error = WorldInputContextLimitError(230000, 224000)
        blocked_card = json.dumps(
            build_world_input_submitted_card(blocked, status="context_limit"),
            ensure_ascii=False,
        )
        self.assertIn("内容太多", str(error))
        self.assertNotIn("230000", str(error))
        self.assertNotIn("tokens", blocked_card)
        self.assertNotIn("豆包", blocked_card)
        self.assertNotIn("模型", blocked_card)


if __name__ == "__main__":
    unittest.main()
