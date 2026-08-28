# 飞书剧本杀（FeishuARG）

想玩什么，直接告诉机器人。它会先和你确认人数、内容量以及图片、语音等偏好，再准备好故事、身份和线索。开局后，玩家会进入专属游戏群，在主持人的引导下调查现场、询问角色和作出选择；新的场景和证据会随着剧情逐步出现。

## 使用方法

### 可以怎么玩

当前支持 **1 人单人玩法**和 **2～6 人多人玩法**。单人局由机器人扮演其他角色；多人局中，发起人会作为普通玩家加入，再选择 1～5 名已经主动同意参加的成员，AI 负责主持。

#### 直接描述想玩的世界

已经有想法时，可以把主题和偏好放在一句话里：

```text
我想玩斗破苍穹背景的单人游戏，内容丰富一点，开启图片和语音。
```

不需要自己写完整剧情。机器人会先整理这局的故事起点、玩家身份和目标；设定还缺少关键内容时，它会继续追问，已经足够清楚时则会邀请你确认游玩规格。

![世界设定整理完成后选择本局内容量](./docs/images/content-scale.png)

#### 从准备好的故事中选择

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

#### 在故事中行动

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

### 图片与语音

图片和角色语音都可以按局设置。开局前直接说自然语言即可：

```text
这局不要语音
开启语音
关闭场景图片
图片和语音都打开
```

语音有两层开关：服务端先决定是否提供语音能力，玩家再决定当前这一局是否使用。代码已经接好了 MiMo；想换成其他语音服务，可以修改 `src/providers/tts.py`，让它把角色台词转换成飞书能发送的音频。服务端未启用语音时，玩家不能仅靠对话打开它；语音失败也不会影响文字卡、线索或游戏状态。

规格确认卡会汇总已经确定的人数、内容量和场景图片设置。场景图片开启后，固定故事使用随项目提供的素材，自由创建则根据本局场景动态生成。

| 本局规格确认 | 实际场景图示例 |
|---|---|
| ![本局已经确认的游玩方式、图片设置和内容量](./docs/images/creation-settings.png) | ![时间博物馆的场景图](./assets/images/time-museum-v1.png) |

### 结束或重新开始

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

## 运行要求

### 基础要求

- Python 版本：最低 3.11，推荐 3.12；
- 操作系统：Windows、macOS 或 Linux；
- 数据存储：内置 SQLite 支持，不需要另行安装数据库；长期服务也可以改用 MySQL。

当前语音实现通过 `imageio-ffmpeg` 处理音频，不要求另行配置系统 FFmpeg。

### 核心服务

#### 飞书开放平台

飞书是游戏实际运行的地方，必须先创建机器人应用。机器人私聊、游戏群、行动卡片、线索文档和文档权限都由这个应用提供。

应用创建、机器人能力、`App ID`、`App Secret`、权限、长连接事件和版本发布都集中写在[飞书能力与开放平台配置](./docs/FEISHU_CAPABILITIES.md)。先按该文档完成飞书配置，再回到这里安装依赖和启动服务。

#### 文本模型

自由创建、故事整理、剧本生成和动态角色回复需要文本模型。当前代码把文本模型调用接在火山方舟上，因此不修改现有接入代码时，需要一个已经开通模型调用能力的方舟账号和一个 API Key。

代码把不同任务拆成三个配置项：

- `LLM_MODEL` 处理故事设定整理、剧本生成、叙事等内容较长的任务；
- `LLM_INTENT_MODEL` 处理意图识别、动作解析和模板选择，只返回很短的分类结果；
- `LLM_SOCIAL_MODEL` 处理闲聊和简短回复。

拆开配置是为了让长内容生成和低延迟短任务可以分别选模型，不是要求准备三个不同账号或三个不同模型。三个配置共用同一个 `LLM_API_KEY`；当前联调时，主模型使用豆包 Pro，意图和闲聊使用同一个豆包 Mini。如果选用的模型同时适合三类任务，也可以把三个配置都填成同一个方舟模型 ID。

对应配置：

```dotenv
LLM_ENABLED=true
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
LLM_API_KEY=replace_me
LLM_MODEL=doubao-seed-2-1-pro-260628
LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428
LLM_SOCIAL_MODEL=doubao-seed-2-0-mini-260428
```

`LLM_MODEL`、`LLM_INTENT_MODEL` 和 `LLM_SOCIAL_MODEL` 填写的都是火山方舟中可用的模型 ID。设置 `LLM_ENABLED=false` 后，程序仍能启动，但自由创建和需要模型生成的内容不可用。想换成其他模型平台，需要修改 `src/providers/llm.py`。

### 可选功能

#### 场景图和线索图

当前代码通过火山方舟 Seedream 生成自由世界的场景图和线索图。它与火山文本模型共用 `LLM_API_KEY`，但仍需要在方舟账号中开通对应的图片模型。

```dotenv
ARK_IMAGE_GENERATION_ENABLED=true
ARK_IMAGE_MODEL=doubao-seedream-5-0-lite-260128
```

