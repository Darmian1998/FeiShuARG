# FeishuARG LLM Agent 架构

> 状态：MVP 设计基线 v0.1
> 更新日期：2026-08-21
> 核心约定：只有直接与语言模型交互、拥有独立提示词和输入输出契约的组件才称为 Agent。

## 1. 结论

MVP 设置三个 LLM Agent：

1. `WorldCompilerAgent`：开局时把发起人的需求编译成结构化 `GamePlanDraft`。
2. `NarrativeAgent`：运行期生成公共广播、私人反馈、NPC 对话、提示、结局，以及可选的图片描述。
3. `IntentRouterAgent`：在确定性快速通道无法覆盖自然表达时，用最小输入返回意图标签。它同时支持大厅问答和创建阶段，但不生成用户回复。

飞书入口、消息路由、状态机、校验器、图片模型适配器、SQLite Store 和飞书 OpenAPI 适配器都不是 Agent。它们是普通、可测试的确定性代码。

## 2. 总体结构

Agent 哪些部分可以自由决定、哪些必须进入工作流，见 [AGENT_WORKFLOW_BOUNDARIES.md](./AGENT_WORKFLOW_BOUNDARIES.md)。

Narrative Agent 选择 NPC、Workflow 校验并渲染角色卡片的路线见 [NPC_PRESENTATION_TECH_ROUTE.md](./NPC_PRESENTATION_TECH_ROUTE.md)。

Narrative Agent 在私聊中的限定范围和单次调用策略见 [PRIVATE_SCENE_SCOPE.md](./PRIVATE_SCENE_SCOPE.md)。

```mermaid
flowchart LR
    F[飞书消息/卡片事件] --> G[Feishu Gateway]
    G --> O[Application Orchestrator]
    O <--> R[Deterministic Runtime]
    R <--> DB[(SQLite)]

    O --> W[WorldCompilerAgent]
    O --> N[NarrativeAgent]
    O --> T[IntentRouterAgent]
    O --> I[Image Provider]

    R --> A[Feishu Adapter]
    A --> F
```

边界原则：

- Agent 不持有飞书凭证，不直接调用建群、消息、文档或权限接口。
- Agent 不直接读写 SQLite，也不能提交权威状态。
- 所有 Agent 调用都由 `Application Orchestrator` 发起。
- Runtime 只接受白名单命令，并在状态提交后向 Narrative Agent 提供最小可见投影。
- 图片模型是 `Image Provider`，不是 LLM Agent。

### 2.1 IntentRouterAgent

IntentRouterAgent 不替代确定性路由。高频产品问题、明确命令、明显外部请求和明确场景行动仍由代码直接处理。创建流程中的口语、省略和近义表达无法安全确定时，才调用独立的 Mini 模型。

它只接收当前阶段、截断后的用户消息和少量相关对话，不接收角色秘密或线索正文。输出是白名单短标签、置信度和可选的多人数量，不能生成用户可见正文。大厅标签由代码映射到产品回答；创建标签只能提出继续、修改、提问、取消、单人或多人。

它可以提出“打开模板选择”“开始自由创作”或“退出当前游戏”。Workflow 会结合阶段和更高置信度门槛决定是否接受。创建阶段的“继续”只能按状态机进入下一步；退出动作只在 playing 阶段生效，并由确定性代码完成权限、群成员和角色状态处理。真正创建资源、重置和清理没有模型执行入口。

IntentRouterAgent 使用 `LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428`，关闭 thinking，输出上限 24 tokens。NarrativeAgent 和 WorldCompilerAgent 继续使用 `LLM_MODEL`，两类额度和用途可以独立调整。

分类结果按阶段和标准化问法保存在本机缓存中。置信度低于 0.75 时按 unclear 处理，不让模型猜测。完整规则见 [USER_QUESTION_BOUNDARIES.md](./USER_QUESTION_BOUNDARIES.md)。

相同缓存键的并发分类使用 single-flight 合并，避免用户快速重复发送时同时产生多次模型调用。`game_modes` 只代表创建方式，`template_catalog` 专门代表询问实际模板目录。

## 3. WorldCompilerAgent

WorldBrief、固定玩法模板、完整脚本和规则绑定的详细设计见 [WORLD_COMPILATION.md](./WORLD_COMPILATION.md)。

### 3.1 触发时机

只在以下场景调用：

- 发起人确认开局；
- 发起人明确要求重新生成世界；
- 首次生成结果校验失败后进行一次受约束修复。

