# 飞书剧本杀（FeishuARG）

想玩什么，直接告诉机器人。它会先和你确认人数、内容量以及图片、语音等偏好，再准备好故事、身份和线索。开局后，玩家会进入专属游戏群，在主持人的引导下调查现场、询问角色和作出选择；新的场景和证据会随着剧情逐步出现。

## 可以怎么玩

当前支持 **1 人单人玩法**和 **2～6 人多人玩法**。单人局由机器人扮演其他角色；多人局中，发起人会作为普通玩家加入，再选择 1～5 名已经主动同意参加的成员，AI 负责主持。

### 直接描述想玩的世界

已经有想法时，可以把主题和偏好放在一句话里：

```text
我想玩斗破苍穹背景的单人游戏，内容丰富一点，开启图片和语音。
```

不需要自己写完整剧情。机器人会先整理这局的故事起点、玩家身份和目标；设定还缺少关键内容时，它会继续追问，已经足够清楚时则会邀请你确认游玩规格。

![世界设定整理完成后选择本局内容量](./docs/images/content-scale.png)

### 从准备好的故事中选择

还没想好主题时，也可以直接说：

```text
我还没想好主题，先给我看看有哪些现成世界。
先看看现成故事，我想玩一局完整的单人游戏。
给我看看适合两个人玩的现成世界，开启图片。
```

机器人会发来真实的世界选择卡。目前包括失联飞船、雾港午夜电台、深海失落档案、时间博物馆闭馆后和雪山最后一班缆车。

![飞书机器人展示五个已经准备好的故事](./docs/images/story-selection.png)

看到目录后，可以按名称或序号选择，也可以把游玩偏好一起说出来：

```text
我选失联飞船，单人，完整内容。
第 2 个，轻量一点，不要语音。
玩雪山最后一班缆车，两个人，内容丰富，开启图片。
```

选中一个后，机器人会保留已经说清楚的设置，只继续确认尚未确定的部分，不需要先理解“模板”之类的内部概念。

只有你确认开局后，系统才会创建游戏群，并发送开场场景、身份卡和第一份线索。

### 在故事中行动

游戏中不需要记命令。可以点击行动按钮，也可以直接说：

```text
检查丹房门口那道青色火痕，看是不是异火留下的
去后山药圃看看被踩断的药草
问药老，这股陌生的灵魂气息是否来自魂殿
把令牌、火痕和守卫的证词对照起来，再决定要不要追过去
```

这些只是斗破苍穹背景下的一组示例，不是固定口令。只要说清楚想调查什么、去哪里、询问谁或依据什么作出选择，系统就会结合当前场景判断这一步能否执行。

下面是同一局游戏中的真实界面：左侧展示调查动作和调查完成后的新线索，右侧展示玩家作出最终选择后生成的结局。

| 调查与行动 | 结局与选择影响 |
|---|---|
| ![斗破苍穹游戏中的调查动作与线索卡片](./docs/images/game-action.png) | ![斗破苍穹游戏结束后的结局卡片](./docs/images/game-ending.png) |

## 图片与语音

图片和角色语音都可以按局设置。开局前直接说自然语言即可：

```text
这局不要语音
开启语音
关闭场景图片
图片和语音都打开
```

MiMo 有两层开关：部署者通过 `MIMO_TTS_ENABLED` 决定服务是否具备语音能力；玩家通过“开启语音 / 关闭语音”决定当前这一局是否使用语音。如果部署环境没有配置 MiMo，玩家不能仅靠对话开启语音。语音失败也不会影响文字卡、线索或游戏状态。

规格确认卡会汇总已经确定的人数、内容量和场景图片设置。场景图片开启后，固定故事使用随项目提供的素材，自由创建则根据本局场景动态生成。

| 本局规格确认 | 实际场景图示例 |
|---|---|
| ![本局已经确认的游玩方式、图片设置和内容量](./docs/images/creation-settings.png) | ![时间博物馆的场景图](./assets/images/time-museum-v1.png) |

## 结束或重新开始

想把同一个故事从头再玩一遍，可以说：

