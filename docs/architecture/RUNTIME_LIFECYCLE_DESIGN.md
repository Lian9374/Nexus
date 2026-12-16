# 生命周期、事件和取消

Runtime 按租户、主体校验取消与状态读取。同一个 Run 的 run 和 stream 共享一个任务。同一会话同一时刻只允许一个本地活跃 Run，SessionStore 仍使用比较后写入抵御覆盖。

```mermaid
stateDiagram-v2
  [*] --> Created
  Created --> Running
  Running --> WaitingModel
  WaitingModel --> Running
  Running --> WaitingTool
  WaitingTool --> Running
  Running --> WaitingApproval
  Running --> WaitingUser
  WaitingTool --> Paused
  Running --> Completed
  Running --> Failed
  WaitingModel --> Cancelled
  WaitingTool --> Cancelled
```

取消信号先停止新模型和工具操作，再关闭模型 SSE 或由 Dispatcher 管理工具取消，已发出的同步任务可在后台有界清退。事件流断开后该 Run 继续受自动时限约束，显式取消仍可用。实时模型文本只通过已连接的本地 stream 消费者发送，持久诊断只记录字符数。 [事件与日志](../observability/OBSERVABILITY_DESIGN.md)

```mermaid
flowchart TD
  A[Trusted actor requests cancel] --> B{Run belongs to actor and tenant?}
  B -- No --> D[Reject]
  B -- Yes --> C[Set shared Run cancellation event]
  C --> M[Cancel model task and close SSE]
  C --> T[Dispatcher checks cancellation and drains tools]
  T --> P[Preserve certainty and late-work evidence]
  P --> S[Finalize cancelled run]
  M --> S
```
