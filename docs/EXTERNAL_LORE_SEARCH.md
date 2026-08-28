# 自由创作的外部作品资料搜索

> 状态：已提供火山方舟 Web Search 内置适配器；启用后是否调用由 Discovery 模型逐轮判断
> 更新日期：2026-08-28

本文以项目自带的火山实现说明搜索工作流。替换搜索服务不会改变“模型提议、Workflow 调用、摘要落库、来源可追溯”的边界。

## 什么时候搜索

自由创作并不是每轮都联网。启用内置火山适配器时，文本模型在原本就会发生的创作理解请求中同时返回 `required / not_needed`：只有用户明确引用现成小说、动漫、影视、游戏、真实人物或可能变化的现实资料，并且已有 `reference_lore` 尚未覆盖新增事实时才搜索。完全原创的世界、已经足够清楚的用户设定、玩法配置和普通剧情补充都不搜索，因此没有增加一轮独立的“是否搜索”模型请求。

相同草稿、相同规范化查询直接复用已经保存的资料；只有用户后来加入新的原作人物、能力、组织或版本范围，模型明确给出新的查询时才允许再次搜索。每次最多保留三个来源。

## 处理边界

搜索仍由 Workflow 执行。文本模型只能先提出决策和查询，不能在创作对话里自主循环调用工具：

```text
Discovery 同时理解设定并判断是否需要搜索
  → not_needed：直接继续当前创作轮次
  → required：Workflow 检查草稿查询缓存
  → Workflow 再向同一个文本模型发起资料搜索请求
  → 整理已确认事实、不可违反的硬约束、可改编空间和不确定项
  → 保存简短摘要与来源链接
  → 把摘要作为 WorldBrief 的参考资料
  → 带 reference_lore 再执行一次有资料约束的创作理解
```

搜索结果不能直接修改权威游戏状态。系统不复制小说原文、角色台词或完整剧情，只提取创作所需的事实。多个版本互相冲突时必须说明差异，不能擅自认定某个二手来源为唯一设定。检索摘要中的“不可违反的硬约束”会作为 Discovery 与 GamePlan 内容生成的强制输入；模型不能用“特殊变异、旁系血脉、失落分支”等理由绕过能力归属、宗门、阵营、时间线或继承限制。

## 内置适配器为什么选择 Web Search

火山方舟 Responses API 原生支持 `tools: [{"type": "web_search"}]`，适合公开网页知识补充，也能与 Function 和 Remote MCP 混用。普通作品资料搜索不需要先引入一个长期运行的 MCP 服务；以后接入官方作品库、百科库或授权资料库时，再把它们作为 MCP 或自定义 Function Provider 加入同一接口。

官方资料见 [火山方舟工具调用](https://www.volcengine.com/docs/82379/1958524) 和 [联网内容插件说明](https://www.volcengine.com/docs/82379/1359519)。这只是项目自带的实现；其他搜索服务可以通过 `LoreSearchProvider` 接入，只要返回规范化摘要、来源和错误类型。

## 内置适配器配置

选择火山 Web Search 适配器时，可使用以下配置：

```dotenv
ARK_WEB_SEARCH_ENABLED=true
ARK_WEB_SEARCH_REQUIRED_FOR_EXISTING_WORKS=true
ARK_WEB_SEARCH_MAX_SOURCES=3
ARK_WEB_SEARCH_MAX_RETRIES=2
ARK_WEB_SEARCH_MODEL=doubao-seed-2-1-pro-260628
ARK_WEB_SEARCH_MAX_TOOL_CALLS=2
```

模型判定 `required` 后，如果账号未开通、搜索失败或响应没有来源链接，当前草稿会停止，不会用模型记忆静默补写。模型明确判定 `not_needed` 的原创或通用设定可以继续；历史草稿没有搜索决策记录时仍使用原有保守校验。

联网服务返回 `429 Too Many Requests` 时，Provider 最多进行两次短退避重试。重试后仍限流则单独返回“搜索服务请求过多”，明确说明这不表示原著中不存在用户提到的内容；该请求不会进入 Discovery，也不会生成未经核对的草稿。

火山错误码 `SetLimitExceeded` 不属于临时限流。它表示账号对当前豆包模型设置的推理额度已达到“安全体验模式”上限，模型服务被暂停；普通文本生成与联网搜索都可能受到影响。Provider 对该错误不重试，直接提示到模型开通页面调整或关闭额度限制，避免产生额外无效请求。

Pro 在不限制工具次数时的一次实测自动执行 6 次搜索，消耗 21,424 tokens；限制为 1 次时是 4,248 tokens，限制为 2 次时实测为 11,221 tokens。高消耗主要来自 Web Search 注入的网页上下文，而不是用户问题本身。当前按产品选择固定每次最多 2 次 Web Search；搜索摘要的 tokens 单独记账，也不重复计入创作对话软预算。

## 调试日志

运行日志可以按 `web_search.` 过滤：

- `web_search.decision`：模型决定搜索或跳过、查询和原因；
- `web_search.cache_hit`：相同草稿查询复用；
- `web_search.request_start / request_attempt / request_complete`：模型名、尝试次数、HTTP 状态、耗时、来源数和 token；
- `web_search.applied / grounded`：资料写入草稿及带资料复核后的结果；
- `web_search.failed / rate_limited / account_limit / http_error`：失败类型和现场状态。

日志不会记录 API Key。

账号开通入口：<https://console.volcengine.com/common-buy/CC_content_plugin>

## 代码位置

```text
src/providers/lore_search.py
    Responses API、来源提取和作品引用检测

src/application/creation.py
    模型搜索决策、草稿级查询缓存和带资料复核

src/world_schema.py
    WorldBrief.reference_lore
```
