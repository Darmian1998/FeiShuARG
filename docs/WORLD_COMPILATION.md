# FeishuARG 世界模板、脚本与规则编译

> 状态：MVP 设计基线 v0.1
> 更新日期：2026-08-20

## 1. 目标

用户可以决定自己想玩的主题，但不能直接定义任意规则、状态字段或飞书资源操作。系统通过固定模板把创作自由限制在可验证范围内：

```text
WorldBrief
  → 输入边界检查
  → WorldTemplate
  → WorldCompilerAgent 填充叙事槽位
  → 完整 GamePlan
  → Schema / Secrecy / Reachability / Resource Validator
  → 确定性预演
  → 发起人确认
  → Feishu Runtime 部署
```

当前只使用 `three_act_mystery_v1` 这一套确定性结构模板，支持 1 人单人玩法和 2～6 人多人玩法。内容量分为轻量、完整和丰富；单人和多人都属于正式产品路径。

## 2. 四个不同概念

| 对象 | 含义 | 谁可以修改 |
|---|---|---|
| `WorldBrief` | 用户的主题、玩家身份、冲突、人数、游戏篇幅和内容边界 | 用户与 Agent 共同确认 |
| `WorldTemplate` | 固定状态字段、动作、规则和三幕骨架 | 开发者版本化维护 |
| `GamePlan` | Agent 根据 Brief 和 Template 生成的完整剧本 | WorldCompilerAgent 提议，代码校验 |
| `SessionState` | 本局实际发生的状态和行动 | 只能由 Runtime 事务更新 |

世界脚本和规则必须分离：

- 脚本描述发生什么、玩家看到什么、角色说什么；
- 规则决定什么时候发生、状态如何变化、谁能进入群或打开文档。

Agent 可以生成脚本内容，但不能创建新的规则类型。

## 3. 用户创建模板

模板丰富、自由描述、结构化补充和确定性停止条件的实现与测试见 [CREATION_FLOWS_AND_RESET.md](./CREATION_FLOWS_AND_RESET.md)。

飞书私聊入口先展示创建卡片，而不是让用户面对空白输入框：

```text
🎮 创建一个飞书异界

世界主题       [失联飞船]
一句话钩子     [飞船收到来自未来的求救信号]
游戏篇幅       [短篇] [标准] [长篇]
氛围           [科幻] [轻悬疑] [欢乐] [紧张但不恐怖]
玩家人数       [2] [3] [4] [5] [6]
特殊设定       [其中一人拥有冲突目标]
不要出现       [恐怖、血腥、现实隐私]
生成场景图片   [✅ 开启]

[生成世界预览]
```

对应的 `WorldBrief` 示例：

```json
{
  "brief_id": "echo_ship_v1",
  "template_id": "three_act_mystery_v1",
  "theme": "失联飞船",
  "hook": "飞船收到一份来自七分钟后的航行日志",
  "player_count": 4,
  "content_scale": "standard",
  "tone": ["科幻", "轻悬疑"],
  "special_twist": "其中一人来自未来",
  "forbidden_topics": ["恐怖", "血腥", "现实隐私"],
  "image_enabled": true,
  "voice_enabled": true
}
```

约束：

- 主题、钩子和特殊设定都有长度限制；
- 人数和游戏篇幅必须来自模板允许范围；
- 用户文本始终作为数据处理，不能成为系统提示；
- 用户不能提交规则表达式、飞书资源 ID、状态字段或权限目标；
- 玩家数可以是 1 人单人玩法，或 2～6 人多人玩法。

## 4. WorldTemplate

模板由开发者维护并版本化，定义不可被 LLM 修改的游戏骨架：

