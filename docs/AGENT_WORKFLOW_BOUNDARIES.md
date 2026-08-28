# Agent 自由决策与确定性工作流边界

> 状态：架构决策 v0.1
> 更新日期：2026-08-20

## 1. 核心原则

FeishuARG 不采用“全部交给 Agent”或“全部写死成流程”两个极端，而采用分级决策权：

```text
Agent 决定：创意上做什么、怎么表达、提出哪些候选方案
Workflow 决定：是否允许、何时执行、状态如何改变、调用哪些飞书接口
Runtime 决定：游戏事实最终是什么
```

判断标准：

- 不影响权威状态、秘密、权限和外部资源的创意选择，可以让 Agent 自由决定；
- 涉及玩家权益、状态真相、并发、费用、权限或不可逆副作用，必须进入工作流；
- 同时具有创意和状态影响的任务，采用“Agent 提议 → Workflow 校验 → Runtime 提交”。

## 2. 三个决策级别

### A0：Workflow Only

完全由确定性代码处理，不调用 LLM：

- 玩家同意与报名；
- Session 和玩家身份定位；
- 状态读取与写入；
- 动作合法性；
- 阶段转换；
- 线索解锁；
- 胜负和结局 ID；
- 群、文档和权限操作；
- 定时事件；
- 幂等、重试、锁和事务；
- token 预算；
- 资源清理和状态重置。

### A1：Agent Proposal + Workflow Approval

Agent 生成结构化候选，工作流决定是否接受：

- 从自由语言中提取玩家动作；
- 判断创建世界还缺哪些细节；
- 在自由讨论中持续提取世界设定并判断创意进展；
- 建议下一次提示或危机节奏；
- 建议生成哪种场景图片；
- 建议 GamePlan 中的角色、线索和剧情节点；
- 建议 NPC 下一步态度；
- 建议结局应该突出哪些行动。

Agent 输出必须是 Pydantic Schema，不能直接产生副作用。

### A2：Agent Autonomous Within Envelope

Agent 可以在明确边界内自由创作，不需要逐句审批：

- 公共广播的具体措辞；
- 私人调查反馈；
- NPC 对话口吻；
- 非关键环境细节；
- 提示的表达方式；
- 结局文案和时间线叙述；
- 图片提示词、构图、光线和氛围；
- 用户创建世界时的下一个自然语言问题。

这些输出仍需经过可见性、安全和长度检查，但 Workflow 不干预每个创意词句。

## 3. 功能分工

| 功能 | Agent 自由决策 | Workflow / Runtime |
|---|---|---|
| 用户创建世界 | 理解多轮自由讨论、概括设定、建议下一问和进入配置 | 低进展检查、token 预算、补充模板和预览确认 |
| WorldBrief | 建议字段内容 | 字段白名单、长度、人数、游戏篇幅和内容边界 |
| GamePlan | 角色、秘密、线索正文、三幕剧情、候选结局 | Schema、RuleId、引用完整性、可达性、资源和清理计划 |
| 玩家自然语言 | 转换为 `ActionProposal` | 白名单动作、目标、前置条件、幂等和状态版本 |
| 公共叙事 | 语气、节奏、emoji、环境描写 | 只能使用 public projection，不能解锁新事实 |
| 私人叙事 | 当前玩家的心理、角色语气、私人提示 | 只能使用该玩家 private projection |
| NPC | 对话措辞、情绪、非关键态度 | NPC 已知事实、位置、关系和可透露线索 |
| 提示系统 | 建议提示内容和强度 | 冷却时间、提示次数、当前阶段和秘密边界 |
| 图片 | image brief、风格、构图 | 开关、额度、安全检查、上传位置和接收者 |
| 定时事件 | 事件广播文案 | 触发时间、状态变化和重复执行保护 |
| 结局 | 结局文案、个人总结、另一条时间线 | 结局 ID、胜负、行动事实和可公开内容 |
| 飞书资源 | 无 | 建群、加人、发消息、文档、权限、删除和清理 |

## 4. 创建世界的混合决策

创建世界是最典型的混合流程。

### 4.1 Agent 可以决定

- 从用户描述中抽取哪些创作信息；
- 如何概括主题和开场钩子；
- 判断初始描述是否已经包含足够创作信息；
- 在模板允许范围内生成哪些角色和线索；
- 如何让用户的补充融入固定脚本。

### 4.2 Workflow 必须决定

- 当前使用哪个模板版本；
- 自由创建最小字段是否齐全：主题、核心异常、玩家身份、玩家目标和氛围；
- 人数和游戏篇幅是否合法；
- 缺失时展示哪份固定补充模板；
- 用户是否按照模板完整提交；
- 人数、游戏篇幅、氛围和内容边界是否合法；
- GamePlan 是否通过 Schema、秘密和可达性校验；
- 是否进入发起人预览；
- 用户确认后才允许部署。

停止公式：

```text
description_is_safe_clear_and_actionable
OR
minimal_world_form_is_complete_and_valid
```

Agent 可以参与多轮创意讨论，并建议什么时候进入开局配置。人数、剧情规模、内容边界和图片开关的具体值由确定性解析器处理；用户是否在表达“沿用当前设置继续”可以由 IntentRouterAgent 提议，但最终值和阶段转换仍由 Workflow 决定。

用户是否在表达“继续下一步”属于自然语言理解，不应该靠穷举所有近义句。处理采用三层结构：明确命令由代码零 token 识别；其余表达由 IntentRouterAgent 结合当前阶段提出白名单动作；Workflow 再检查草稿字段和状态。IntentRouterAgent 可以把“差不多了”判断为继续，但它不能决定从 collecting 直接跳到部署，也不能写入权威状态。