```text
这局我想从头再玩，故事和现在的设置都不变。
```

系统会建立一个新的游戏群，并沿用已经准备好的图片、文档和语音。新群准备好后，旧群才会关闭。

想保留世界设定，但重新选择内容量，可以说：

```text
保留这个斗破苍穹的设定，改成丰富版再开一局。
```

想彻底结束这一局并回收临时资源，可以说：

```text
结束这局，把这局创建的群和线索文档也清理掉。
```

涉及删除群、撤销权限或清理文档时，机器人会先展示影响范围，只有确认后才执行。

![重置或清理前先展示影响范围并等待确认](./docs/images/reset-confirmation.png)

## 运行环境

### 本地运行环境

- 编程语言与运行时：Python 3.12；
- 操作系统：Windows、macOS 或 Linux；
- 本地存储：默认使用 SQLite，不需要另行安装数据库。需要团队共用环境时也可以改用 MySQL。

项目使用 `imageio-ffmpeg` 提供的 FFmpeg 处理 MiMo 音频，不要求用户另行配置系统 FFmpeg。

### 必需的外部服务

- 一个可用的飞书开放平台应用，用于机器人、消息、群聊、卡片和云文档；
- 火山方舟 API Key，以及一个已经开通的豆包文本模型接入点，用于理解世界设定、生成剧情和主持游戏。

### 可选能力

| 能力 | 服务 | 不开通时的表现 |
|---|---|---|
| 场景图和线索图 | 火山方舟 Seedream | 游戏仍可运行，相关内容改用文字呈现 |
| 原作资料核对 | 火山方舟 Web Search | 不影响原创世界；涉及现成作品时不会联网补充资料 |
| NPC 语音 | 小米 MiMo | NPC 只发送文字，不生成语音 |

Seedream 和 Web Search 使用同一套火山方舟账号与 API Key，但需要在方舟控制台分别开通相应模型或工具。MiMo 使用独立的 API Key。

推荐使用 Python 3.12。Windows PowerShell 示例：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env.local
```

## 环境变量

复制 `.env.example` 为 `.env.local`。至少填写飞书应用凭证和火山方舟 API Key；图片、联网搜索和语音可以分别关闭。不要把 `.env.local` 提交到仓库。

```dotenv
FEISHU_APP_ID=cli_xxxxxxxxxxxxxxxx
FEISHU_APP_SECRET=replace_me

DB_PROVIDER=sqlite
SQLITE_PATH=data/feishuarg.db

LLM_ENABLED=true
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
LLM_API_KEY=replace_me
LLM_MODEL=doubao-seed-2-1-pro-260628
LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428

ARK_IMAGE_GENERATION_ENABLED=true
ARK_IMAGE_MODEL=doubao-seedream-5-0-lite-260128

ARK_WEB_SEARCH_ENABLED=true
ARK_WEB_SEARCH_REQUIRED_FOR_EXISTING_WORKS=true
ARK_WEB_SEARCH_MAX_TOOL_CALLS=2

