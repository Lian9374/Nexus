# P3 事务接入边界

```mermaid
flowchart LR
  A[Authorized tool call] --> B[Trusted transaction middleware]
  B -. future .-> I[Intent ledger / idempotency / reconciliation]
  B --> C[Guarded continuation]
  C --> D[Adapter]
  D --> O[Independent external state]
```

```mermaid
stateDiagram-v2
  [*] --> NotAttempted
  NotAttempted --> NoEffectConfirmed: read completion or evidence
  NotAttempted --> Unknown: write started and result lost
  NotAttempted --> EffectConfirmed: trusted receipt
  Unknown --> EffectConfirmed: future reconciliation
  Unknown --> NoEffectConfirmed: future authoritative negative evidence
```

进程内调用身份用于重复提交保护。业务意图、尝试和外部交易的生命周期各自独立。普通 HTTP 200 不构成写操作权威确认。写操作需要可信 receipt verifier 或明确 fixture 证据。启动后失去响应、取消、异常、输出不一致或终态日志写入失败均保守处理。两个不同 Call ID 的同意图模拟实验证实本地 Dispatcher 会启动两次。跨工具业务级幂等与恢复仍由后续事务系统承担。