普通玩家消息不会触发它。

### 3.2 输入

```json
{
  "theme": "失联飞船",
  "content_scale": "standard",
  "player_count": 3,
  "content_boundaries": ["不要恐怖", "不要现实隐私"],
  "game_skeleton": "three_act_light_mystery_v1"
}
```

输入只能包含本局创作需要的信息，不包含玩家真实工作文档、历史聊天、日历内容或其他私人资料。

### 3.3 输出

输出为经过 Pydantic 校验的 `GamePlanDraft`，至少包含：

- 三幕结构；
- 角色公开信息、秘密和目标；
- 线索与依赖；
- 场景与进入条件；
- 定时事件；
- 结局候选；
- 内容安全标签；
- 清理计划。

该输出仍然只是候选设计。代码必须继续检查角色数量、ID 唯一性、线索可达性、公私字段隔离、结局条件白名单和资源清理动作。

### 3.4 失败策略

1. 第一次结构化输出失败：向同一 Agent 提供校验错误，允许修复一次。
2. 第二次仍失败：退回内置的固定“失联飞船”模板。
3. 任何失败都不能让 Agent 绕过 Validator 或直接创建飞书资源。

## 4. NarrativeAgent

Narrative Agent 统一负责运行期语言生成，不为 NPC、提示和结局分别建立 Agent。不同能力通过 `task` 区分：

```text
public_broadcast
private_reply
npc_dialogue
hint
ending
action_parse
```

### 4.1 输入

```json
{
  "task": "private_reply",
  "committed_event": {
    "type": "clue_unlocked",
    "clue_id": "C01"
  },
  "visible_state": {
    "phase": "act_2",
    "stability": 61,
    "public_clues": []
  },
  "viewer_context": {
    "role_id": "navigator",
    "private_clues": ["C01"]
  }
}
```

关键点是 `committed_event`：Runtime 先验证并提交动作，Narrative Agent 只能描述已经发生的变化。

### 4.2 输出

```json
{
  "text": "🔎 你把日志签名核对了三遍——没错，就是你的密钥。但它来自七分钟后。",
  "image_brief": null,
  "visibility": "private",
  "safety_tags": []
}
```

输出要求：

- 使用自然的简体中文聊天语气，避免翻译腔和报告腔；
- 每条消息使用 0～2 个贴合语义的 emoji；
- 公共输出不能包含任何角色秘密；
- 私人输出只包含当前接收者有权看到的字段；
- 不声称执行了尚未提交的状态变化；
- 图片描述可以与正文在同一次 LLM 调用中返回，避免额外语言模型调用。

### 4.3 自然语言动作

明确命令由代码解析，不调用 LLM：

```text
ping
加入游戏 北极星
调查 航行日志
选择 改道
当前状态
```

只有规则解析失败的自由表达才使用 `action_parse`：

```json
{
  "task": "action_parse",
  "text": "我想去驾驶舱看看",
  "allowed_actions": ["investigate", "enter", "reveal", "choose"],
  "allowed_targets": ["bridge", "medical_bay"]
}
```

解析结果仍需 Runtime 校验。为了控制 token，`action_parse` 成功后可以使用确定性确认文案；只有关键剧情节点才再调用一次 Narrative Agent 生成叙事。

## 5. 非 Agent 组件

### 5.1 Feishu Gateway

- 接收长连接事件；
- 提取 `event_id`、`open_id`、`chat_id` 和 `message_id`；
- 验证消息类型并完成事件去重；
- 将内部结果发送回飞书。

它不包含世界生成提示词和叙事逻辑。

### 5.2 Application Orchestrator

- 判断请求是否需要 LLM；
- 构造最小上下文投影；
- 调用 Agent、Runtime 和 Adapter；
- 控制超时、重试、降级和调用预算。

它是普通应用服务，不自行生成内容。

### 5.3 Deterministic Runtime

负责唯一真相：阶段、位置、线索、世界变量、权限、定时事件和结局条件。任何 Agent 输出都不能直接写入这些字段。

### 5.4 Validator 与 Projection

- Validator 校验 GamePlan、白名单命令和状态转换；
- Projection 根据接收者生成公共或私人视图；
- 秘密隔离必须靠字段投影，而不是只靠提示词提醒模型。

### 5.5 Image Provider

图片生成代码接收 GamePlan 中的图片描述，调用图片服务并返回本地文件。当前已经接好火山 Seedream；想换其他服务，可以修改 `src/providers/image_generation.py`，业务流程不需要跟着改。

