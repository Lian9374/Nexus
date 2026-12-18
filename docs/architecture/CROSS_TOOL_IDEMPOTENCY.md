# Nexus P3.3 — Cross-tool Semantic Idempotency & Business Intent Resolution 架构

本阶段解决自主 Agent 在工具超时或动态重规划时，通过更换工具名称、参数表达、Tool Call ID、Run ID 或 Session ID 触发同一业务操作重复执行的问题。

## 1. 业务意图级幂等与 Identity / Fingerprint 分离

- **Canonical Business Identity（`CanonicalBusinessIdentity`）**：识别「这是哪一项权威业务义务」，按 `v1|tenant=<t>|op=REFUND|res=RETURN_LINE|obligation=return_line:<ret>|order=<o>|item=<i>|return=<ret>|payment=<p>` 确定性序列化并求 SHA-256 指纹。刻意排除金额、Tool Call ID、Run ID、Session ID、Trace ID。
- **Request Fingerprint**：绑定具体授权载荷（金额、币种、数量、政策版本、审批版本）。
- **关键区别**：若原 299 元退款处于 `UNKNOWN`，模型重规划提交 298 元，二者命中**同一 Canonical Business Identity** 但金额不一致，系统识别为 `INTENT_CONFLICT`（`UNRESOLVED_REFUND_OBLIGATION`），绝不会误判为合法新操作而发起第二笔退款。
- **合法新操作隔离**：同一订单的不同商品（如 `ORD-1024/ITEM-002`）、不同退货明细、不同租户的相同展示单号（`other/ORD-1024`）拥有不同 Canonical Identity，互不误合并、不跨租户泄露。

## 2. 跨工具与跨会话执行链路

```mermaid
flowchart LR
  T1[execute_refund / refund_order_item / refund_return_line / API] --> M[ToolOperationMapping v1]
  M --> N[SemanticNormalizer]
  N --> R[IntentResolver]
  R --> B[(business_identity_registry UNIQUE)]
  R -->|COMMITTED| C[Return Existing Receipt]
  R -->|UNKNOWN / EXECUTING| K[P3.2 ReconciliationEngine]
  R -->|INTENT_CONFLICT / AMBIGUOUS| X[Block Write & Report]
  R -->|NEW_AUTHORIZED_INTENT| E[P3.1 Durable Execution Pipeline]
```

## 3. Tool-to-Intent Mapping（`tool-mapping-v1`）

由可信服务端代码注册，禁止模型修改或自创工具别名：
- `execute_refund` (`transaction-1`) → `BY_INTENT_ID` → `REFUND`
- `refund_order_item` (`transaction-1`) → `BY_ORDER_ITEM` → `REFUND`
- `refund_return_line` (`transaction-1`) → `BY_RETURN_LINE` → `REFUND`
- `direct_api_refund` (`api-v1`) → `BY_PROPOSAL_OR_RESOURCE` → `REFUND`
- 未注册资金写入工具一律拒绝（`UNMAPPED_WRITE_TOOL`）。

## 4. 原子唯一性与冲突决策

- 数据库层通过 `business_identity_registry` 局部唯一索引 `UNIQUE(tenant, identity_fingerprint) WHERE status IN ('ACTIVE','TERMINAL')` 与订单行锁（`FOR UPDATE`）保证并发原子唯一性。
- 已完成（`TERMINAL`）或未终结（`UNKNOWN`/`EXECUTING`/`MANUAL_REVIEW_REQUIRED`）的业务义务，即使重新创建 Proposal 与 Approval，也无法在 `RefundTransactions.create` 中绕过原事务建立第二条有效 Intent。
- 业务身份持久化于 Commerce PostgreSQL，彻底脱离本地 SQLite Session 生命周期，删除或切换会话不会绕过幂等保护。

## 5. 与 P3.2 Reconciliation Engine 的联动及 P3.4 边界

当替代工具（如 `refund_return_line`）命中已有 `UNKNOWN` Effect 时，`IntentResolver.executeViaTool` 绝不新建 Effect 或新幂等键，而是直接路由至 `ReconciliationEngine.reconcile(...)`：Level A/C 查询确证后直接本地结账至 `COMMITTED`；Level D 转人工接管。
完整多 Agent 分布式任务协调、全局分布式 Lease 与跨领域 Saga 补偿留待 P3.4。
