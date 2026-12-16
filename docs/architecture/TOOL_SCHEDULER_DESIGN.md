# 工具调度、超时与取消

```mermaid
flowchart LR
  A[Call list] --> G[Group consecutive independent reads]
  G --> L[Bounded queue and concurrency permits]
  L --> R[Collect results in call order]
  A --> W[Write or unknown-effect barrier]
  W --> S[Shared serial lane]
  S --> R
```

```mermaid
flowchart TD
  W[Waiting admission] --> Q[Queue timeout or cancelled]
  W --> X[Execution begins]
  X --> T[Execution or Run deadline]
  X --> C[Token or task cancellation]
  C --> S[Cooperative async cancellation]
  T --> S
  C --> K[Started sync thread keeps its lease]
  T --> K
  K --> F[Observe late completion and release]
```

同一批次最多 256 项，创建的等待任务受批内宽度控制。Scheduler 另有限制活动数与排队数，所有 WRITE/UNKNOWN 以及标记串行的读进入同一串行通道。不同批次的读可与写共存，业务资源冲突由未来事务层处理。批次返回顺序依照输入。独立子项故障不丢弃已经完成的结果。

进程内额度预留分别统计被接受的调用和实际启动尝试。入队、执行及 Run 截止时间独立检查。取消异步调用后等待正常清理，已经启动的同步线程无法强制终止，保留并发许可直到真实结束，迟到结果不覆盖本地终态。仅已声明只读且明确可重试的尝试可按有界策略重试，写与 UNKNOWN 永不自动重试。
