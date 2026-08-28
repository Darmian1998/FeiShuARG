# 火山方舟接入与模型选择

> 状态：代码已经接通，并完成接口调用验证
> 更新日期：2026-08-27

本文只说明当前代码怎样调用火山方舟，以及如何验证调用结果，不构成部署时必须采用的模型清单。想换其他文本或图片服务，可以修改 `src/providers/` 下的对应文件；新的实现仍需支持结构化输出、超时处理、用量记录和失败降级。

## 1. 接入结论

项目通过 LangChain 的 `ChatOpenAI` 连接火山方舟 OpenAI 兼容接口：

```text
Base URL: https://ark.cn-beijing.volces.com/api/v3
Narrative/Compiler model: doubao-seed-2-1-pro-260628
Intent model: doubao-seed-2-0-mini-260428
Lore Web Search model: doubao-seed-2-1-pro-260628（max_tool_calls=2）
Structured output: Responses JSON Schema / Chat Function Calling + Pydantic
Thinking: disabled
Automatic model fallback: disabled
Discovery timeout: 90 seconds, SDK retries disabled
```

API Key 只保存在 `.env.local` 的 `LLM_API_KEY` 中，不进入源码、文档、日志、MySQL 或 Agent 上下文。

## 2. 模型可用性检查

`/models` 只能说明对应账号能够识别哪些模型，不能证明仍有可用额度，也不能替代一次最小请求验证。程序不会批量调用模型探测额度，避免无意义消耗。部署者应选择自己账号中已经开通、接口兼容且额度策略明确的模型 ID。

## 3. 推荐选型

### 3.1 推荐模型清单（2026-08-20）

| 优先级 | 用途 | 模型 | 状态 | 启用条件 |
|---:|---|---|---|---|
| P0 | NarrativeAgent | `doubao-seed-2-1-pro-260628` | 默认、已验证 | 承担公共广播、私人反馈和结局 |
| P0 | WorldCompilerAgent | `doubao-seed-2-1-pro-260628` | 默认、已验证 | 发起人确认创建后调用 |
| P0 | 原作资料搜索 | `doubao-seed-2-1-pro-260628` | 默认、已验证 | Responses Web Search，每次最多两次工具调用 |
| P0 | IntentRouterAgent | `doubao-seed-2-0-mini-260428` | 默认、已验证 | 判断大厅意图和创建阶段中的自然表达，只输出短标签 |
| P2 | 强角色化 NPC 对话 | `doubao-seed-character-260628` | 实验候选、未试跑 | 多人闭环稳定后，对比角色一致性再决定；MVP 不启用 |
| P0 | 自由世界动态生图 | `doubao-seedream-5-0-260128` | 默认、已验证 | 开局生成当前场景和共享线索图；之后首次进入每个新场景再生成，固定模板不调用 |
| — | 明确命令解析 | 不调用模型 | 默认 | `ping`、报名、调查、选择和状态查询由代码处理 |

### 3.2 当前决策

```text
LLM_MODEL=doubao-seed-2-1-pro-260628
LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428
ARK_WEB_SEARCH_MODEL=doubao-seed-2-1-pro-260628
ARK_WEB_SEARCH_MAX_TOOL_CALLS=2
```

当前启用两个文本模型和一个图片模型，职责完全分开。Pro 负责剧情、世界设定、GamePlan 和受限的原作资料整理；Mini 只做短意图分类；Seedream 负责图片。项目不配置自动跨模型回退。

切换模型必须满足：

1. 明确记录当前模型的失败样例；
2. 在控制台确认候选模型仍有免费额度；
3. 只运行一个固定、小输入的对比用例；
4. 比较 Schema 成功率、秘密泄露、中文语气、延迟和 token；
5. 人工修改 `LLM_MODEL`，不让模型自行选择模型。

### 3.3 后续模型升级路线图

