# UNKNOWN 写入保护

AgentRuntime 为每次 Run 启用同一 RunWriteFence。Dispatcher 串行处理有副作用的工具，并持有写入锁直至终态归档与未知状态锁存。写入锁存后后续写调用在实际执行前被拒绝，即使模型换用调用 ID、工具名或任务叙述。只读工具仍由原授权和调度路径管理。

```mermaid
flowchart TD
  A[Write call] --> B[Acquire run fence]
  B --> C{Write blocked?}
  C -- Yes --> D[Deny before executor]
  C -- No --> E[Dispatch and record]
  E --> F{Certainty UNKNOWN?}
  F -- Yes --> G[Set fence then release]
  F -- No --> H[Release fence]
  G --> I[Pause runtime with evidence refs]
```

有效写入发生后响应或 Journal 丢失，不能仅从模型叙述恢复成功状态。P1.4 不提供自动解除保护或跨进程恢复。P3 的事务身份与核对规则通过已有 Middleware 和 Journal 边界接入。 [P3 接入](TRANSACTION_ENGINE_INTEGRATION.md)
