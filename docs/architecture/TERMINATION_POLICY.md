# 终止、暂停与任务结果

运行状态由 P1.1 Run.transition 维护。运行正常结束可以是 COMPLETED / UNVERIFIED。显式验证成功才标记 VERIFIED。缺少订单信息时进入 WAITING_FOR_USER，审批待定进入 WAITING_FOR_APPROVAL。

```mermaid
flowchart TD
  A[Finish or control signal] --> B{Cancellation?}
  B -- Yes --> C[Cancelled and retain effects]
  B -- No --> G{Unknown external write?}
  G -- Yes --> P[Pause and reconcile]
  G -- No --> V[Verifier or failure reason]
  V --> O[Completed / paused / failed]
```

时间、模型轮次、模型请求尝试、工具调用、工具执行尝试、Token、价格及上下文均有独立原因。最后一次取消请求不会启动新一轮操作。即使取消获胜，已经观测到的未知副作用也会保留。 [运行状态](RUNTIME_LIFECYCLE_DESIGN.md)
