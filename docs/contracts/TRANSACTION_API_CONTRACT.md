# Sandbox Transaction API

所有 ID 均由服务端发放。API 沿用 Commerce Bearer 和结构化错误。独立 `NEXUS_TRANSACTION_AGENT_TOKEN` 绑定本地演示客户，Commerce Java 到 Payment Sandbox 使用单独的 `NEXUS_TRANSACTION_PAYMENT_TOKEN`。后者只设置在 Java 服务环境。

| HTTP | 行为 |
| --- | --- |
| POST /api/v1/intents | 输入 proposal_id；仅已批准、有效且状态匹配的方案可登记 |
| GET /api/v1/intents/{id} | 按租户及订单归属读取业务意图 |
| POST /api/v1/intents/{id}/cancel | 通过人工可信入口在派发前取消 |
| GET /api/v1/transaction-metrics | 管理员读取租户级运行指标 |
| GET /api/v1/orders/{id}/intents?status= | 查询订单下的业务意图，状态筛选可选 |
| POST /api/v1/intents/{id}/execute | 启动或返回现有执行；若含 JSON，只允许相同的 intent_id |
| GET /api/v1/intents/{id}/effects | 查询持久业务效果 |
| GET /api/v1/effects/{id} | 查询副作用状态、确定性和外部退款 ID |
| GET /api/v1/orders/{id}/refunds | Commerce 保存过的业务退款历史 |

固定 `/api/v1/transaction-tools/` 入口支持方案创建、方案查询、意图登记、执行和事务查询。审批查询复用只读 Commerce 工具，人工审批保留在独立受信端点。执行入参无金额或批准标记。请求关联 Run、Call、Execution 与 Trace，Effect 表保存稳定供应商键。

COMMITTED 和 EFFECT_CONFIRMED 同时出现时才有外部退款 ID。UNKNOWN 或 EXECUTING 表示需要核对，retry_allowed 始终为 false。ToolResult 对未知结果保留 Effect 引用并暂停。明确的业务拒绝可返回 REJECTED / NOT_ATTEMPTED。常见错误包括 APPROVAL_REQUIRED、APPROVAL_EXPIRED、APPROVAL_REVOKED、APPROVAL_MISMATCH、EXTERNAL_OUTCOME_UNKNOWN、LEDGER_UNAVAILABLE 和 REFUND_LIMIT_EXCEEDED。

[OpenAPI](../../contracts/commerce/transaction-openapi.json) · [注册及 Middleware](../../src/nexus/integrations/transactions.py) · [先前 Commerce API](COMMERCE_API_CONTRACT.md)
