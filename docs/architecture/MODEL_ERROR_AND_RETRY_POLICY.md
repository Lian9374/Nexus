# 模型超时、重试与取消

```mermaid
flowchart TD
  E[Attempt error] --> P{Content exposed?}
  P -->|yes| X[End and preserve known usage]
  P -->|no| R{Transient and budget remains?}
  R -->|no| X
  R -->|yes| W[Exponential backoff and jitter]
  W --> H[Respect Retry-After and remaining deadline]
  H --> A[Attempt same provider]
```

```mermaid
flowchart LR
  U[Caller cancels task or closes iterator] --> G[Gateway cancellation]
  G --> Q[Semaphore wait or retry sleep interrupted]
  G --> I[Close adapter iterator]
  I --> T[Close HTTP body]
  T --> C[Release pool resources]
  G --> L[Attempt and logical cancellation telemetry]
```

HTTP 401/403/404 和协议错误直接返回安全错误。连接异常、临时 5xx、429 或尚未公开内容的中断才能按策略重试。有界重试遵循 Retry-After，并限于同一个 provider。已经发布文本或工具预览即锁定本次尝试，避免在同一用户可见流拼接重试结果。排队、退避和所有尝试共享逻辑截止时间。连接、传输 idle、首内容、有效内容 idle 分别约束。取消保留已知分项用量，主调用使用 asyncio.CancelledError。停在中间的消费者应使用 aclosing。

观测区分 logical 与 attempt，记录 HTTP、错误码、计数、首内容、最后内容、延迟、用量、重试及中断。指标维度使用配置中的 provider 和事件类别；关联 ID 只用于诊断记录。内存 observer 不是资金审计和持久化指标系统。