```dotenv
ARK_IMAGE_GENERATION_ENABLED=true
```

固定模板使用随项目提供的场景素材；自由创建在全局开关和每局图片偏好同时开启时调用 Image Provider。关闭图片或生成失败时，文字流程继续运行，不阻塞状态提交。

### 5.6 Feishu Adapter 与 SQLite Store

- Adapter 封装消息、群聊、群成员、文档、权限和清理接口；
- Store 保存玩家、Session、行动日志和资源注册表；
- 两者都不调用 LLM。

## 6. 多用户状态隔离

多人游戏必须同时隔离租户、游戏会话、玩家和信息可见级别。任何事件进入系统后，都先解析为不可伪造的作用域：

```text
tenant_key
    + session_id
    + actor_open_id
    + channel_id
    + visibility
```

其中 `tenant_key`、`open_id` 和 `chat_id` 必须来自飞书事件本身，不能接受玩家在消息正文中自行指定。

### 6.1 四层隔离

| 隔离层 | 作用 |
|---|---|
| 租户隔离 | 不同飞书组织的数据、玩家和资源不能互相访问 |
| Session 隔离 | 同一租户内同时运行的不同游戏互不影响 |
| 玩家隔离 | 同一局内每名玩家只能看到自己的角色、秘密、背包和私人线索 |
| 可见级别隔离 | 公共、玩家私人、发起人控制信息和系统内部信息使用不同数据投影 |

建议定义固定可见级别：

```text
public
private
host_only
system_only
```

Agent 输入中禁止出现 `system_only` 字段。公共 Narrative 调用只能使用 `public` 投影；私人调用只能额外加入当前玩家自己的 `private` 投影。

### 6.2 SQLite 数据作用域

建议使用以下表，而不是把所有状态放进一个 Session JSON：

```text
tenants
players
sessions
session_players
game_states
private_states
actions
events
resources
message_history
```

关键关系：

```text
players            PRIMARY KEY (tenant_key, open_id)
sessions           PRIMARY KEY (tenant_key, session_id)
session_players    PRIMARY KEY (tenant_key, session_id, open_id)
game_states        PRIMARY KEY (tenant_key, session_id)
private_states     PRIMARY KEY (tenant_key, session_id, open_id)
events             UNIQUE      (tenant_key, event_id)
resources          INDEX       (tenant_key, session_id, resource_type)
message_history    INDEX       (tenant_key, session_id, viewer_open_id)
```

`game_states` 只保存公共权威状态；角色秘密、私人线索和个人目标进入 `private_states`。代码不能通过一次普通查询把全体玩家的私人状态交给 Narrative Agent。

### 6.3 Session 定位

群聊事件通过 `chat_id → session_id` 的资源映射定位游戏，不能使用“该玩家最近参与的游戏”进行猜测。

机器人私聊存在歧义：同一玩家可能同时参加多局游戏。处理规则为：

1. 玩家只有一局活跃游戏时自动定位；
2. 玩家有多局活跃游戏时返回 Session 选择卡；
3. 卡片回调携带服务端签名的短期 `session_ref`；
4. 不接受玩家在文本中直接提交任意 `session_id`。

MVP 可以暂时限制“一名玩家同时只有一局 running Session”，但数据库和接口仍保留完整复合键。

### 6.4 Viewer Projection

Runtime 在调用 Narrative Agent 前必须生成接收者视图：

```python
ViewerContext(
    tenant_key=tenant_key,
    session_id=session_id,
    viewer_open_id=open_id,
    public_state=project_public_state(session),
    private_state=project_private_state(session, open_id),
)
```

禁止采用以下方式：

```python
# 错误：先把所有秘密交给模型，再提示它不要泄露
narrative_agent.invoke(full_game_plan, all_private_states)
```

正确方式是模型从未收到其他玩家的秘密。提示词安全检查只是第二层防护，字段投影才是主要边界。

### 6.5 LangChain 上下文隔离

- 不使用全局 Conversation Memory；
- 不在 Agent 实例上保存当前玩家或当前 Session；
- 每次 `invoke`/`ainvoke` 显式传入 `ViewerContext`；
- 如果启用 LangChain 缓存，缓存键必须包含 Agent 类型、提示词版本、`tenant_key`、`session_id`、可见级别和 viewer 标识；
- 私人结果不能进入公共缓存；
- LangSmith 或其他 tracing 中默认对 `open_id`、秘密和文档内容做脱敏；
- Agent 原始响应不得作为其他玩家的上下文复用。

