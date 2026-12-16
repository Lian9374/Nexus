# Execution Middleware

```mermaid
flowchart LR
  A[Before outer to inner] --> B[Around continuation]
  B --> G[Mandatory permission and input recheck]
  G --> X[Journal starting then executor]
  X --> C[After inner to outer]
  C --> O[Normalize and terminal]
  X --> E[OnError / OnCancellation]
```

Before 可返回重写后的参数，执行入口对实际参数重新检查。Around 的 continuation 仅当前任务、当前中间件范围内可执行一次，不能另开任务或伪造执行成功结果。可信 Actor、Tenant 和分类从注册记录与 Run 绑定取得，框架不接受 hook 自建的上下文。After 与错误/取消钩子按反向顺序执行。后置失败不会转成自动重试。独立事务策略可在环绕层先阻止或包裹执行。实际事务状态、资源冲突与核对仍待 P3。
