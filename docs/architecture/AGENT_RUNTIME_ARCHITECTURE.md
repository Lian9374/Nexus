# Agent Runtime 总体架构

AgentRuntime 的配置和依赖在构造时注入。每个 Run 都有独立的取消事件、预算、进展检测、固定工具快照及写入保护。运行记录由同一运行时实例管理，Session 按租户与会话键存储。生产路径复用现有 Model Gateway、Dispatcher 和 EventSink。

```mermaid
flowchart TD
  API[run / stream / cancel / status] --> R[AgentRuntime]
  R --> S[SessionStore]
  R --> C[ContextBuilder]
  R --> G[Model Gateway]
  R --> D[Dispatcher]
  R --> V[Completion Verifier]
  D --> J[Journal and write fence]
  G --> M[Provider adapters]
  R --> E[EventSink]
  D --> E
```

Runtime API 可供 P1.5 CLI 或 P5 调度器调用。P2 可以注入业务验证器，P3 可在 Dispatcher 上扩展 Middleware，P4 可在可信上下文与注册机制上扩展。运行时不导入 Nexus Knowledge、RAG、真实支付或具体 Commerce 逻辑。 [P1.5 接续](../phase-reports/P1_5_HANDOFF.md)
