# 单机器人多 NPC 呈现技术路线

> 状态：MVP 已实现
> 更新日期：2026-08-21

## 1. 飞书能力边界

企业自建应用通过 `im:message:send_as_bot` 以应用身份发送消息，群聊中的外层发送者仍然是应用机器人 `FeishuARG`。当前官方 OpenAPI 没有提供按消息或按群动态修改企业应用机器人昵称、头像的接口；应用基本信息变更还涉及应用版本发布。

因此 MVP 不尝试让一个机器人在飞书成员列表里临时变成不同名称，也不为每局动态创建新机器人。

参考：[飞书机器人应用配置](https://open.feishu.cn/document/develop-an-echo-bot/faq)。

## 2. MVP 方案

使用一个 `FeishuARG` 发送多种 NPC 角色卡片：

```text
FeishuARG
  └─ 角色卡片
      ├─ 🤖 ECHO 舰载系统（蓝色）
      ├─ 📡 来自未来的信号（紫色）
      └─ 🧑‍🚀 林默舰长（橙色）
```

每张卡片展示：

- NPC 完整名称；
- emoji 头像；
- NPC 专属颜色；
- 一句自然的声音入口；
- 一段只包含一个重点的对话；

公开或私人范围、知识标签、消息类型和场景继续由 Workflow 判断，不展示给玩家。玩家通过卡片标题和声音入口理解是谁、从哪里发声，不阅读后台分类标签。

玩家能够明显区分是谁在说话，同时系统仍只管理一个机器人应用、一套权限和一条事件连接。

## 3. 处理流程

```text
NarrativeAgent
  → speaker_id + text + visibility
  → Workflow 读取 NPC Registry
  → 校验 NPC、场景、可见范围和知识边界
  → Card Renderer
  → Feishu Adapter
  → 群聊或指定玩家私聊
```

Narrative Agent 可以自由决定：

- 在允许的 NPC 中选择谁说话；
- NPC 的具体措辞、情绪和节奏；
- 是否建议配图。

Workflow 必须决定：

- `speaker_id` 是否存在；
- NPC 是否能出现在当前场景；
- NPC 是否允许发公共或私人消息；
- NPC 是否知道本次对话涉及的事实；
- 消息实际发送到哪个群或玩家；
- 是否超过本次调用和图片预算。

## 4. NPC Registry

当前使用代码内固定注册表：

```python
NpcProfile(
    id="echo_system",
    name="ECHO 舰载系统",
    emoji="🤖",
    card_template="blue",
    entrance_cue="舰桥扬声器先响起一声短促的校验音。",
    allowed_scenes={"main", "bridge"},
    allowed_visibility={"public", "private"},
    knowledge_tags={"public_state", "ship_status", "public_clues"},
)
```

其中 `knowledge_tags` 是主要秘密边界。Agent 不能仅靠提示词声称某个 NPC 知道一条秘密；Workflow 必须确认消息需要的知识属于该 NPC。

当前内置：

| speaker_id | 显示名称 | 颜色 | 可见范围 |
|---|---|---|---|
| `echo_system` | 🤖 ECHO 舰载系统 | 蓝色 | 公共、私人 |
| `future_signal` | 📡 七分钟后的导航员 | 紫色 | 公共、私人 |
| `captain_lin` | 🧑‍🚀 林默舰长 | 橙色 | 仅私人 |

## 5. NarrativeAgent 契约

`NarrativeResult` 增加可选字段：

```json
{
  "text": "检测到一段来自七分钟后的导航信号。",
  "visibility": "public",
  "speaker_id": "echo_system",
  "image_brief": null,
  "safety_tags": []
}
```

Agent 只返回 `speaker_id`，不能返回自定义飞书发送者名称、Webhook、App ID 或用户 ID。

如果 `speaker_id` 为空，Workflow 使用普通 `FeishuARG` 系统消息。未知或越权的 speaker 直接拒绝，不自动创造新 NPC。

## 6. 卡片结构

MVP 使用飞书交互式消息卡片：

```json
{
  "header": {
    "template": "blue",
    "title": {
      "tag": "plain_text",
      "content": "🤖 ECHO 舰载系统"
    }
  },
  "elements": [
    {
      "tag": "note",
      "elements": [
        {
          "tag": "plain_text",
          "content": "舰桥扬声器先响起一声短促的校验音。"
        }
      ]
    },
    {
      "tag": "markdown",
      "content": "检测到未知时间信号。"
    }
  ]
}
```

卡片遵循“声音如何出现、谁在说、说了什么”原则。不要加入频道、知识范围、消息类型、说话身份或状态标签等内部信息。NPC 语音作为这张卡片的飞书原生音频回复发送；TTS 使用通用配置，当前 MiMo 渠道的实现见 [MIMO_TTS_INTEGRATION.md](./MIMO_TTS_INTEGRATION.md)。

## 7. 为什么暂不创建多个机器人

### 多个企业应用机器人

每个 NPC 都需要独立应用、App ID、密钥、权限、发布和事件处理，不能根据每局生成的角色临时创建。它会显著增加部署、密钥管理和清理成本。

### 群自定义机器人

飞书自定义机器人可以在群内配置名称和头像，但需要人工在群设置中添加并保存 Webhook，主要适合消息推送，不适合作为每局动态创建、接收玩家行动的 NPC。

参考：[使用自定义机器人发送卡片](https://open.feishu.cn/document/common-capabilities/message-card/getting-started/send-message-cards-with-a-custom-bot?lang=zh-CN)。

### 真实用户账号

系统不能冒充真实参与者发言。即使使用用户授权，也必须由真实用户明确授权，不能把普通玩家账号当作可控 NPC。

## 8. 后续升级：NPC Bot Pool

只有在用户测试明确证明“外层发送者名称不同”是核心体验时，才考虑预先创建少量独立机器人：

```text
NPC Bot Pool
├─ 舰载系统
├─ 档案管理员
├─ 神秘信号
└─ 世界旁白
```

这些 Bot 是提前创建和审核的固定身份，由 Orchestrator 分配给不同 GamePlan 角色，不是每局动态创建。

升级前必须满足：

- 单机器人卡片方案已经稳定；
- 角色身份差异被用户评为核心体验；
- 有安全的多密钥管理；
- 多机器人事件路由和幂等已经设计；
- 清理时能移除所有 NPC Bot；
- 不会把一个 Bot 的私人上下文带入另一局。

## 9. 当前代码

```text
src/npc.py
NPC 注册表、展示名称、声音性别、TTS 音色与语气

src/cards.py
    NPC 卡片渲染

src/agents/narrative_agent.py
    NarrativeResult.speaker_id

src/feishu.py
    send_npc_card

src/application/deployment.py
    世界开场和广播使用不同 NPC 卡片

src/providers/tts.py
TTS 流式合成、语速调整与 Opus 转码

src/application/voice_delivery.py
    把语音回复到对应 NPC 卡片并登记资源
```

当前世界已经真实发送两张 NPC 卡片，后续新世界会默认使用该呈现方式。