| 阶段 | 产品状态 | 推荐配置 | 升级原因 | 是否需要立即做 |
|---|---|---|---|---:|
| Stage 0 | 单人接口验证 | 剧情使用 Lite；意图使用 Mini；明确命令仍由代码处理 | 避免让剧情模型猜流程，也避免把自然语言全部写死 | 当前状态 |
| Stage 1 | 固定剧本多人闭环 | 保持 Lite + Mini 分工 | 多人状态隔离比继续增加模型数量更重要 | 否 |
| Stage 2 | 用户自由创建世界 | WorldCompiler 升级为 `doubao-seed-2-1-pro-260628`；Narrative 保持 Lite | 完整 GamePlan 对结构一致性、线索依赖和长文本规划要求更高 | 推荐 |
| Stage 3 | 自由语言动作增多 | ActionParser 使用 `doubao-seed-2-0-mini-260428` | 将便宜、短输出的意图解析与叙事调用分离 | 按用量决定 |
| Stage 4 | NPC 人设成为卖点 | 重要 NPC 对比 `doubao-seed-character-260628`；普通叙事仍使用 Lite | 只为需要长期口吻一致性的角色承担额外模型复杂度 | 后续实验 |
| Stage 5 | 扩展动态视觉资产 | 在现有按场景生图基础上评估幕间危机和结局图 | 当前只为真正进入的场景生成并缓存，不为未访问场景提前消费 | 额度与玩法验证后 |
| Stage 6 | 正式生产与复杂多人世界 | 评估当时最新的稳定版 Seed Pro，并保留 Lite 降级 | 更关注 Schema 成功率、长上下文和并发稳定性，而不是追求最新版本号 | 上线前评估 |

推荐的最终多模型配置形态：

```dotenv
# 快速、便宜，处理广播、私人反馈和结局
LLM_NARRATIVE_MODEL=doubao-seed-2-0-lite-260428

# 低频但要求结构质量，处理完整 GamePlan
LLM_WORLD_COMPILER_MODEL=doubao-seed-2-1-pro-260628

# 高频短请求，仅在规则解析失败时处理自然语言动作
LLM_ACTION_MODEL=doubao-seed-2-0-mini-260428

# 可选，不配置时继续使用普通 Narrative 模型
LLM_CHARACTER_MODEL=doubao-seed-character-260628

# 独立图片额度和开关
ARK_IMAGE_GENERATION_ENABLED=true
ARK_IMAGE_MODEL=doubao-seedream-5-0-260128
ARK_IMAGE_SIZE=2K
ARK_IMAGE_TIMEOUT_SECONDS=180
ARK_IMAGE_WATERMARK=false
```

当前代码通过独立 `VolcengineImageGenerationProvider` 调用 `/api/v3/images/generations`。自由创建的 `GamePlan` 通过校验后，会并行预编译本局场景图和线索图，再按确定顺序上传并缓存为飞书资源；固定模板继续使用本地专属图片。接口返回 Base64 后立即落入独立临时目录，上传飞书完成后删除；提示词、图片正文和 API Key 不写日志。

图片任务彼此独立，单张失败不会阻断开局。若服务返回 `SetLimitExceeded` 或 `QuotaExceeded`，系统只在发起人的开局结果中说明“专属画面暂时没有赶上开场”，并提示本局仍可使用文字线索和已有配图继续；不向玩家暴露 HTTP 状态、供应商错误码或模型内部状态。额度恢复后重新开局会重新编译媒体资源。

同样的边界适用于世界编译、设定理解、意图识别、叙事、联网资料查询和语音。程序在异常链及供应商响应体中识别账户用量上限，按当前交互场景给出自然提示；单纯的瞬时并发限流仍提示稍后重试，不会误报为账户额度耗尽。

### 3.4 升级触发条件

不要因为新模型发布就自动升级。满足下列任一条件后才启动对比：

