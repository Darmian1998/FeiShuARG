import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.feishu import FeishuGateway


class FeishuSingleChatConfigTests(unittest.TestCase):
    @staticmethod
    def _success(*, data=None):
        response = Mock()
        response.success.return_value = True
        response.data = data
        return response

    def test_single_player_chat_disables_sharing_and_restricts_invites(self) -> None:
        create = Mock(
            return_value=self._success(
                data=SimpleNamespace(chat_id="chat_single")
            )
        )
        update = Mock(return_value=self._success())
        gateway = FeishuGateway.__new__(FeishuGateway)
        gateway.client = SimpleNamespace(
            im=SimpleNamespace(
                v1=SimpleNamespace(
                    chat=SimpleNamespace(create=create, update=update)
                )
            )
        )

        chat_id = gateway.create_chat(
            "单人世界",
            ["ou_single"],
            single_player=True,
        )

        self.assertEqual(chat_id, "chat_single")
        request = update.call_args.args[0]
        body = request.request_body
        self.assertEqual(body.add_member_permission, "only_owner")
        self.assertEqual(body.share_card_permission, "not_allowed")
        self.assertEqual(body.edit_permission, "only_owner")
        self.assertEqual(body.membership_approval, "approval_required")

    def test_single_player_guard_reads_actual_user_count(self) -> None:
        get = Mock(
            return_value=self._success(
                data=SimpleNamespace(user_count="1")
            )
        )
        gateway = FeishuGateway.__new__(FeishuGateway)
        gateway.client = SimpleNamespace(
            im=SimpleNamespace(
                v1=SimpleNamespace(chat=SimpleNamespace(get=get))
            )
        )

        self.assertEqual(gateway.get_chat_user_count("chat_single"), 1)
        self.assertEqual(get.call_args.args[0].chat_id, "chat_single")


if __name__ == "__main__":
    unittest.main()
