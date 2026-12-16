# P1.5 接续条件

P1.5 CLI 可组合 RuntimeDependencies、AgentConfig、可信主体和 RunRequest。客户端用 run 获取最终结果，或用 stream 订阅同一 Run 的事件和最后的 RunResult。客户端收到取消输入时，用可信主体调用 cancel。get_status 可查询当前快照，状态查询不需要重复执行。

CLI 应保留 Run State、Task Outcome、Termination Reason 及 UNKNOWN 的独立呈现。对于 WAITING_FOR_USER、WAITING_FOR_APPROVAL 和 UNKNOWN，输出所需人工行动及证据引用。当前进程内 API 没有可恢复的暂停句柄和跨进程运行所有权。

```mermaid
flowchart TD
  CLI[P1.5 CLI] --> R[Runtime API]
  P5[P5 Automation] --> R
  R --> C[Context and prompts]
  K[P4 Skills and contribution boundaries] --> C
  R --> D[Dispatcher]
  TX[P3 Transaction middleware] --> D
  R --> V[P2 Domain verifier]
  R --> E[Events and session interfaces]
```

[运行时架构](../architecture/AGENT_RUNTIME_ARCHITECTURE.md) · [演示入口](../../src/nexus/runtime/demo.py)
