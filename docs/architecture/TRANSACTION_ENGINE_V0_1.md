# P2.2 Transaction Engine v0.1

```mermaid
flowchart LR
  A[Agent and Tool Dispatcher] --> M[Transaction Middleware]
  M --> T[Commerce transaction API]
  H[Human approval endpoint] --> P[Proposal and Approval]
  P --> T
  T --> L[(Intent and Effect Ledger)]
  T -->|after local commit| S[Local Payment Sandbox]
  S --> B[(Independent payment database)]
```

Java 服务从可信提案、审批和数据库支付映射建立意图。Python 执行工具只接收 intent_id，并要求它与本次 Run 的可信绑定相同。服务端重新校验令牌、租户、订单归属和当前审批。普通 Commerce 工具及默认 CLI 只有只读权限，Agent 没有批准工具或沙箱支付凭据。

```mermaid
erDiagram
  REFUND_PROPOSAL ||--|| APPROVAL : binds
  REFUND_PROPOSAL ||--o| BUSINESS_INTENT : authorizes
  ORDERS ||--o{ BUSINESS_INTENT : scopes
  BUSINESS_INTENT ||--o| TRANSACTION_EFFECT : claims
  TRANSACTION_EFFECT ||--o{ EFFECT_EVENT : audits
  PAYMENT ||--o{ SANDBOX_REFUND : records
```

```mermaid
flowchart TD
  A[Resolve tenant and service actor] --> B[Lock order and proposal]
  B --> C[Verify approval, expiry and binding]
  C --> D[Recalculate from authoritative rows]
  D --> E[Verify amount, quantity, currency and fingerprint]
  E --> F[Reserve the order in durable ledger]
```

```mermaid
stateDiagram-v2
  [*] --> Prepared
  Prepared --> Executing
  Executing --> Committed
  Executing --> Failed
  Executing --> Unknown
```

```mermaid
sequenceDiagram
  participant A as Agent
  participant T as Transaction Engine
  participant D as Commerce PostgreSQL
  participant P as Payment Sandbox
  A->>T: Execute trusted intent
  T->>D: Validate, record PREPARED and claim EXECUTING
  D-->>T: Local commit
  T->>P: Read payment and then POST with stable key
  P-->>T: Provider receipt
  T->>D: Verify and settle Effect, Intent, amounts, history and approval
  T-->>A: Evidence-bearing result
```

PREPARED 和 EXECUTING 在同一数据库事务中记录，提交后才发出远程请求。订单局部唯一索引保证同一订单同时只有一个活动或未知 Effect。该占用保留至明确终态。已发请求的批准无法撤销，接口会报告执行已开始。不同阶段的事务不跨 HTTP 持有数据库锁。支付回执核对支付 ID、账号租户、商户引用、幂等键、金额、币种和供应商状态。支付结果明确且本地落库后才返回 COMMITTED。

明确的供应商拒绝可认定 NO_EFFECT_CONFIRMED。连接中断、未知响应或本地结算失败保持 UNKNOWN。若连 UNKNOWN 更新也失败，已持久化的 EXECUTING 同样阻止再次派发。重复提交会返回原有状态和引用。对账端点由可信服务读取；本版本不执行自动对账、租约抢占、补偿或跨工具语义解析。

[业务接口](../contracts/TRANSACTION_API_CONTRACT.md) · [P2.3 接续](../phase-reports/P2_3_HANDOFF.md)
