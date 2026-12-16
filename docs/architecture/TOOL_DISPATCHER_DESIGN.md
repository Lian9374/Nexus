# Tool Dispatcher

```mermaid
sequenceDiagram
  participant M as Model Gateway
  participant D as Dispatcher
  participant P as Registry and permission
  participant S as Scheduler
  participant J as Journal
  participant I as Tool
  M->>D: ToolCall + trusted ToolExecutionContext
  D->>P: Bind Run and verify exposed definition
  D->>D: Validate params, dedup, reserve budget
  D->>S: Queue execution
  S->>P: Recheck policy and schemas after hooks
  S->>J: Append start record
  S->>I: Execute once
  I-->>D: ToolOutcome
  D->>J: Finalize certainty
  D-->>M: ToolResult
```

相同租户、Session、Run 和 Call ID 下，已完成且摘要相同的已授权调用可命中进程内缓存；执行中重复返回 IN_PROGRESS；同 ID 不同载荷明确拒绝。已拒绝或 UNKNOWN 的回执不会使写操作自动重启。进程内缓存容量耗尽时拒绝新调用，避免逐出记录后意外重放。未注册、未发现、权限不足、输入非法、Run 取消、当前工具版本变化以及额度不足均在执行前返回。ToolResult 增加可选 tool_name / tool_version，旧证据缺字段时仍可读。执行 ID 与意图引用分别归属执行记录和可信调用方。Model Gateway 回传工具角色消息并保留状态、错误码、确定性和重试提示。
