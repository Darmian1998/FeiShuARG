from __future__ import annotations

import json
import sys

from .application.creation import WorldCreationService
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
    service = WorldCreationService(settings, store)
    store.cancel_world_drafts(player.open_id)

    service.start_template(player.open_id)
    service.continue_draft(player.open_id, "进入配置")
    template_call = service.continue_draft(
        player.open_id,
        """人数：3
游戏篇幅：标准
不要出现：恐怖、血腥、现实隐私
场景图片：开""",
    )
    template_reply = template_call
    service.cancel(player.open_id)

    free_first = service.start_free(
        player.open_id,
        "一座废弃海底研究站突然收到来自未来的求救信号，想要科幻轻悬疑。",
    )
    free_second = free_first
    called_replies = [template_call, free_first]
    if not free_first.ready:
        service.continue_draft(player.open_id, "快速补齐")
        free_second = service.continue_draft(
            player.open_id,
            """世界主题：废弃海底研究站
开场事件：研究站收到来自未来的求救信号
玩家身份：海底站唯一醒着的维修员
玩家目标：查清求救信号的来源
核心冲突：打开求救舱可能释放未知感染
世界规则：氧气有限、通信只能向未来发送
失败后果：研究站被永久封锁
最终选择：打开求救舱或者切断信号
氛围：科幻、轻悬疑""",
        )
        free_second = service.continue_draft(
            player.open_id,
            """人数：4
游戏篇幅：标准
不要出现：恐怖、血腥
场景图片：开""",
        )

    usages = [
        reply.usage.total_tokens
        for reply in called_replies
        if reply.usage is not None
    ]
    print(
        json.dumps(
            {
                "template_ready": template_reply.ready,
                "free_ready": free_second.ready,
                "llm_calls": len(usages),
                "known_total_tokens": sum(usages),
                "per_call_tokens": usages,
                "free_preview": free_second.text,
            },
            ensure_ascii=False,
        )
    )
    store.close()


if __name__ == "__main__":
    run()
