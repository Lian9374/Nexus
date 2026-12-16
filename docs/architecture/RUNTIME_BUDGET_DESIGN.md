# 模型、工具、时间和价格预算

可信 Agent 配置设置上限。RunRequest 的覆盖值只能收紧 P1.1 BudgetLimit。单调时钟测量墙钟运行时间，包括等待模型、工具、排队及重试。进程内暂停结束自动执行，本阶段没有 Resume。

```mermaid
flowchart TD
  A[Before each gateway attempt] --> B[Reserve estimated input plus max output]
  B --> C{Tokens / rate cap / attempts fit?}
  C -- No --> X[Reject before transport]
  C -- Yes --> D[Run provider attempt]
  D --> E[Settle reported usage or charge reservation]
  F[Before tool batch] --> G[Reserve all calls]
  G --> H[Dispatcher reserves attempts before execution]
```

价格上限使用注入的版本化 Rates，在请求前按最高单价预留，供应商未报告成本时使用保守估计。没有费率时启用价格上限将拒绝请求。真实联调绑定既有端点与调用上限，端点未提供可核对价目，实际成本标记未知。 [P1.2 用量核算](TOKEN_AND_COST_ACCOUNTING.md)
