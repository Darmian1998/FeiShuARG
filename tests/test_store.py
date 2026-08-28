from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from src.store import Store


class StoreTests(unittest.TestCase):
    def test_owned_connection_is_pinged_with_reconnect_enabled(self) -> None:
        store = Store.__new__(Store)
        store._owns_connection = True
        store.connection = MagicMock()

        store.ensure_connection()

        store.connection.ping.assert_called_once_with(reconnect=True)

    def test_injected_test_connection_is_not_reconnected(self) -> None:
        store = Store.__new__(Store)
        store._owns_connection = False
        store.connection = MagicMock()

        store.ensure_connection()

        store.connection.ping.assert_not_called()

    def test_registration_is_idempotent(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        store = Store(connection=connection)
        first = store.register_player("ou_test", "北极星")
        second = store.register_player("ou_test", "灯塔")
        self.assertTrue(first.consented)
        self.assertEqual(second.codename, "灯塔")
        sql = cursor.execute.call_args.args[0]
        self.assertIn("ON DUPLICATE KEY UPDATE", sql)

    def test_incoming_message_claim_is_idempotent(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        store = Store(connection=connection)

        cursor.execute.side_effect = [1]
        self.assertTrue(store.claim_incoming_message("om_1", "ou_test"))

        cursor.execute.side_effect = [0, 0]
        self.assertFalse(store.claim_incoming_message("om_1", "ou_test"))

    def test_player_scene_update_requires_one_active_assignment(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.execute.return_value = 1
        store = Store(connection=connection)

        store.update_player_scene("session1", "ou_test", "archive")

        params = cursor.execute.call_args.args[1]
        self.assertEqual(params, ("archive", "session1", "ou_test"))

    def test_system_role_is_scoped_by_app_and_user(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        store = Store(connection=connection)
        cursor.fetchone.return_value = {"role": "admin"}

        self.assertEqual(store.system_role("cli_test", "ou_test"), "admin")
        params = cursor.execute.call_args.args[1]
        self.assertEqual(params, ("cli_test", "ou_test"))

    def test_history_cleanup_is_logical_delete(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        store = Store(connection=connection)
        cursor.execute.side_effect = [2, 3, 1]

        result = store.logical_delete_user_history("cli_test", "ou_test")

        self.assertEqual(result["dialog_memory"], 2)
        self.assertEqual(result["world_drafts"], 3)
        self.assertEqual(result["pending_interactions"], 1)
        sql_calls = [call.args[0] for call in cursor.execute.call_args_list[-3:]]
        self.assertTrue(all("deleted_at" in sql for sql in sql_calls))
        connection.commit.assert_called_once()

    def test_dialog_memory_can_be_cleared_without_deleting_drafts(self) -> None:
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.execute.return_value = 2
        store = Store(connection=connection)

        count = store.clear_dialog_memory("cli_test", "ou_test")

        self.assertEqual(count, 2)
        sql = cursor.execute.call_args.args[0]
        self.assertIn("UPDATE dialog_memory", sql)
        self.assertNotIn("world_drafts", sql)


if __name__ == "__main__":
    unittest.main()
