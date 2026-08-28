import json
import unittest
from unittest.mock import MagicMock

from src.store import Store


class DialogMemoryTests(unittest.TestCase):
    def test_reads_only_requested_recent_messages(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        store = Store(connection=connection)
        cursor.fetchone.return_value = {
            "messages_json": json.dumps(
                [
                    {"role": "user", "content": "一"},
                    {"role": "assistant", "content": "二"},
                    {"role": "user", "content": "三"},
                ],
                ensure_ascii=False,
            )
        }
        messages = store.dialog_memory(
            "cli_test", "ou_test", "lobby", max_messages=2
        )
        self.assertEqual([item["content"] for item in messages], ["二", "三"])
        self.assertEqual(
            cursor.execute.call_args.args[1],
            ("cli_test", "ou_test", "lobby"),
        )


if __name__ == "__main__":
    unittest.main()