- WorldCompiler 的首次 Schema 成功率低于 95%；
- GamePlan 修复率超过 10%；
- 固定可达性测试频繁失败；
- Narrative 中文语气评测明显退化；
- Narrative 延迟 P95 超过产品目标；
- 当前模型免费额度即将用尽，而候选模型仍有独立额度；
- 新模型明确提供当前版本缺少的 Function Calling、长上下文或更低价格。

### 3.5 新模型发布后的选择规则

未来火山发布 Seed 2.2、3.0 或其他系列时，按以下顺序评估：

1. 只选择正式稳定版本，不把 Preview 作为生产默认；
2. 必须出现在部署账号的 `/models` 列表中；
3. 在控制台确认免费额度、有效期和超额计费方式；
4. 必须同时支持 Chat Completions、Responses API、严格 JSON Schema 和小型 Function Calling；
5. 使用固定的 10 个 GamePlan、秘密隔离和中文叙事样例离线对比；
6. 记录 Schema 成功率、输入/输出 token、P50/P95 延迟和泄露测试；
7. 先灰度 WorldCompiler 或 Narrative 中的一个角色，不同时替换全部模型；
8. 保留上一稳定模型作为人工回退，不配置自动跨模型消费。

推荐命名策略：

```text
default_narrative = 当前最便宜且通过评测的稳定 Lite
default_compiler  = 当前结构化输出最稳定的正式 Pro
default_action    = 当前最便宜且支持 Function Calling 的 Mini
default_character = 只有角色一致性显著提升时才单独配置
default_image     = 当前图片额度可控且风格稳定的 Seedream
```

这样文档中的具体型号可以随评测更新，但 Agent 职责和升级标准不需要改变。

暂不选择：

- `doubao-smart-router-*`：模型路由和额度消耗不够可预测；
- DeepSeek、Kimi、GLM：当前没有必要引入第二套模型行为和额度；
- Thinking 模型：游戏叙事不需要长推理，容易增加 token 和延迟；
- 图片模型：已经通过独立 Image Provider 接入，用于自由创建的共享线索图和按场景懒生成；固定模板继续使用本地素材，图片额度与文本 token 分开记录。

## 4. 免费额度判断

火山引擎公开页面曾说明每款豆包大语言模型提供免费 token 额度，但活动、领取时间、有效期和具体账号状态可能变化。实际使用中以火山方舟控制台的“免费额度/账单”页面为准，不在代码中假定固定额度。

项目侧只做以下保护：

- 不自动遍历模型发送测试请求；
- 不配置自动跨模型回退；
- 明确命令不调用 LLM；
- `WorldCompilerAgent` 不随普通消息触发；
- Narrative 输出上限为 160 tokens；
- 全局输出上限通过 `LLM_MAX_OUTPUT_TOKENS` 控制；
- `thinking` 显式关闭；
- 每次调用记录 input/output/total token；
- `LLM_ENABLED=false` 可以立即停用全部模型调用。

## 5. 配置

```dotenv
LLM_ENABLED=true
LLM_PROVIDER=volcengine
LLM_MODEL=doubao-seed-2-0-lite-260428
LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
LLM_API_KEY=replace_me
LLM_TIMEOUT_SECONDS=20
LLM_MAX_RETRIES=2
LLM_COMPILE_TIMEOUT_SECONDS=90
LLM_COMPILE_MAX_RETRIES=0
LLM_MAX_OUTPUT_TOKENS=240
LLM_COMPILE_MAX_OUTPUT_TOKENS=8192
LLM_COMPILE_SCHEMA_RETRIES=1
WORLD_INPUT_TOKEN_SOFT_BUDGET=6000
WORLD_INPUT_MODEL_CONTEXT_TOKENS=256000
WORLD_INPUT_CONTEXT_RESERVE_TOKENS=32000
ARK_IMAGE_GENERATION_ENABLED=true
ARK_IMAGE_MODEL=doubao-seedream-5-0-260128
ARK_IMAGE_SIZE=2K
ARK_IMAGE_TIMEOUT_SECONDS=180
ARK_IMAGE_WATERMARK=false
```

