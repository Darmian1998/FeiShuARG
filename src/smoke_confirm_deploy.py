from __future__ import annotations

import json
import sys

from .application.creation import WorldCreationService
from .application.world_orchestrator import WorldCreationOrchestrator
from .config import Settings
from .store import Store


def run() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    settings = Settings.load()
    store = Store(settings)
    player = store.latest_consented_player()
    if player is None:
        raise SystemExit("没有已登记玩家")
    creation = WorldCreationService(settings, store)
    creation.cancel(player.open_id)
    creation.start_template(player.open_id)
    creation.continue_draft(player.open_id, "进入配置")
    preview = creation.continue_draft(
        player.open_id,
        """人数：3
游戏篇幅：标准
不要出现：恐怖、血腥、现实隐私
场景图片：开""",
    )
    if not preview.ready:
        raise RuntimeError("模板草稿没有进入 ready")
    result = WorldCreationOrchestrator(settings, store).confirm(player.open_id)
    print(
        json.dumps(
            {
                "session_id": result.deployment.session_id,
                "chat_id": result.deployment.chat_id,
                "document_id": result.deployment.document_id,
                "used_llm": result.used_llm,
                "llm_tokens": result.llm_tokens,
            },
            ensure_ascii=False,
        )
    )
    store.close()


if __name__ == "__main__":
    run()
