# Nexus Harness v0.1 总体架构

```mermaid
flowchart TD
  CLI[CLI or embedded program] --> B[Local Bootstrap]
  B --> R[AgentRuntime]
  R --> C[Context Builder and Prompt Registry]
  R --> G[Model Gateway]
  G --> A[Anthropic, Chat or scripted adapter]
  R --> D[Tool Dispatcher]
  D --> S[Schema, permissions, budget and scheduler]
  S --> T[Tool implementation / HTTP Adapter]
  R --> V[Completion Verifier]
  R --> P[SQLite sessions and events]
  D --> J[Journal and artifacts]
  J --> P
  P --> X[Checkpoint, inspector and trace export]
```

```mermaid
sequenceDiagram
  participant C as Caller
  participant R as Runtime
  participant M as Model Gateway
  participant D as Dispatcher
  participant S as SQLite
  C->>S: Reserve a new run
  C->>R: run or stream
  R->>M: Context and visible tool definitions
  M-->>R: Complete assistant message
  R->>D: Fully assembled tool calls
  D->>S: Durable start marker before external write
  D-->>R: Ordered ToolResults
  R->>S: Append messages, events and checkpoint
  R->>M: Replan from structured results
  R-->>C: Separate runtime state and task outcome
```

Gateway 负责供应商协议、SSE、请求截止时间、重试及用量。Runtime 控制轮次和验证。Dispatcher 对完整工具调用重新检查授权和参数，串行控制有副作用的调用。Core 不依赖具体数据库。CLI 与程序调用共享 Bootstrap，真实和离线 Provider 共用 Runtime。 [网关](MODEL_GATEWAY_ARCHITECTURE.md) · [工具执行](TOOL_EXECUTION_ARCHITECTURE.md) · [持久化](SESSION_PERSISTENCE_ARCHITECTURE.md)

SQLite 保存运行、历史、事件、检查点、Journal 和工件。写入前 Journal 必须提交。响应丢失或进程中断时，当前 Run 的写入保护拦截剩余写操作，持久化预约在同一会话中拒绝新 Run，直到有能力进行可信处理。v0.1 没有自动解除和跨会话、跨 Agent 的语义去重。Replay 单独读取 JSONL，不初始化 Runtime 或数据库。

| Claude Code 参考 | Nexus 对应 |
| --- | --- |
| 上下文、工具行动、结果验证循环 | ContextBuilder、AgentRuntime、CompletionVerifier |
| 会话历史与继续 | SessionStore、每次输入的新 Run |
| 斜杠命令、事件流与调试 | CLI REPL、统一 EventEnvelope、导出及 Replay |
| 工具权限与扩展 | Registry、PermissionEngine、Dispatcher Middleware |

[既有公开行为映射](../research/CC_AGENT_LOOP_MAPPING.md) · [扩展契约](../contracts/HARNESS_EXTENSION_CONTRACT.md)

当前版本仅部署独立 Harness。P2 可接入确定性 Commerce 服务，P3 扩展事务核对，知识、完整上下文压缩、长记忆、MCP、Skills、Subagents 和自动化各有后续边界。