关闭后，固定故事继续使用随项目提供的图片；自由创建不再生成动态图片，只保留文字内容，不影响剧情状态。想换图片服务，可以修改 `src/providers/image_generation.py`。

#### 现成作品资料搜索

这项功能只在用户引用小说、动漫、影视或游戏等现成作品，并且当前资料不足时使用。当前代码通过火山方舟 Web Search 查询公开资料，与火山文本模型共用 `LLM_API_KEY`，但需要单独开通联网搜索能力。

```dotenv
ARK_WEB_SEARCH_ENABLED=true
ARK_WEB_SEARCH_REQUIRED_FOR_EXISTING_WORKS=true
ARK_WEB_SEARCH_MAX_TOOL_CALLS=2
```

关闭后，原创世界不受影响；涉及现成作品时，系统不会联网补充设定。想换搜索服务，可以修改 `src/providers/lore_search.py`。

#### NPC 语音

TTS 是角色语音的统一入口，MiMo 只是当前已经接通的语音渠道。`TTS_PROVIDER=mimo` 表示选择 MiMo，其他配置项使用通用的 `TTS_` 前缀。MiMo 使用独立的 API Key，不与火山方舟共用。

```dotenv
TTS_PROVIDER=mimo
TTS_ENABLED=true
TTS_API_KEY=replace_me
TTS_API_BASE=https://api.xiaomimimo.com/v1
TTS_MODEL=mimo-v2.5-tts
TTS_SPEED=1.25
```

关闭后，NPC 只发送文字。服务端开启语音后，玩家仍可以在每局开始前选择是否使用。想换语音服务，可以修改 `src/providers/tts.py`。

### 最少需要准备什么

- 只启动机器人并使用基础飞书功能：一个飞书开放平台应用；
- 使用自由创建和动态剧情：再准备一个可用的文本模型服务；
- 使用 Seedream 或火山 Web Search：继续使用同一个火山方舟账号，开通对应能力即可；
- 使用 NPC 语音：再准备一个 TTS 服务；选择当前已经接好的 MiMo 渠道时，需要 MiMo API Key。

### 安装依赖

推荐使用 Python 3.12。Windows PowerShell 示例：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env.local
```

### 环境变量

复制 `.env.example` 为 `.env.local`。下面的变量对应当前代码已经接好的服务；直接使用时填写相应凭证，换成其他服务后按新的实现调整配置。图片、联网搜索和语音均可关闭。不要把 `.env.local` 提交到仓库。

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
LLM_SOCIAL_MODEL=doubao-seed-2-0-mini-260428

ARK_IMAGE_GENERATION_ENABLED=false
ARK_IMAGE_MODEL=doubao-seedream-5-0-lite-260128

ARK_WEB_SEARCH_ENABLED=false
ARK_WEB_SEARCH_REQUIRED_FOR_EXISTING_WORKS=true
ARK_WEB_SEARCH_MODEL=doubao-seed-2-1-pro-260628
ARK_WEB_SEARCH_MAX_TOOL_CALLS=2

TTS_PROVIDER=mimo
TTS_ENABLED=false
TTS_API_KEY=replace_me
TTS_API_BASE=https://api.xiaomimimo.com/v1
TTS_MODEL=mimo-v2.5-tts
TTS_SPEED=1.25
```

需要启用图片、搜索或语音时，再把对应开关设为 `true`，并填写所需的 API Key。例如：

```dotenv
ARK_IMAGE_GENERATION_ENABLED=true
ARK_WEB_SEARCH_ENABLED=true
TTS_ENABLED=true
TTS_API_KEY=replace_me
```

### 启动

启动机器人：

```powershell
python -m src.main
```

看到“正在连接飞书长连接”后，可以在飞书里私聊机器人测试。

### 飞书应用准备

飞书侧的全部操作见[飞书能力与开放平台配置](./docs/FEISHU_CAPABILITIES.md)，包括创建机器人应用、获取凭证、申请权限、订阅事件、发布版本和逐项验证。

## 技术说明

### 项目开发与调试采用的服务

项目开发和调试时使用的是下表这组模型和服务，相关功能都已跑通。列出这些配置是为了方便复现，不要求部署时原样照搬。图片、资料搜索和语音都有独立开关，只有启用并且实际需要时才会调用。模型 ID 可以换成同一服务商提供的兼容版本；想接入其他服务商，需要修改对应的调用代码。

| 用途 | 已验证配置 | 服务来源 | 调用方式 |
|---|---|---|---|
| 整理故事设定、生成剧本和叙事 | `LLM_MODEL=doubao-seed-2-1-pro-260628` | 火山引擎·火山方舟 | Responses API；代码通过 OpenAI 兼容客户端接入 |
| 识别意图、解析动作和选择模板 | `LLM_INTENT_MODEL=doubao-seed-2-0-mini-260428` | 火山引擎·火山方舟 | OpenAI 兼容 Chat Completions |
| 生成闲聊和简短回复 | `LLM_SOCIAL_MODEL=doubao-seed-2-0-mini-260428` | 火山引擎·火山方舟 | OpenAI 兼容 Chat Completions |
| 执行现成作品资料搜索 | `ARK_WEB_SEARCH_MODEL=doubao-seed-2-1-pro-260628` | 火山引擎·火山方舟 | Responses API + `web_search` |
| 生成场景图和线索图 | `doubao-seedream-5-0-lite-260128` | 火山引擎·火山方舟 | `POST /images/generations` |
| 为角色生成语音 | `mimo-v2.5-tts` | 小米 MiMo | `POST /v1/chat/completions`，SSE 流式音频 |
| 发送消息、建群、创建文档和管理权限 | 飞书开放平台 | 飞书 | `lark-oapi` / OpenAPI / 长连接事件 |