```json
{
  "template_id": "three_act_mystery_v1",
  "version": "1.0",
  "player_min": 2,
  "player_max": 6,
  "content_scale_options": ["short", "standard", "long"],
  "allowed_actions": ["investigate", "enter", "reveal", "choose"],
  "allowed_rules": [
    "clue_revealed",
    "timeout_elapsed",
    "investigate_unlocks_clue",
    "enter_requires_clue",
    "stability_delta_on_timer",
    "final_choice_equals"
  ],
  "resource_cleanup_actions": {
    "chat": "delete_chat",
    "docx": "delete_document",
    "doc_permission": "revoke_document_permission"
  },
  "free_creation_limits": {
    "scene_count": 3,
    "clue_ids": ["C00", "C01", "C02", "C03", "C04", "C05"],
    "investigate_action_count": 5,
    "enter_action_count": 3,
    "progression_action_count": 2,
    "choose_action_count": 2,
    "timed_event_count": 1,
    "ending_count": 2,
    "generated_scene_image_limit": 3,
    "generated_clue_image_limit": 1,
    "max_player_label_chars": 48,
    "max_option_chars": 80
  }
}
```

模板负责：

- 三幕数量和每幕目的；
- 动作白名单；
- `RuleId` 白名单；
- 状态变量 Schema；
- 人数和游戏篇幅范围；
- 必需飞书资源类型；
- 安全边界和清理要求。

自由创建复用的是这份结构预算，不会读取或仿写五个固定世界的剧情素材。当前预算固定为 3 个场景、C00～C05 六个线索槽位、5 个调查动作、3 个场景进入动作、2 个证据推进动作、2 个结局选择、1 个剧情脉冲和 2 个结局。动态素材最多生成 3 张场景图和 1 张开局共享线索图；新增场景、逐线索生图或备用动作都会在部署前被拒绝。

规则只能通过 `rule_id + bindings` 实例化，禁止执行 LLM 生成的字符串表达式或代码：

```json
{
  "rule_id": "investigate_unlocks_clue",
  "bindings": {"clue_id": "C02"}
}
```

## 5. 完整 GamePlan

GamePlan 不是世界观简介，而是可以由 Runtime 执行的完整脚本，必须包含：

- 模板 ID、模板版本和 Brief ID；
- 世界标题、前提和初始公共广播；
- 三幕的目标、开场剧情、超时和退出条件；
- 角色公开身份、秘密和个人目标；
- 线索内容、初始拥有者和公开状态；
- 场景及解锁线索；
- 玩家动作目标与规则绑定；
- 定时事件；
- 至少两个结局及触发规则；
- 初始状态变量；
- 飞书资源计划和每项清理动作。

示例幕结构：

```json
{
  "id": "act_1",
  "name": "苏醒",
  "goal": "确认飞船失联原因并找到第一条异常记录",
  "entry_beat": "玩家在无人驾驶舱醒来，舰长失踪。",
  "timeout_minutes": 6,
  "exit_trigger": {
    "rule_id": "clue_revealed",
    "bindings": {"clue_id": "C01"}
  }
}
```

## 6. 编译校验

在任何飞书资源创建前，至少执行以下校验：

### 6.1 Schema

- 禁止未知字段；
- ID 格式和长度合法；
- 三幕、人数和游戏篇幅符合模板；
- `RuleId`、动作和清理动作均来自枚举。

### 6.2 引用完整性

- 角色、线索、场景、事件和结局 ID 唯一；
- 线索拥有者必须是已存在角色；
- 场景引用的解锁线索必须存在；
- GamePlan 必须绑定正确的 Brief 和 Template 版本。

### 6.3 可玩深度契约

通过结构校验并不等于真正可玩。当前固定模板和自由创建结果还必须满足同一套最小运行闭环：

- C00 是开局私人行动授权，C01、C02、C03 只能通过运行时行动解锁；
- C01、C02、C03 各有独立调查动作，C02 和 C03 分别绑定第二、第三场景与前置线索；
- 第一幕公开 C01 后进入第二幕；第二幕必须在计时世界事件发生后公开 C03，才能进入第三幕；
- 两个结局分别拥有独立的 `choose` 动作和明确目标，不接受没有对应结局的通用 `final_decision`；
- 计时事件可以改变状态并开放行动窗口，但不能代替玩家调查或直接结束一幕。

