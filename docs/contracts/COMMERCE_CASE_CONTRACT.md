# Commerce 工单接口

接口前缀 `/api/v1`。所有金额使用整数最小货币单位。Case、Proposal、Approval、Intent、Effect 及沙箱退款每层有独立标识。

| HTTP | 调用方和语义 |
| --- | --- |
| `POST /cases` | 事务服务凭据。提交 `orderId`、`sku`，带 `X-Nexus-Session-Id` 与 `X-Nexus-Run-Id`。校验订单归属和退款资格，在订单锁内原子保存待审批方案与工单。同一商品同一有效方案返回原工单。 |
| `GET /cases` | 当前主体自己的工单，按创建时间倒序，最多 50 条。 |
| `GET /cases/{id}` | 读取本人、本租户的当前工单、订单版本、商品、原因、最小货币单位金额、方案期限、审批、Intent、Effect 和匹配回执。 |
| `GET /cases/{id}/timeline` | 工单快照、相关 Session/Run/Tool Call、审批决定及时间、Effect 审计的独立关联。 |
| `POST /cases/{id}/runs` | 事务服务凭据。提交 `session_ref` 和 `run_ref`，重复 Run 关联幂等。 |
| `POST /cases/{id}/intent` | 事务服务凭据。只为当前可执行的工单登记或返回已有 Intent。最终校验及执行仍由原事务引擎负责。 |
| `POST /approvals/{id}/{action}` | 已有独立客户入口，`action` 取 `approve`、`reject` 或 `revoke`。审批针对不可变报价，服务账号无法代批。 |

工单为业务记录的只读投影。审批等待和授权分别显示为 `AWAITING_APPROVAL` 与 `AUTHORIZED`；拒绝、撤销、过期和取消继承权威记录。订单、仓库、金额等变化导致旧批准失效并显示 `PROPOSAL_CHANGED`。`EXECUTING` 表示执行已开始，`MANUAL_REVIEW_REQUIRED` 表示结果未知或受同订单未解决操作保护。只有事务引擎提交本地结算并确认沙箱回执后，工单才显示 `REFUND_COMPLETED`。并发控制由订单锁、审批锁、稳定 Intent 和活动 Effect 索引共同实现。审批决策写入时间，旧数据允许为空。

工单与方案、订单、Run 的关联审计内容包含合成业务标识。返回文本不能被解释为审批指令。每次续办重新读取工单及实时授权，审批过期、拒绝、撤销及已完成状态均不启动新执行 Run。

[退款事务接口](TRANSACTION_API_CONTRACT.md) · [架构](../architecture/COMMERCE_AGENT_V0_1.md)
