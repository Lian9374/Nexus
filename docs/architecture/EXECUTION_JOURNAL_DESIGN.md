# Execution Journal

```mermaid
stateDiagram-v2
  [*] --> Received
  Received --> Denied
  Received --> Queued
  Queued --> Starting
  Queued --> Cancelled
  Queued --> TimedOut
  Starting --> Succeeded
  Starting --> Failed
  Starting --> Cancelled
  Starting --> TimedOut
  Starting --> Unknown
```

记录调用、执行尝试、工具版本、可信 Actor/Tenant、Run/Session、模型请求、Trace、意图引用、时间、队列等待、终态、外部确定性和可选结果引用。参数使用进程密钥的 HMAC，原文不进入 Journal。执行之前必须成功写入 starting。若终态写入失败，Dispatcher 返回安全错误，写操作确定性降为 UNKNOWN，保留已有启动记录，仍保留去重缓存避免重做。观察器失败计数独立。JSONL 供离线审计，内存适配器没有跨进程耐久性。业务副作用由独立业务端确认。
