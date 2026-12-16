# Claude Code 到 Nexus 的模型通信映射

P0 使用 Claude Code 2.1.336 仅做启动/重试行为观察，内部实现证据来自公开协议和开源对照。Nexus 的具体模块命名属于自身实现。

| CC 参考机制 | 可核验证据 | 设计作用 | Nexus 对应 | 调整及验证 |
|---|---|---|---|---|
| 查询循环与工具反馈 | P0 CC-02/04；Codex run_turn 与 OpenHands ActionBatch | 避免传输驱动执行状态 | ModelProvider / Adapter / ToolResult 映射 | MP-01～06 正反向验证，消息版本沿用 P1.1 |
| 内容块和 SSE 生命周期 | Claude Messages streaming 公开事件 | 明确分片、停止和工具边界 | SSEParser / Normalizer / StreamAssembler | MP-07～19，支持 Chat 独立结束标记 |
| 参数与工具身份 | Claude 的 tool_use / tool_result 内容块 | 跨事件保持关联 | call ID、块 index 与完整 JSON | 并行组装、身份变化、截断消息 |
| 初始化与 provider 映射 | P0 CC-01/03；OpenCode Session API 和公开适配边界 | 可配、可替换 | config / ModelRouter / ProviderRegistry | MP-29，能力未知不自动认定支持 |
| 取消、重试、错误 | P0 CC-24；公开 API 的流内错误与 stop reason | 保留中断和失败语义 | Gateway / HttpTransport / RetryPolicy | MP-20～26，取消真实 loopback 连接 |
| 缓存与用量 | P0 CC-10/13；Claude Prompt Caching | 评估成本和稳定上下文的影响 | Usage / Rates / optional cache_control | MP-27～28，按提供商字段归一 |
| 请求前后事件 | P0 CC-25 与 OTel 观察设计 | 区分逻辑请求与重试 | Observation / InMemoryTelemetry | MP-30，关联 trace 并扫描敏感日志 |

[P0 Claude Code 主报告](claude-code/CLAUDE_CODE_ARCHITECTURE_MASTER.md) · [固定版本开源源码对照](open-source-harness/OPEN_SOURCE_HARNESS_COMPARISON.md) · [Claude Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