火山方舟的 `web_search` 是文本模型可以调用的搜索工具，不是另一个模型。MiMo 通过 `/v1/chat/completions` 返回流式音频。这些接口细节由 `src/providers/` 下的代码处理，游戏流程只使用整理后的文本、图片、资料和音频。

当前接入服务的官方资料：

- [火山方舟 Responses API 与工具调用](https://www.volcengine.com/docs/82379/1958524)
- [火山方舟图片生成 API](https://api.volcengine.com/api-docs/view?action=ImageGenerations&serviceCode=ark&version=2024-01-01)
- [Seedream 4.0–5.0 提示词指南](https://www.volcengine.com/docs/82379/1829186)
- [小米 MiMo 语音合成 v2.5](https://platform.xiaomimimo.com/docs/zh-CN/usage-guide/speech-synthesis-v2.5)

### 主要技术和版本

| 分类 | 技术 | 已验证版本 | 用途 |
|---|---|---|---|
| Python | Python | 最低 3.11；CI 覆盖 3.11、3.12 | 运行服务和测试 |
| 飞书 | `lark-oapi` | 1.7.3 | 飞书 OpenAPI 与长连接事件 |
| 模型调用 | LangChain | 1.3.15 | 组织模型消息和调用流程 |
| 模型调用 | `langchain-openai` | 1.5.2 | 连接 OpenAI 兼容接口 |
| 模型调用 | OpenAI Python SDK | 3.3.0 | `langchain-openai` 使用的底层客户端 |
| 数据校验 | Pydantic | 2.13.4 | 校验 WorldBrief、GamePlan 和模型输出 |
| HTTP | HTTPX | 0.28.1 | 调用图片、搜索和 TTS 服务 |
| 数据库 | PyMySQL | 1.2.0 | 可选的 MySQL 连接 |
| 数据库 | SQLite | 随 Python 提供 | 默认本地数据存储 |
| 音频 | `imageio-ffmpeg` | 0.6.0 | 获取 FFmpeg 并把语音转成 Opus |

依赖版本以 `requirements.txt` 为准。Windows 上通过 `imageio-ffmpeg 0.6.0` 验证的 FFmpeg 为 7.1；其他操作系统由对应安装包提供可执行文件。

### 数据存储

本地运行默认使用 SQLite，启动时会自动创建 `data/feishuarg.db`，不需要单独安装数据库。游戏进度以及本局创建的群、文档和权限记录都会保存在这里，用于服务重启后的恢复和结束游戏时的资源清理。

需要多人共同维护或部署到长期运行的服务器时，可以改用 MySQL，配置方式见后文的迁移文档。

## 帮助与参考

### 常见问题

#### 为什么开局比较慢？

自由创建需要先生成并校验 GamePlan，再并行准备场景图、线索图和语音。日志中的 `world_compile.*`、`resource_compile.*` 和 `world_deploy.*` 会分别记录耗时。

#### 什么时候会联网查资料？

只有同时满足两个条件才会联网：服务端已经开启资料搜索，并且用户明确引用了现成小说、动漫、影视、游戏或需要核对的现实资料。文本模型先判断当前设定是否缺少关键事实，确实需要时才提出查询；程序会优先使用同一草稿已经保存的结果，并限制搜索次数。原创故事、人数与内容量设置、普通剧情补充都不会触发搜索。关闭 `ARK_WEB_SEARCH_ENABLED` 后，系统不会调用火山 Web Search。相关过程可以通过 `web_search.*` 日志查看。

#### 图片或语音生成失败会影响游戏进行吗？

不会。图片和语音属于表现层；失败时降级为文字，权威状态仍由 Runtime 和 SQLite 保存。

### 进一步阅读

- [飞书能力与开放平台配置](./docs/FEISHU_CAPABILITIES.md)
- [创建、确认与重置流程](./docs/CREATION_FLOWS_AND_RESET.md)
- [GamePlan 编译与资源并行](./docs/GAMEPLAN_COMPILATION_REFACTOR.md)
- [游戏 Runtime 与聊天渠道](./docs/GAME_RUNTIME_AND_CHANNELS.md)
- [MiMo TTS 渠道接入](./docs/MIMO_TTS_INTEGRATION.md)
- [外部作品资料搜索](./docs/EXTERNAL_LORE_SEARCH.md)
- [SQLite 与 MySQL](./docs/SQLITE_MIGRATION.md)

### 许可说明

本项目采用 [MIT License](./LICENSE)。模型、开放平台和云服务仍分别受飞书开放平台、火山引擎和小米 MiMo 的服务条款约束。