MIMO_TTS_ENABLED=true
MIMO_API_KEY=replace_me
MIMO_API_BASE=https://api.xiaomimimo.com/v1
MIMO_TTS_MODEL=mimo-v2.5-tts
```

不使用某项能力时，把对应 `*_ENABLED` 设为 `false`，并可以不填写该服务的 API Key。例如：

```dotenv
ARK_IMAGE_GENERATION_ENABLED=false
ARK_WEB_SEARCH_ENABLED=false
MIMO_TTS_ENABLED=false
```

## 启动

启动机器人：

```powershell
python -m src.main
```

看到“正在连接飞书长连接”后，可以在飞书里私聊机器人测试。

## 飞书应用准备

在[飞书开放平台](https://open.feishu.cn/app)创建企业自建应用，然后完成四项配置：

1. 启用机器人能力；
2. 申请消息、群聊、云文档和通讯录基础信息等租户权限；
3. 选择长连接，并订阅“接收消息”和“卡片回传交互”；
4. 创建并发布应用版本，让权限和事件配置正式生效。

完整的能力对应关系、权限标识与中文名称、事件配置、验证步骤和常见故障见[飞书能力与开放平台配置](./docs/FEISHU_CAPABILITIES.md)。

## 开发环境使用的模型示例

下面是本仓库开发环境在 2026 年 8 月使用的示例，不是对模型版本的永久绑定。部署者可以替换成同一服务商当前兼容的模型 ID。

| 用途 | 开发环境示例 | 来源 | 接口或协议 |
|---|---|---|---|
| 世界理解、GamePlan、原作资料搜索决策 | `doubao-seed-2-1-pro-260628` | 火山引擎·火山方舟 | Responses API；代码通过 OpenAI 兼容客户端接入 |
| 意图识别、快速路由、闲聊 | `doubao-seed-2-0-mini-260428` | 火山引擎·火山方舟 | OpenAI 兼容 Chat Completions |
| 场景图与线索图 | `doubao-seedream-5-0-lite-260128` | 火山引擎·火山方舟 | `POST /images/generations` |
| NPC 角色语音 | `mimo-v2.5-tts` | 小米 MiMo | `POST /v1/chat/completions`，SSE 流式音频 |
| 飞书消息、群、文档和权限 | 飞书开放平台 | 飞书 | `lark-oapi` / OpenAPI / 长连接事件 |

火山方舟的 Responses API 是接口形式，`web_search` 是挂载给豆包模型使用的工具，不是另一个模型。MiMo TTS 也不是 OpenAI 的 `/audio/speech`：待朗读文本放在 `assistant` 消息中，音频从 `choices[].delta.audio.data` 读取。

相关官方资料：

- [火山方舟 Responses API 与工具调用](https://www.volcengine.com/docs/82379/1958524)
- [火山方舟图片生成 API](https://api.volcengine.com/api-docs/view?action=ImageGenerations&serviceCode=ark&version=2024-01-01)
- [Seedream 4.0–5.0 提示词指南](https://www.volcengine.com/docs/82379/1829186)
- [小米 MiMo 语音合成 v2.5](https://platform.xiaomimimo.com/docs/zh-CN/usage-guide/speech-synthesis-v2.5)

## 数据存储

本地运行默认使用 SQLite，启动时会自动创建 `data/feishuarg.db`，不需要单独安装数据库。游戏进度以及本局创建的群、文档和权限记录都会保存在这里，用于服务重启后的恢复和结束游戏时的资源清理。

需要多人共同维护或部署到长期运行的服务器时，可以改用 MySQL，配置方式见后文的迁移文档。

## 常见问题

### 为什么开局比较慢？

自由创建需要先生成并校验 GamePlan，再并行准备场景图、线索图和语音。日志中的 `world_compile.*`、`resource_compile.*` 和 `world_deploy.*` 会分别记录耗时。

### 为什么原作世界会联网搜索？

豆包 Pro 会先判断本轮是否需要核对公开资料。只有涉及现成作品且已有资料不足时才调用 Web Search；相同草稿、相同查询会复用缓存。可通过 `web_search.*` 日志调试。

### MiMo 或 Seedream 失败会不会毁掉游戏？

不会。图片和语音属于表现层；失败时降级为文字，权威状态仍由 Runtime 和 SQLite 保存。

## 进一步阅读

- [飞书能力与开放平台配置](./docs/FEISHU_CAPABILITIES.md)
- [创建、确认与重置流程](./docs/CREATION_FLOWS_AND_RESET.md)
- [GamePlan 编译与资源并行](./docs/GAMEPLAN_COMPILATION_REFACTOR.md)
- [游戏 Runtime 与聊天渠道](./docs/GAME_RUNTIME_AND_CHANNELS.md)
- [MiMo 语音接入](./docs/MIMO_TTS_INTEGRATION.md)
- [外部作品资料搜索](./docs/EXTERNAL_LORE_SEARCH.md)
- [SQLite 与 MySQL](./docs/SQLITE_MIGRATION.md)

## 许可说明

本项目采用 [MIT License](./LICENSE)。模型、开放平台和云服务仍分别受飞书开放平台、火山引擎和小米 MiMo 的服务条款约束。
