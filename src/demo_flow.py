from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from .cards import build_role_card
from .config import Settings
from .feishu import FeishuGateway
from .gameplan import load_compiled_world
from .store import Store


def deploy_single_player_world() -> str:
    settings = Settings.load()
    store = Store(settings)
    gateway = FeishuGateway(settings)
    content_root = Path(__file__).resolve().parents[1] / "content"
    plan = load_compiled_world(
        content_root / "world_briefs" / "echo_ship_single_v1.json",
        content_root / "world_templates" / "three_act_mystery_v1.json",
        content_root / "echo_ship_single.json",
    )
    player = store.latest_consented_player()
    if player is None:
        raise RuntimeError("没有已同意的测试玩家，请先私聊机器人发送“加入游戏 代号”")

    session_id = uuid4().hex
    short_id = session_id[-6:]
    store.create_session(session_id, player.open_id, plan["title"], plan)

    chat_id = gateway.create_chat(
        f"【ARG测试】回声号事故调查组-{short_id}", [player.open_id]
    )
    store.record_resource(session_id, "chat", chat_id, {"temporary": True})
    gateway.send_text("chat_id", chat_id, plan["public_intro"])
    if settings.image_enabled:
        image_path = Path(settings.scene_image)
        if not image_path.is_absolute():
            image_path = Path(__file__).resolve().parents[1] / image_path
        image_key = gateway.upload_message_image(image_path)
        message_id = gateway.send_image("chat_id", chat_id, image_key)
        store.record_resource(
            session_id,
            "scene_image_message",
            message_id,
            {"image_key": image_key, "source": str(image_path)},
        )

    role = plan["roles"][0]
    gateway.send_card(
        "open_id",
        player.open_id,
        build_role_card(
            world_title=plan["title"],
            role_name=role["name"],
            public_identity=role["public_identity"],
            secret=role["secret"],
            goal=role["goal"],
            starting_scene=plan["presentation"]["scene_name"],
        ),
    )

    clue = plan["clues"][0]
    document_id = gateway.create_document(
        f"【ARG测试】{clue['title']}-{short_id}",
        f"飞书异界测试会话：{session_id}\n\n{clue['content']}",
    )
    store.record_resource(session_id, "docx", document_id, {"temporary": True})
    gateway.grant_document_view(document_id, player.open_id)
    document_url = gateway.get_document_url(document_id)
    store.record_resource(
        session_id,
        "doc_permission",
        f"{document_id}:{player.open_id}",
        {"document_id": document_id, "open_id": player.open_id},
    )

    gateway.send_text("chat_id", chat_id, plan["group_broadcast"])
    gateway.send_text(
        "open_id",
        player.open_id,
        "🔓 线索到手：《来自未来的航行日志》\n点这里看：" + document_url,
    )
    store.set_session_status(session_id, "running")
    store.close()
    print(
        json.dumps(
            {"session_id": session_id, "chat_id": chat_id, "document_id": document_id},
            ensure_ascii=False,
        )
    )
    return session_id


if __name__ == "__main__":
    deploy_single_player_world()
