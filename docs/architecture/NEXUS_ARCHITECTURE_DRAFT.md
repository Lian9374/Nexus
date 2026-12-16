# Nexus 架构草案
```mermaid
flowchart TD
  Q[工单与可信主体] --> H[Harness]
  H --> M[ModelGateway]
  H --> E[政策检索与只读证据]
  H --> T[Intent API]
  T --> P[权限、审批、额度预留]
  P --> L[(Business Ledger / Outbox)]
  L --> D[恢复 Runtime]
  D --> C[支付 Adapter]
  C --> V[(支付权威状态)]
  V --> R[Reconciliation]
  R --> L
  L --> A[(资金审计)]
  V --> B[Benchmark Oracle]
  L --> B
```
```mermaid
sequenceDiagram
  participant U as 渠道
  participant H as Harness
  participant M as Model
  participant T as Tools
  U->>H: 创建会话或恢复
  H->>H: 配置快照、授权和政策版本
  H->>M: 消息、证据和工具声明
  M-->>H: 流式文本或结构化调用
  H->>T: 校验 schema 和运行权限后调用
  T-->>H: 结构化工具结果
  H->>M: 继续推理或达限退出
```
```mermaid
stateDiagram-v2
  [*] --> New
  New --> Running: bootstrap
  Running --> Paused: approval required
  Running --> Recovering: process exit
  Paused --> Recovering: resume
  Recovering --> Running: verify live authority
  Recovering --> Handoff: unknown external effect
  Running --> Done: verified result
  Handoff --> Done: human verified
```
```mermaid
flowchart LR
  I[配置快照] --> S[绑定会话]
  S --> C[组装上下文]
  C --> K[预算检查与保留证据]
  K --> G[模型调用]
  G --> D[请求 schema 与权限检查]
  D --> E[执行并记录结果]
  E --> C
  G --> J[可选只读子代理]
  J --> C
```
```mermaid
flowchart LR
  T[定时／事件] --> D[按触发键去重]
  D --> Q[持久队列]
  Q --> W[租约或运行时领取]
  W --> P[授权和类型白名单]
  P --> R[核对与告警]
  P -->|失效| H[停止与审计]
```
工具生命周期为 declaration → validation → authorization → dispatch → result → journal。写动作只能通过 Intent API，trust boundary 在模型输出与服务器验证之间、审批主体与执行主体之间、连接器与支付之间。模型产生 Proposal，服务返回可信状态 Pending/Confirmed/Handoff。分离 ModelAdapter、ToolInvoker、IntentService、CapabilityContract、RefundProvider、Auditor；统一错误状态映射。依赖注入用于在同一领域逻辑中替换 provider，组合用于复用鉴权与日志，状态机表达不可逆边界，outbox 只对已写本地事务发出事件。任务预算和运行取消不影响外部交易事实。
最小 API 建议 IntentService.prepare(principal,request,approval,policyRev) → IntentId, version；dispatch(intentId,expectedVersion) → EffectRef；reconcile(effectRef) → outcome；approval 绑定主体、行、金额、币种、政策版本、有效期。聚合维度为租户/订单/币种/订单行；authority recheck 紧靠发放，支付有外部延迟时保留待核对记录。P1 部分退款闭环；P2 完善只读子代理、压缩及核对自动化；P3 开放受治理插件。逐模块设计见映射 CSV。