Agent 对象可以复用，玩家上下文不能复用。

### 6.6 并发与幂等

同一 Session 内的状态转换串行提交，不同 Session 可以并行运行。

建议使用：

- `event_id` 唯一约束避免重复处理飞书回调；
- `state_version` 乐观锁避免两个玩家同时覆盖状态；
- 每个 Session 独立事务或轻量锁，不使用全局游戏锁；
- 状态提交和 action 记录处于同一数据库事务；
- 飞书资源创建使用稳定的 `client_token` 或内部幂等键；
- Agent 可以在事务外调用，但提交前必须重新检查 `state_version`；
- 重试 Narrative 调用不能重复提交玩家动作。

推荐流程：

```text
收到事件
  → event_id 去重
  → 根据 chat_id/session_ref 定位 Session
  → 校验玩家属于该 Session 且已同意
  → 读取 state_version
  → 校验动作
  → 事务提交状态和 action
  → 生成 Viewer Projection
  → 调用 Narrative Agent
  → 向指定群或指定玩家发送结果
```

### 6.7 必测边界

- 玩家 A 无法通过私聊或群聊获取玩家 B 的秘密；
- 两局游戏使用相同角色 ID 时仍完全隔离；
- 同一玩家加入两局游戏时不会把私聊动作路由到错误 Session；
- 重复回调不会重复解锁线索、创建群或授予权限；
- 两名玩家同时行动不会丢失其中一个状态变化；
- 公共 Narrative 输入中不出现任何 `private_states` 字段；
- LLM 缓存不会把一名玩家的私人结果返回给另一名玩家；
- 清理操作只处理当前 `tenant_key + session_id` 注册的资源。

## 7. LangChain 接入设计

当前火山方舟模型选型、兼容性测试和额度保护见 [VOLCENGINE_LLM_INTEGRATION.md](./VOLCENGINE_LLM_INTEGRATION.md)。

LangChain 只作为模型适配和结构化输出层，不负责游戏编排和权威状态。

### 7.1 依赖

计划使用：

```text
langchain
langchain-openai
pydantic
```

如果模型服务兼容 OpenAI Chat Completions，可通过 `ChatOpenAI(base_url=...)` 接入。需要供应商特有字段或能力时，应改用对应的 LangChain Provider 包，不依赖未标准化响应字段。

### 7.2 配置

```dotenv
LLM_PROVIDER=openai
LLM_MODEL=replace_me
LLM_BASE_URL=https://example.com/v1
LLM_API_KEY=replace_me
LLM_TIMEOUT_SECONDS=20
LLM_MAX_RETRIES=2
```

真实 API Key 只保存在本地环境或密钥管理服务中，不进入仓库、日志、Agent 输入或 Session 数据。

### 7.3 模型工厂

```python
from langchain_openai import ChatOpenAI


def create_chat_model(settings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
```

Orchestrator 依赖抽象的模型接口，具体 Provider 由工厂选择，避免业务代码绑定某一家模型。

### 7.4 结构化输出

```python
from pydantic import BaseModel, Field


class NarrativeResult(BaseModel):
    text: str = Field(max_length=600)
    image_brief: str | None = None
    visibility: str
    safety_tags: list[str] = []


model = create_chat_model(settings)
narrative_model = model.with_structured_output(
    NarrativeResult,
    include_raw=True,
)
result = narrative_model.invoke(messages)

if result["parsing_error"] is not None:
    return deterministic_fallback(event)

output = result["parsed"]
```

`WorldCompilerAgent` 使用 `GamePlanDraft` Schema；`NarrativeAgent` 使用 `NarrativeResult` 或 `ActionProposal` Schema。`include_raw=True` 便于记录解析错误和 token 使用情况，但原始响应不能直接发给玩家。

### 7.5 不使用工具循环

MVP 不使用 `create_agent`、LangGraph 或让 LLM 自主循环调用工具。原因：

- 飞书资源操作必须由 Runtime 校验；
- 工具循环会增加 token、延迟和幂等复杂度；
- 当前只有两个清晰、单次输入输出的 LLM 边界；
- 失败降级比自主重试更容易测试和演示。

如果未来出现需要多步推理的世界编译任务，再单独评估 LangGraph，而不是提前引入。

## 8. 调用路由