这套契约同时由 `GamePlan.validate_internal_references`、WorldCompilerAgent 的结构化输出提示和跨模板 Runtime 测试约束，避免固定模板与自由创建再次退化成“一次调查后等待结束”。

### 6.4 秘密隔离

- 角色秘密不能出现在 premise、公共广播或公开线索中；
- 编译结果按 public/private 字段存储；
- Narrative Agent 运行时只获得 Viewer Projection。

### 6.5 规则与资源

- GamePlan 使用的规则必须属于模板白名单；
- 动作类型必须与唯一的 `RuleId` 配对，bindings 只能包含 Runtime 实际读取的参数；
- 状态字段必须与模板 Schema 完全一致，模型不能增加自己的状态；
- 不接受任意条件字符串或 `eval` 表达式；
- 资源类型必须与模板完全一致，不能增加外部操作；
- 每个临时群、文档和权限必须声明清理动作。

### 6.6 可达性预演

Pydantic 校验之后还要进行确定性 dry-run：

- 每条关键线索至少存在一条可达路径；
- 每一幕都能进入和退出；
- 超时路径不会让游戏卡死；
- 每个结局都存在合法触发路径；
- 玩家不会在开局同时获得答案和胜利条件。

MVP 的动作空间很小，可以枚举状态转换，不需要让 LLM 判断可玩性。

## 7. WorldCompilerAgent 边界

WorldCompilerAgent 接收已经清洗的 `WorldBrief`、模板的叙事槽位和允许使用的 ID 集合。它输出 Pydantic `GamePlan`，但无权：

- 添加新的状态字段；
- 添加新的动作或规则类型；
- 直接创建群、文档、权限或定时任务；
- 修改玩家身份绑定；
- 绕过校验器。

首次输出失败时可以带校验错误修复一次；仍失败则使用内置固定剧本。

## 8. 发起人预览

校验通过后先返回预览卡，不立即部署：

```text
🌌 世界预览：回声号失联时间线

三幕：苏醒 → 时间裂隙 → 最后航向
角色：4 名
关键线索：4 条
临时群：2 个
受限文档：1 篇
游戏篇幅：标准
图片：开启

用户可以直接说“可以开始了”，也可以用自然语言调整设置。
```

只有发起人自然确认开局后，Orchestrator 才将 GamePlan 交给 Runtime 和 Feishu Adapter；发起人会作为玩家进入本局，开局后的主持工作由 AI Agent 承担，界面不要求输入固定口令。

当前该确认链路已经接通：模板模式使用固定完整脚本，直接进入部署；自由描述模式在确认后才调用一次 WorldCompilerAgent。部署过程统一创建群、角色私聊、图片、文档、权限和资源注册记录。

## 9. 当前代码对应

```text
src/world_schema.py
    Pydantic WorldBrief、WorldTemplate、GamePlan、RuleId 和引用校验

src/gameplan.py
    加载三类对象并执行交叉编译校验

src/application/world_orchestrator.py
    根据创建模式选择固定脚本或 WorldCompilerAgent

src/application/deployment.py
    把已验证 GamePlan 部署成飞书资源

content/world_templates/three_act_mystery_v1.json
    固定三幕规则骨架

content/world_briefs/echo_ship_single_v1.json
    固定模板的单人 WorldBrief

content/echo_ship_single.json
    可以直接部署的单人完整 GamePlan
```

## 10. 下一步

1. 在现有动作 Runtime 基础上补充关键线索和结局的离线可达性 dry-run；
2. 补齐剧情规模等中间配置卡片，并继续优化自然确认体验；
3. 扩展多人动作共识、投票和冲突处理规则；
4. 增加自由描述 GamePlan 修复一次和固定模板降级；
5. 为每个模板建立版本兼容和回归测试。
