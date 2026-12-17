# Nexus P3.1 — Durable Transaction Execution 架构

本架构将 P2.2/P2.3 的 Transaction Engine 升级为具备持久化执行边界、执行所有权、资金预留保护、崩溃识别及幂等本地结账能力的事务基础设施。所有资金操作严格限定于隔离的本地 Payment Sandbox。

## 1. 参考机制与设计取舍

| 参考体系 | 参考机制 | 解决的问题 | Nexus P3.1 实现 | 设计取舍 |
| --- | --- | --- | --- | --- |
| **Temporal** | Workflow / Activity 边界、执行历史、Activity 外部副作用幂等 | 进程重启后区分未派发与可能已派发的外部调用 | `transaction_effects` + `execution_attempts` + `effect_events` 持久化记录；4 段本地事务边界 | 不引入 Temporal Server；以 PostgreSQL 单库事务保证最小复杂度可运行闭环 |
| **Restate** | 持久化执行日志、Invocation 状态管理、外部调用结果落盘 | 外部调用成功后本地后续步骤中断导致重复执行 | Transaction C 独立持久化 `EXTERNAL_CONFIRMED` 与外部回执，Transaction D 幂等补齐本地账务 | 暂不实现通用 DAG/Workflow 编排，仅聚焦业务资金副作用控制 |
| **LangGraph** | Checkpoint、Interrupt、Thread State 与外部副作用分离 | Agent 会话恢复时误将对话历史当作业务权威状态 | SQLite 仅保存 Agent 会话与轨迹；PostgreSQL `transaction_effects` 为唯一权威状态；`RunWriteFence` 保持阻断 | 不在 LangGraph/SQLite 层恢复支付；所有状态判断回源 Java Transaction Engine |
| **数据库与分布式事务** | WAL、Idempotency Key、CAS/乐观锁、Lease、Fencing、状态机 | 并发重复派发、超额退款、旧所有者覆盖新状态 | 稳定 `idempotency_key`（不随重试/重启变更）、`version` + `ownership_epoch` CAS、`order_items.reserved_minor` 与 `resource_reservations` | 本地 Fencing Token 保护本地账本更新；因 Payment Sandbox 不校验 Fencing，租约过期绝不自动重试外部退款 |

## 2. 总体架构与边界

```mermaid
flowchart LR
  A[Agent Harness / CLI] --> M[Transaction Middleware & RunWriteFence]
  M --> T[Transaction Coordinator]
  T --> I[Intent Registry & Approval Validator]
  T --> L[(Durable Effect Ledger & Attempts)]
  T --> R[Resource Reservation]
  T --> O[Execution Ownership]
  T --> K[Recovery Inspector]
  T -->|outside DB tx| P[SandboxRefundClient + ProviderCapabilities]
  P --> S[(Independent Payment Sandbox)]
```

核心不变量：
- Transaction Engine 不依赖 LLM 即可独立运行。
- `transaction_effects` 是外部副作用的唯一权威记录，Agent Session 不是权威状态。
- 禁止跨远程 HTTP 请求持有 PostgreSQL 事务锁。
- 禁止在 `UNKNOWN` / `EXECUTING` 状态下自动重放外部退款或释放受保护退款额度。

## 3. 数据模型（`V5__durable_transaction_execution.sql`）

- **`transaction_effects`**：扩展 `operation_type`、`resource_reference`、`local_finalization_state`、`execution_owner`、`ownership_epoch`、`lease_expires_at`、`response_evidence_ref`，并以表级 `CHECK` 约束强制状态维度一致性；局部唯一索引 `transaction_order_active` 覆盖全部未终结状态。
- **`execution_attempts`**：独立记录每次执行尝试（`attempt_id`、`attempt_number`、`execution_owner`、`ownership_epoch`、`request_fingerprint`、`idempotency_key`、`dispatch_state`、`response_evidence_ref`、`error_category`、`outcome_certainty`），与 `transaction_effects` 通过 `(tenant, effect_id, attempt_number)` 和 `(tenant, effect_id, ownership_epoch)` 唯一关联。
- **`resource_reservations` + `order_items.reserved_minor`**：维护 `Available = Refundable - Confirmed Refunded - Reserved`，生命周期为 `RESERVED -> CONSUMED | RELEASED | HELD_FOR_RECONCILIATION`。

## 4. 分离状态维度与状态机

明确分离五个维度：`ExecutionState`、`ExternalCertainty`、`LocalFinalizationState`、`IntentStatus`、`CaseStatus`。

