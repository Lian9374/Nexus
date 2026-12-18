# Nexus P3.2 — Capability-aware Reconciliation & Autonomous Recovery 架构

本阶段在 P3.1 Durable Transaction Execution 基础上构建能力感知型外部核对与受控自动恢复引擎，解决外部操作处于 `UNKNOWN` 时如何依据供应商真实能力、不可变证据与确定性策略进行核对、安全重试、本地结账或人工接管。

## 1. 参考机制与设计取舍

| 参考体系 | 参考机制 | 解决的问题 | Nexus P3.2 实现 | 设计取舍 |
| --- | --- | --- | --- | --- |
| **Temporal / Restate** | Activity Retry Policy、Durable Invocation、外部副作用幂等边界 | 进程重启后保持重试预算与确定性恢复语义 | PostgreSQL `recovery_jobs` + `RecoveryPolicyEngine`（版本化 `recovery-policy-v1`）+ 持久化预算计数 | 不引入独立编排服务；所有恢复作业复用 PostgreSQL `FOR UPDATE SKIP LOCKED` 与统一执行所有权 |
| **支付系统工程实践** | Idempotency Key、Merchant Reference 查询、对账与 Webhook 去重 | 区分「查询未找到」与「确认未发生」，防重复扣款/退款 | 4 级真实行为 Payment Sandbox（Level A–D）、8 项证据一致性校验、`reconciliation_evidence(tenant, provider_id, event_id)` 去重 | 不依赖模型猜测供应商能力；未验证能力默认按 Level D 保守处理 |
| **分布式可靠性** | Exponential Backoff + Jitter、Lease、CAS、Stop Switch、Manual Handoff | 防止忙轮询、并发重复恢复及不可恢复场景死循环 | `RecoveryWorker` 租约领取 + 退避调度 + Stop Switch（仅暂停新写，保留查询）+ `manual_review_cases` | 优先保障不重复退款与不误释预留，宁转人工不盲重试 |

## 2. 外部状态核对架构

```mermaid
flowchart TD
  U[UNKNOWN / EXECUTING Effect] --> I[Recovery Inspector]
  I --> R[Reconciliation Engine]
  R --> C[Provider Capability Registry]
  R --> Q[Provider Adapter Lookup]
  Q --> E[Evidence Collector & 8-Point Validator]
  E --> P[Recovery Policy Engine v1]
  P -->|EFFECT_CONFIRMED| F[Idempotent Local Finalization]
  P -->|Level A/B Safe Retry| S[Safe Retry Engine - Existing Key]
  P -->|NOT_FOUND / PENDING| W[Recovery Worker - WAIT_AND_QUERY]
  P -->|CONFLICT / Level D / Expired / Budget| H[Manual Review Handoff]
```

## 3. Provider Capability Matrix（Levels A–D）

| 级别 | 能力组合 | Sandbox 真实行为 | 恢复策略 |
| --- | --- | --- | --- |
| **Level A** | Idempotency + Query | 强制 DB 幂等键 + 支持 `merchant_reference` / `idempotency_key` 查询 | 优先查询；确认成功则仅本地结账；`NOT_FOUND` 过可见性窗口且键未过期+授权有效时用原 Key 安全重试 |
| **Level B** | Idempotency Only | 强制 DB 幂等键；查询接口返回 `501 QUERY_NOT_SUPPORTED` | 不调用查询；仅在原 Key 未过期、载荷指纹一致、授权有效且未触停机开关时用原 Key 安全重试 |
| **Level C** | Query Only | 不强制幂等（重复写会产生重复退款）；支持查询及可见性延迟 | 仅查询；首次 `NOT_FOUND` 绝不盲重试，按退避等待并复查，耗尽预算转人工 |
| **Level D** | Opaque Provider | 不强制幂等，查询返回 `501` | 禁止自动重试，立即保留 `UNKNOWN` 与资金预留并创建 `ManualReviewCase` |

## 4. 外部结果确定性与证据模型

严格区分 6 类确定性：`EFFECT_CONFIRMED`、`NO_EFFECT_CONFIRMED`、`PROVIDER_PENDING`、`NOT_FOUND`、`UNKNOWN`、`CONFLICT`。
`ReconciliationEvidenceService` 校验 8 项一致性（Provider、账户/租户、Merchant Reference、Payment Reference、金额、币种、操作类型、外部状态语义）；任一字段不匹配即落库 `CONFLICT`，阻断自动写入并转人工；迟到证据绝不覆盖已 `COMMITTED` 终态。

## 5. Recovery Job 状态机与 Stop Switch

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> RUNNING: FOR UPDATE SKIP LOCKED
  RUNNING --> COMPLETED
  RUNNING --> WAITING_RETRY: Backoff + Jitter
  WAITING_RETRY --> RUNNING: Due or Lease Expired
  RUNNING --> MANUAL_REVIEW: Conflict / Opaque / Budget Exhausted
  RUNNING --> CANCELLED
```

`POST /api/v1/recovery-worker/stop-switch` 启用后：阻断所有新的外部资金写操作（`STOP_RECOVERY`），保留状态查询与证据采集，不丢失未完成作业。

## 6. 人工接管边界与 P3.3 扩展方向

普通客户、Agent 与 LLM 均无权调用 `/api/v1/manual-reviews/{id}/resolve` 或修改能力声明；仅 `ADMIN` 可提交经核验的外部回执触发幂等本地结账或按策略关闭。
P3.3 将在现有 Intent Registry、Effect Identity、Provider Capability 与 Transaction Middleware 之上推进跨入口/跨工具语义业务意图统一。