切换剧情或世界编译模型时修改 `LLM_MODEL`；切换意图模型时修改 `LLM_INTENT_MODEL`。禁止把真实 Key 写进 `.env.example`。

`WORLD_INPUT_TOKEN_SOFT_BUDGET` 控制自由创建卡片的未压缩上下文预算。代码使用保守的本地 token 估算避免每次保存都调用远端接口；达到预算后由 Lite 生成结构化压缩状态，原始分段继续保存在 pending 草稿和之后的世界草稿归档中。

完整 GamePlan 使用独立的 `LLM_COMPILE_MAX_OUTPUT_TOKENS`，默认 8192，不受普通短回复的 240 tokens 上限影响。真实测试发现大体量 Function Calling 会被 SDK 标成 `invalid_tool_calls`，因此世界理解、结构化压缩和完整 GamePlan 统一改走豆包 Responses API 的严格 JSON Schema。LangChain 通过 `use_responses_api=True` 显式选择 `/responses`，Pydantic 解析失败时最多执行一轮结构修复，携带上一轮精确错误并要求其它合法引用不回退。

接口选择由任务性质决定，不做全局切换：

- `IntentRouterAgent`、模板选择、轻度闲聊和 Narrative 私聊流式输出继续使用 Chat Completions；这些请求短、频率高，现有流式安全审批依赖 Chat 工具参数分片。
- 世界发现、`WorldCompactState` 和完整 `GamePlan` 使用 Responses API + 严格 JSON Schema；这些结果是结构化文档，不是工具动作。
- 公开资料联网搜索继续直接调用方舟 Responses API，因为 `web_search` 和引用 annotation 是供应商特有能力，交给通用 LangChain 适配层可能丢失字段。

用户完成描述时调用火山 `/api/v3/tokenization` 精确计算完整请求。硬保护线等于 `WORLD_INPUT_MODEL_CONTEXT_TOKENS - WORLD_INPUT_CONTEXT_RESERVE_TOKENS`。首次超线先强制压缩并重新分词，压缩后仍超线才停止模型调用。当前 `doubao-seed-2-0-lite-260428` 的真实分词接口已经验证可用。

## 6. LangChain 兼容性结果

### 6.1 基础 Chat Completions

已使用 Lite 模型完成一次极短 JSON 请求：

```text
prompt_tokens: 46
completion_tokens: 9
total_tokens: 55
```

说明 Key、Base URL、模型名和基础推理均正常。

### 6.2 Chat Completions 小型结构化输出

Chat Completions 的小型 `function_calling` 经 Pydantic `NarrativeResult` 解析成功：

```text
input_tokens: 855
output_tokens: 103
total_tokens: 958
```

因此低延迟、小对象和私聊流式审批继续使用：

```python
model.with_structured_output(
    NarrativeResult,
    method="function_calling",
    include_raw=True,
)
```

原始响应不能直接发送给玩家，仍要经过 Pydantic 和秘密边界校验。

### 6.3 Responses API 严格结构化输出

当前 `langchain-openai==1.5.2` 已使用同一个方舟 Base URL 完成三层真实验证：

```text
普通 Responses 文本：41 total tokens，解析成功
简单严格 JSON Schema：191 total tokens，Pydantic 解析成功
完整 GamePlan Schema：3564 input + 2336 output = 5900 total tokens
完整结果：1 个角色、3 条线索、3 个场景
```

完整结构使用：

```python
model = ChatOpenAI(
    ...,
    use_responses_api=True,
)
structured_model = model.with_structured_output(
    GamePlan,
    method="json_schema",
    include_raw=True,
    strict=True,
)
```

`create_chat_model` 对所有调用显式传入接口模式。未指定 Responses 的高频模块被固定为 Chat Completions，避免 LangChain 因新增模型功能而自动改走另一个协议。

### 6.4 Mini 创建意图验证

