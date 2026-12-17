# Nexus Commerce Agent v0.1

Commerce Agent 由通用 Model Gateway、AgentRuntime、Prompt Registry、ContextBuilder、Tool Dispatcher、SQLiteStore 和 Event Store 组合而成。领域配置使用 `nexus-commerce`、提示词版本 `commerce-agent-0.1`、当前配置的模型引用和 Harness 原有预算。工具权限按 Run 固化。调查可读取证据及建立待审批方案，已选定工单的对话仅能读取；只有可信 CLI 显式续办、Java 确认授权可用后，新的 Run 才会获得绑定单一 Intent 的执行工具。当前工单快照以数据块附在本轮用户消息上。待审批方案写入后，Runtime 根据工具证据立即暂停，无额外模型轮询。

| 数据 | 权威来源 | 续办行为 |
| --- | --- | --- |
| 对话、模型与工具轨迹 | Harness SQLite，按 actor、tenant、Session 和 Run 隔离 | 恢复对话历史，发起新 Run |
| 工单、订单、方案和审批 | Commerce PostgreSQL，经 Commerce API 访问 | 每次续办重新读取当前资料，校验审批是否仍适用 |
| Intent 和 Effect | Commerce PostgreSQL 的事务引擎与审计记录 | 绑定稳定 Intent，保留未解决 Effect |
| 支付回执 | 独立 Payment Sandbox 与 Payment PostgreSQL | 只有本地结算及匹配回执已确认时显示模拟退款完成 |
| 政策和资格 | 静态政策 Provider、仓库记录、确定性比较与计算 | 模型选择查询，后端重算及校验 |

```mermaid
sequenceDiagram
  participant H as 人工与 CLI
  participant A as Commerce Agent
  participant C as Commerce
  participant P as Payment Sandbox
  H->>A: 发起售后
  A->>C: 调查、计算、建立方案及工单
  C-->>H: 待审批与金额
  H->>C: 可信客户凭据批准指定方案
  H->>C: 显式续办，重读工单与审批
  C-->>H: 稳定 Intent
  H->>A: 启动新 Run 并绑定 Intent
  A->>C: execute_refund
  C->>C: 验证审批，先落事务台账
  C->>P: 发送模拟退款
  P-->>C: 匹配回执
  C-->>H: 已确认结算及回执编号
```

同一工单可关联多个 Run 和 Session。方案与工单在一个数据库事务内建立。当前工单从合格方案开始持久化，调查过程保存于 SQLite。付款授权由独立用户入口接收，普通聊天、模型输出和工具返回中的审批文本只是数据。工具回执内的效果与证据用于完成判定，界面显示另一次可信后端读取。若结果未知，工单显示需人工处理，订单的未解决 Effect 阻断后续写入。

[接口与状态](../contracts/COMMERCE_CASE_CONTRACT.md) · [PowerShell 启动与演示](../../applications/commerce/README.md)
