import unittest
from types import SimpleNamespace

from src.application.identity import IdentityService
from src.feishu import FeishuGateway


class FakeStore:
    def __init__(self, *, scene=None, group_scene=None, draft=None):
        self.scene = scene
        self.group_scene = group_scene
        self.draft = draft

    def private_scene_context(self, open_id):
        return self.scene

    def group_scene_context(self, chat_id, open_id):
        return self.group_scene

    def active_world_draft(self, open_id):
        return self.draft


class FakeGateway:
    def __init__(self, name="廖辉映", *, fail=False, user_count=1):
        self.name = name
        self.fail = fail
        self.user_count = user_count

    def get_user_display_name(self, open_id):
        if self.fail:
            raise RuntimeError("missing permission")
        return self.name

    def get_chat_user_count(self, chat_id):
        return self.user_count


SCENE = {
    "session_id": "s1",
    "title": "失联飞船",
    "role_id": "navigator",
    "game_plan": {
        "player_count": 3,
        "roles": [
            {
                "id": "navigator",
                "name": "导航员",
                "public_identity": "负责航线",
                "secret": "收到未来警告",
                "goal": "决定是否改道",
            }
        ]
    },
}


class IdentityServiceTests(unittest.TestCase):
    def test_gateway_reads_display_name_by_open_id(self):
        captured = []

        class FakeUserApi:
            def get(self, request):
                captured.append(request)
                return SimpleNamespace(
                    success=lambda: True,
                    data=SimpleNamespace(
                        user=SimpleNamespace(
                            name="廖辉映",
                            nickname=None,
                            en_name=None,
                        )
                    ),
                )

        gateway = FeishuGateway.__new__(FeishuGateway)
        gateway.client = SimpleNamespace(
            contact=SimpleNamespace(
                v3=SimpleNamespace(user=FakeUserApi())
            )
        )

        name = gateway.get_user_display_name("ou_test")

        self.assertEqual(name, "廖辉映")
        self.assertEqual(captured[0].user_id, "ou_test")
        self.assertEqual(captured[0].user_id_type, "open_id")

    def test_lobby_returns_feishu_display_name(self):
        reply = IdentityService(FakeStore(), FakeGateway()).reply(
            open_id="ou_test",
            chat_type="p2p",
        )
        self.assertIn("廖辉映", reply)
        self.assertIn("还没有游戏角色", reply)

    def test_creation_keeps_feishu_name_and_defers_role_assignment(self):
        reply = IdentityService(
            FakeStore(
                draft={
                    "brief_json": {"theme": "时间博物馆"},
                }
            ),
            FakeGateway(),
        ).reply(open_id="ou_test", chat_type="p2p")
        self.assertIn("廖辉映", reply)
        self.assertIn("正在创建《时间博物馆》", reply)
        self.assertIn("开局时分配", reply)

    def test_playing_private_chat_returns_authoritative_role(self):
        reply = IdentityService(FakeStore(scene=SCENE), FakeGateway()).reply(
            open_id="ou_test",
            chat_type="p2p",
        )
        self.assertIn("导航员", reply)
        self.assertIn("收到未来警告", reply)
        self.assertNotIn("廖辉映", reply)

    def test_group_chat_never_reveals_private_role(self):
        reply = IdentityService(FakeStore(scene=SCENE), FakeGateway()).reply(
            open_id="ou_test",
            chat_type="group",
        )
        self.assertIn("私聊", reply)
        self.assertNotIn("导航员", reply)
        self.assertNotIn("未来警告", reply)

    def test_single_game_group_returns_role_without_private_public_split(self):
        single_scene = {
            **SCENE,
            "game_plan": {
                **SCENE["game_plan"],
                "player_count": 1,
            },
        }
        reply = IdentityService(
            FakeStore(group_scene=single_scene),
            FakeGateway(),
        ).reply(
            open_id="ou_test",
            chat_type="group",
            chat_id="chat_single",
        )

        self.assertIn("导航员", reply)
        self.assertIn("你知道的事", reply)
        self.assertNotIn("只有你知道", reply)
        self.assertNotIn("私聊", reply)

    def test_single_private_chat_redirects_role_question_to_game_group(self):
        single_scene = {
            **SCENE,
            "game_plan": {
                **SCENE["game_plan"],
                "player_count": 1,
            },
        }
        reply = IdentityService(
            FakeStore(scene=single_scene),
            FakeGateway(),
        ).reply(open_id="ou_test", chat_type="p2p")

        self.assertIn("游戏群", reply)
        self.assertNotIn("未来警告", reply)

    def test_single_group_identity_stops_when_another_user_was_added(self):
        single_scene = {
            **SCENE,
            "game_plan": {
                **SCENE["game_plan"],
                "player_count": 1,
            },
        }
        reply = IdentityService(
            FakeStore(group_scene=single_scene),
            FakeGateway(user_count=2),
        ).reply(
            open_id="ou_test",
            chat_type="group",
            chat_id="chat_single",
        )

        self.assertIn("暂停", reply)
        self.assertNotIn("未来警告", reply)

    def test_missing_contact_permission_does_not_use_codename_as_name(self):
        reply = IdentityService(FakeStore(), FakeGateway(fail=True)).reply(
            open_id="ou_test",
            chat_type="p2p",
        )
        self.assertIn("暂时没拿到", reply)
        self.assertNotIn("北极星", reply)


if __name__ == "__main__":
    unittest.main()