已使用 `doubao-seed-2-0-mini-260428` 对十种创建阶段表达做一次合并验证，包括“可以开始了”“差不多就这样”“按现在的来吧”“不用再聊了，往下走”、剧情修改、提问和取消。

```text
elapsed: 1078 ms
input_tokens: 169
output_tokens: 30
total_tokens: 199
```

十条表达均落入预期的继续、修改、提问或取消标签。生产调用一次只判断一条消息，关闭 thinking，输出上限为 24 tokens。模型只提出动作，不能写数据库、确认开局或调用飞书接口。

接入生产提示词后的第一次测试暴露了上下文干扰：模型受上一轮“只有我一个人”影响，把“可以开始了”误判成再次选择单人。现在模型提示词与代码校验都按阶段限制允许标签。修正后同一句话在真实创建上下文中返回 `creation_advance`，耗时约 816 ms，使用 210 个输入 tokens 和 6 个输出 tokens。

### 6.5 Seedream 动态生图验证

当前 Seedream 调用代码已经通过 `/api/v3/images/generations` 完成验证。它使用 `response_format=b64_json`、`size=2K`、关闭水印，不依赖 24 小时临时 URL。具体模型 ID 应选择部署账号中已开通的兼容版本。

```text
开场场景图：3136x1344
私人线索图：2848x1600
飞书文档图片块：token 绑定成功
临时飞书文档：验证后删除
两张本地临时图：上传后删除
```

第一次线索图测试因提示词把敏感类别作为负面示例逐项列出而触发输入审核。生产提示已改为正向的“全年龄、办公环境可展示”，不再重复敏感词；用户创作内容仍由自由创建安全契约在生图前拦截。

运行时 Seedream 提示与项目预生成模板图使用同一套视觉规范：`Use case`、`Asset type`、`Primary request`、`Scene/backdrop`、`Subject`、`Style/medium`、`Composition/framing`、`Lighting/mood`、`Color palette`、`Materials/textures`、`Constraints` 和 `Avoid`。共同风格固定为电影级游戏概念艺术、真实环境材质、横向 16:9、明确空间纵深、无可读文字与品牌标记；场景名称、visual_brief、世界设定和线索正文只填入对应字段，不再退化成一段泛化中文描述。

## 7. 代码位置

```text
src/providers/llm.py
    LangChain ChatOpenAI 模型工厂和火山配置

src/providers/image_generation.py
    Seedream 图片生成、Base64 校验、临时目录与清理

src/agents/narrative_agent.py
    NarrativeResult、结构化调用和 token 统计

src/agents/world_compiler_agent.py
    WorldBrief + WorldTemplate → GamePlan

src/agents/intent_router_agent.py
    使用 Mini 判断大厅意图和创建阶段动作

src/main.py
    显式“AI测试”命令；其他未知消息不会自动消耗额度
```

## 8. 测试规则

- 单元测试只使用 Pydantic 和 mock，不访问真实模型；
- CI 禁止自动执行真实推理；
- 手工 smoke test 必须写明模型、最大输出和预计调用次数；
- 完整 GamePlan 测试只运行一次，并在运行前确认剩余额度；
- 不通过逐个调用模型来判断哪个模型免费。

## 9. 下一步

1. 增加每日软预算和超限后的固定模板降级；
2. 为创建意图积累真实误判样例，定期跑固定离线评测；
3. 统计自由世界每个场景的首次生成成功率、缓存复用率、平均耗时和兜底比例；
4. 对 Lite 生成的 GamePlan 做可达性与秘密泄露评测，再决定是否需要 Pro。

## 10. 官方参考

- [火山方舟模型列表](https://www.volcengine.com/docs/82379/1554711)
- [火山方舟产品与 OpenAI SDK 示例](https://www.volcengine.com/docs/82379/1795150)
- [火山方舟图片生成 API](https://www.volcengine.com/docs/82379/1541523)
- [LangChain ChatOpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai)
- [LangChain Structured Output](https://docs.langchain.com/oss/python/langchain/structured-output)
