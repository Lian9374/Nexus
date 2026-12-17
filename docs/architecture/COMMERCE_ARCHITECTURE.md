# P2.1 Commerce 业务架构

```mermaid
flowchart LR
  H[Python Harness] -->|fixed read-only HTTP| C[Commerce Spring Boot]
  U[Authorized human fixture] -->|proposal and approval API| C
  C --> D[(Commerce PostgreSQL)]
  C -->|admin-only status lookup| P[Payment Sandbox]
  S[Dedicated fixture payment client] -->|sandbox refund API| P
  P --> E[(Payment PostgreSQL)]
```

Commerce 使用 Java 21、Spring Boot 3.5.7、Spring MVC、Validation、JDBC、PostgreSQL 16 和 Flyway。模块与支付沙箱按模式装配在各自进程中，使用独立迁移目录、数据库和凭据。JDBC 用于明确租户过滤与加锁。模型与业务数据库之间只使用受控 HTTP。 [Spring Boot 3.5 运行要求](https://docs.spring.io/spring-boot/3.5/system-requirements.html)

```mermaid
erDiagram
  CUSTOMER ||--o{ ORDERS : owns
  ORDERS ||--|{ ORDER_ITEM : contains
  ORDER_ITEM ||--o{ RETURN_REQUEST : requests
  RETURN_REQUEST ||--o| WAREHOUSE_RECEIPT : inspected
  RETURN_REQUEST ||--o{ REFUND_PROPOSAL : quoted
  POLICY ||--o{ REFUND_PROPOSAL : referenced
  REFUND_PROPOSAL ||--|| APPROVAL : bound
  ORDER_ITEM ||--o{ REFUND_HISTORY : projected
  PAYMENT ||--o{ REFUND : records
```

```mermaid
flowchart TD
  A[Authorize actor and tenant] --> B[Load order and item]
  B --> C[Check paid status and return quantities]
  C --> D[Require actual accepted receipt]
  D --> E[Select effective fixture policy]
  E --> F[Check eligibility and calculate with integer minor units]
  F --> G[Clamp to remaining item and order balances]
  G --> H[Return quote and evidence]
```

退款使用实付金额，按申请数量除以购买数量向下取整，并受政策上限、商品剩余和订单剩余共同约束。仓库验收数量限制可报价的退货数量。金额单位为分，计算版本为 v1-floor。政策按退货创建时点和商品分类选取。从数据库取得的检查、规则和回执是权威证据。

```mermaid
stateDiagram-v2
  [*] --> Pending
  Pending --> Approved
  Pending --> Rejected
  Pending --> Expired
  Approved --> Expired
  Approved --> Revoked
  Pending --> Superseded
  Approved --> Superseded
```

备选方案产生新版本和新审批。旧方案被替换时原审批撤销，额度变化也会使历史 APPROVED 记录不可用。指纹覆盖租户、客户、订单、商品、退货、金额、币种、数量、版本及引用证据。付款服务不由审批 API 或 Agent 发起。管理员可用独立的只读令牌读取支付沙箱记录。

Payment Sandbox 按租户和支付 ID 加行锁，先检查供应商幂等键，再原子提交退款记录与支付余额。重复键仅在参数一致时返回原结果。受控环境可模拟提交前失败和提交后响应异常。 [API](../contracts/COMMERCE_API_CONTRACT.md) · [P2.2 接续](../phase-reports/P2_2_HANDOFF.md)