| 请求 | 是否调用 LLM | 处理路径 |
|---|---:|---|
| `ping` | 否 | Gateway → 固定回复 |
| 报名 | 否 | Orchestrator → Store → 固定回复 |
| 当前状态 | 否 | Runtime Projection → 固定格式化 |
| 发起人开局 | 是 | WorldCompilerAgent → Validator → Runtime → Feishu Adapter |
| 明确玩家动作 | 通常一次 | Runtime 提交 → NarrativeAgent → Feishu Adapter |
| 自由语言动作 | 最多两次 | NarrativeAgent/action_parse → Runtime → 必要时叙事 |
| 世界事件图片 | 不额外调用 LLM | NarrativeAgent 同时返回 image brief → Image Provider |
| 结局 | 一次 | Runtime 最终快照 → NarrativeAgent/ending |
| 清理 | 否 | Resource Registry → Feishu Adapter |

## 9. Token 与延迟控制

- 不做 Agent 之间的自由对话或链式讨论；
- 普通产品问答和运行期事件默认最多一次 LLM 调用；创建阶段的自由剧情修改最多使用一次 Mini 分类和一次 Lite 提取；
- 明确命令、状态查询、权限操作和清理不调用 LLM；
- 只传当前事件和最小状态投影，不传完整聊天历史；
- 公共提示词与固定游戏骨架保持稳定，便于模型侧缓存；
- GamePlan 校验失败最多修复一次；
- 图片描述与叙事正文合并为一次结构化输出；
- 记录输入 token、输出 token、延迟、解析失败和降级次数；
- 超过本局预算后自动使用固定叙事模板。

## 10. 降级策略

| 故障 | 降级方式 |
|---|---|
| World Compiler 超时 | 使用固定“失联飞船”模板 |
| GamePlan Schema 错误 | 修复一次，仍失败则固定模板 |
| Narrative Agent 超时 | 使用事件类型对应的聊天式模板 |
| 结构化输出解析失败 | 丢弃原始输出，使用固定模板 |
| 图片生成失败 | 继续发送文字，不回滚状态 |
| 飞书发送失败 | 保留已提交状态和资源记录，幂等重试发送 |

LLM 失败不能影响 Runtime 的状态一致性。

## 11. 目标代码结构

```text
src/
├─ gateway/
│  └─ feishu_events.py
├─ application/
│  └─ orchestrator.py
├─ runtime/
│  ├─ state_machine.py
│  ├─ validator.py
│  └─ projections.py
├─ agents/
│  ├─ world_compiler.py
│  └─ narrative.py
├─ providers/
│  ├─ llm.py
│  └─ image.py
├─ adapters/
│  └─ feishu.py
└─ store/
   └─ sqlite.py
```

## 12. 实施顺序

1. 从当前 `main.py` 中抽出 Gateway、Orchestrator、Runtime 和 Adapter。
2. 定义 `GamePlanDraft`、`NarrativeResult` 和 `ActionProposal` Pydantic Schema。
3. 增加 LangChain 模型工厂和 Fake Chat Model 单元测试。
4. 接入 `WorldCompilerAgent`，保留固定模板降级。
5. 接入 `NarrativeAgent`，先替换公共广播和私人调查反馈。
6. 将结局生成并入 Narrative Agent 的 `ending` 模式。
7. 将 `image_brief` 接到现有 Image Provider 开关。
8. 增加 token、延迟、Schema 错误、秘密泄露和降级测试。

## 13. 验收标准

- 代码中只有 WorldCompilerAgent、NarrativeAgent 和 IntentRouterAgent 三个组件被定义为 Agent；
- 任一 Agent 均无法直接调用飞书或修改 SQLite；
- 公共 Narrative 输入不包含角色秘密；
- GamePlan 和动作解析均使用结构化输出；
- 明确命令不会产生 LLM 调用；
- 单个普通运行期事件最多调用一次 LLM；创建阶段只有自然剧情修改允许 Mini 与 Lite 各调用一次；
- LLM 不可用时固定剧本仍可完整运行和清理；
- 图片关闭或生成失败不影响文字和状态流程。
- 所有状态查询和资源操作都带有 `tenant_key + session_id` 作用域；
- Narrative Agent 永远不会收到其他玩家的私人状态。

## 14. 参考

- [LangChain Models](https://docs.langchain.com/oss/python/langchain/models)
- [LangChain Structured Output](https://docs.langchain.com/oss/python/langchain/structured-output)
- [LangChain ChatOpenAI Integration](https://docs.langchain.com/oss/python/integrations/chat/openai)
