# Claude Code Tool Use 到 Nexus 的实现映射

P0 资料为源码比对版本基线。以下公开机制来自 Claude Code 官方协议以及 P0 固定的 OpenCode、Codex 和 OpenHands 源码摘录。Claude Code 私有函数名和内部队列实现继续保持未知。

| 公开机制 | 可验证行为或证据 | Nexus 实现与调整 | 验证 |
|---|---|---|---|
| 工具定义与发现、内置和扩展 | CC 工具清单及 P0 CC-05/06；OpenCode SessionService | 注册定义分开保存，模型投影省略服务端字段，运行快照 | TR-01–08 |
| 解析与验证 | CC 工具行为文档；OpenHands ActionBatch 准备工作 | ToolCall 的 JSON 参数仍需 Draft 2020-12 校验 | TS-01–10 |
| 权限与生命周期钩子 | CC Permissions、PreToolUse、PostToolUse；OpenCode setPermissions | 可信 RunGrant、入队后再验证、可组合 continuation | PER、MW |
| 多调用调度、并行与取消 | CC 公开并行/子代理行为；P0 Codex run_turn 与 LangGraph Pregel 分析 | 共享有界许可，独立只读并行，保守写通道 | SCH、TE |
| 超时、工具结果及进度 | CC 事件行为、P0 独立错误与观测；OpenHands 事件批次 | 执行与副作用状态分开，独立日志、事件、证据及截断引用 | EJ、SEC、T01–T07 |
| 回传、扩展与会话 | Claude Messages tool_result 语义；CC MCP 与子代理权限公开边界 | v1 ToolResult 与供应商 tool 角色，P1.4/后续接入保持边界 | Fixture 与真实模型联调 |

[Claude Code Tool Use](https://code.claude.com/docs/en/how-claude-code-works) · [权限](https://code.claude.com/docs/en/permissions) · [Hooks](https://code.claude.com/docs/en/hooks) · [固定版本源码对照](open-source-harness/OPEN_SOURCE_HARNESS_COMPARISON.md)