运行中的系统生命周期请求不是单标签分类。IntentRouterAgent 可以一次提出 `exit_game`、`reset_state`、`reset_conversation` 中的一个或多个动作，例如把“结束当前体验，顺便把整局收掉”解析为 `EXIT+RESET_STATE`。Workflow 对每个动作分别检查当前 Session、系统管理员权限和清理边界；Mini 只提出动作集合，不能直接退出玩家、删除对话或清理共享资源。明确表达仍优先使用零 token 解析器，Mini 负责覆盖未被固定句式命中的自然组合，而不是不断扩充近义词表。

Mini 的生命周期上下文是安全投影，不包含角色秘密、完整 GamePlan、Session ID 或其他玩家数据。它只包含是否有运行中的 Session、可见标题、当前用户参与状态、是否为 Session 所有者、系统角色、三个动作的影响，以及最近一次系统生命周期请求与执行结果。确定性快速通道也会记录动作结果，因此“刚才已经退出了，剩下那局也收掉”可以只提出 `RESET_STATE`，不会把已经完成的退出重复当成本轮请求。

自由创意讨论不设置固定轮数。Workflow 只在连续 3 轮低进展、问题重复或接近 token 软预算时展示选择检查点；用户可以继续讨论，不会被强制结束。

## 5. 运行期动作的混合决策

示例：

```text
玩家：“我想悄悄去驾驶舱看看。”
```

处理过程：

```text
NarrativeAgent/action_parse
  → ActionProposal(action="enter", target="bridge")
  → Workflow 校验玩家、Session、位置和前置线索
  → Runtime 事务提交位置变化
  → Viewer Projection
  → NarrativeAgent/private_reply 自由生成反馈
  → Feishu Adapter 发送
```

如果进入条件不成立，Workflow 拒绝动作；Agent 只能为拒绝结果生成自然语言，不能自行让玩家进入。

## 6. 节奏与动态剧情

Narrative Agent 不应该只做文案，它可以拥有有限的导演自由：

- 从当前允许的剧情 beat 中选择更适合的一个；
- 建议现在是否需要提示；
- 在不改变事实的情况下调整紧张、幽默或神秘程度；
- 选择突出哪位玩家的公开行动；
- 为同一 committed event 生成不同表达。

Workflow 为其提供 `DecisionEnvelope`：

```json
{
  "task": "public_broadcast",
  "allowed_decisions": [
    "select_public_beat",
    "adjust_tone",
    "propose_hint",
    "create_image_brief"
  ],
  "forbidden_effects": [
    "change_state",
    "unlock_clue",
    "grant_permission",
    "reveal_private_data"
  ],
  "visible_state": {},
  "budgets": {
    "max_output_tokens": 160,
    "max_images": 1
  }
}
```

Agent 可以在 Envelope 内自由决定，超出部分直接被结构化输出和 Workflow 拒绝。

## 7. 哪些部分以后可以增加 Agent 自由度

### 可以逐步放开

- 世界创建时的问题顺序；
- 非关键支线和环境细节；
- NPC 情绪和措辞；
- 公共剧情 beat 的选择；
- 提示时机建议；
- 图片风格和镜头；
- 结局叙事重点。

### 不应放开

- 权威状态写入；
- 秘密可见性；
- 玩家身份和角色绑定；
- 任意飞书 API 调用；
- 胜负和资源权限；
- 外部工作数据读取；
- token/费用上限；
- 清理目标范围。

## 8. Agent 失败与回退

Agent 的自由不能影响流程可用性：

- 创建需求提取失败：保留旧草稿并用固定问题继续；
- GamePlan 失败：修复一次，然后固定模板；
- 动作解析失败：返回允许动作列表；
- Narrative 失败：使用事件对应的聊天式模板；
- 图片失败：继续文字流程；
- Agent 超时：不回滚已经提交的 Runtime 状态。

## 9. 测试要求

- Agent 建议 ready 但字段不全时，Workflow 必须继续；
- 用户明确完成时，Workflow 必须停止且不再调用 LLM；
- Agent 提议未注册 RuleId 时必须拒绝；
- Agent 生成不存在的线索时不能写入状态；
- Narrative 输出不能改变 committed event；
- 公共输出不能包含其他玩家的 private projection；
- Image Provider 关闭时，Agent 的 image brief 不产生图片调用；
- 超过 token 预算后自动使用确定性模板；
- Agent 不可直接持有或调用 Feishu Adapter。

## 10. 当前落地

当前代码已经实现：

- WorldCompilerAgent 负责世界需求提取和 GamePlan 候选；
- NarrativeAgent 负责运行期语言和 image brief；
- 创建对话的停止由 `WorldCreationService` 决定；
- GamePlan 由 Pydantic 和固定 RuleId 校验；
- 状态、权限、资源和重置由普通代码执行；
- Agent 调用 token 写入 SQLite `llm_usage`。

下一步应优先实现 `DecisionEnvelope` 和 ActionProposal Validator，而不是增加新的 Agent。

NPC 在飞书中的具体呈现方式见 [NPC_PRESENTATION_TECH_ROUTE.md](./NPC_PRESENTATION_TECH_ROUTE.md)。

私聊场景限定智能、范围分类和越权拦截见 [PRIVATE_SCENE_SCOPE.md](./PRIVATE_SCENE_SCOPE.md)。

多人群聊拓扑和 Runtime 真实计时规则见 [MULTIPLAYER_GROUP_AND_TIME_RULES.md](./MULTIPLAYER_GROUP_AND_TIME_RULES.md)。