```mermaid
stateDiagram-v2
  [*] --> PREPARED
  PREPARED --> EXECUTING
  EXECUTING --> EXTERNAL_CONFIRMED
  EXECUTING --> NO_EFFECT_CONFIRMED
  EXECUTING --> UNKNOWN
  EXTERNAL_CONFIRMED --> FINALIZING
  EXTERNAL_CONFIRMED --> FINALIZATION_PENDING
  FINALIZING --> COMMITTED
  FINALIZING --> FINALIZATION_PENDING
  FINALIZATION_PENDING --> FINALIZING
  FINALIZATION_PENDING --> COMMITTED
  UNKNOWN --> RECONCILIATION_REQUIRED
```

强制约束：`UNKNOWN` 不得自动转为 `FAILED` 或 `NO_EFFECT_CONFIRMED`；`COMMITTED` 为终态不可回退；`EXTERNAL_CONFIRMED` / `FINALIZATION_PENDING` 仅能向本地结账收敛，绝不重新发起外部退款。

## 5. 4 段持久化执行管线（Durable Execution Pipeline）

```mermaid
sequenceDiagram
  participant C as Caller / Agent
  participant E as RefundTransactions
  participant DB as Commerce PostgreSQL
  participant S as Payment Sandbox

  C->>E: execute(intent_id)
  E->>DB: Tx A (Prepare): 校验 Intent/Approval, 建 Effect(PREPARED), 建 Reservation(RESERVED)
  DB-->>E: Commit A
  E->>DB: Tx B (Acquire): 重验 Approval(撤销线性化边界), CAS 获取 Owner/Epoch, 写 Attempt, Effect=EXECUTING
  DB-->>E: Commit B
  E->>S: External Call (无 DB 锁): POST /refunds (稳定 Idempotency-Key)
  S-->>E: Provider Receipt / Timeout / Fault
  E->>DB: Tx C (Record Outcome): 校验 Owner/Epoch(防 F08), 写 Attempt 结果, Effect=EXTERNAL_CONFIRMED|UNKNOWN|NO_EFFECT_CONFIRMED
  DB-->>E: Commit C
  opt EXTERNAL_CONFIRMED
    E->>DB: Tx D (Local Finalization, 幂等): 消费 Reservation(reserved->refunded), 写 refund_history, 消费 Approval, Effect=COMMITTED
    DB-->>E: Commit D (失败则落 FINALIZATION_PENDING)
  end
  E-->>C: Evidence-bearing Effect View
```

## 6. 执行中断恢复与幂等 Local Finalization

通过 `GET /api/v1/recovery/effects`、`GET /api/v1/effects/{id}/inspection` 和 `POST /api/v1/effects/{id}/recover` 暴露受控恢复能力：

- `PREPARED`（`attempt_count=0`）：分类 `PREPARED_SAFE_TO_EXECUTE`，可在重验审批与约束后进入正常执行。
- `EXECUTING`（进程中断或租约过期）：分类 `EXECUTING_INDETERMINATE`，受控恢复保守转为 `UNKNOWN` 并保持 `HELD_FOR_RECONCILIATION`，**绝不自动重试支付**。
- `EXTERNAL_CONFIRMED` / `FINALIZING` / `FINALIZATION_PENDING`：分类 `EXTERNAL_CONFIRMED_PENDING_LOCAL` / `FINALIZATION_PENDING_LOCAL`，受控恢复直接执行幂等 Transaction D（不调用 Payment Sandbox），多次调用不会重复增加 `refunded_minor` 或生成重复 `refund_history`。
- `UNKNOWN` / `RECONCILIATION_REQUIRED`：分类 `UNKNOWN_RECONCILIATION_REQUIRED`，附带 `provider_capabilities` 交由 P3.2 或人工核对。

## 7. 隔离故障注入点（F01–F08）与 P3.2 接续边界

故障注入默认关闭（需 `NEXUS_TRANSACTION_FAULTS=true` 且仅 `ADMIN` 可通过 `/api/v1/transaction-faults` 配置）：
- `F01`：Tx A 提交后、Tx B 前；`F02`：Tx B 提交后、外部请求前；`F03`：沙箱提交后、响应前；`F04`：收到响应后、Tx C 前（支持 `halt` 真实进程终止）；`F05`：Tx C 提交 `EXTERNAL_CONFIRMED` 后、Tx D 前（支持 `halt` 真实进程终止）；`F06`：Tx D 执行中；`F07`：所有权竞争窗口；`F08`：旧所有者迟到返回保护。

P3.1 **不实现**自动外部对账、UNKNOWN 自动重试、跨工具业务意图统一或通用 Saga 补偿；这些能力将在 P3.2 基于本阶段的 Effect Ledger、Execution Attempt、Recovery Inspector 与 Provider Capability Contract 接续实现。
