# Nexus P3.1 阶段验收报告 — Durable Transaction Execution Engine

| 维度 | 结果 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| DURABLE_EXECUTION | PASS |
| TRANSACTION_SAFETY | PASS |
| CRASH_RECOVERY | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P3_2_READINESS | READY |

## 1. 实际完成模块

在既有 Transaction Engine（`applications/commerce/`）基础上原位扩展，未另建平行账本或重做业务服务：

- **数据库迁移**：[V5__durable_transaction_execution.sql](../../applications/commerce/src/main/resources/db/commerce/V5__durable_transaction_execution.sql) 扩展 `order_items.reserved_minor` 与 `transaction_effects`（`operation_type`、`resource_reference`、`local_finalization_state`、`execution_owner`、`ownership_epoch`、`lease_expires_at`、`response_evidence_ref` 及状态维度 `CHECK` 约束），新增 `execution_attempts` 与 `resource_reservations`，扩展 `effect_events` 审计列。
- **持久化状态机**：[TransactionStateMachine.java](../../applications/commerce/src/main/java/dev/nexus/commerce/TransactionStateMachine.java) 明确分离 `ExecutionState`、`ExternalCertainty`、`LocalFinalizationState`、`AttemptDispatchState`、`ReservationStatus` 并强制合法转换约束。
- **执行所有权**：[ExecutionOwnershipService.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ExecutionOwnershipService.java) 基于 PostgreSQL 行锁、`(status, version)` CAS、`execution_owner`、单调 `ownership_epoch` 与租约元数据防止并发双派发与过期所有者覆写（F08）；租约过期绝不自动重试支付。
- **资金与资源预留**：[ResourceReservationService.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ResourceReservationService.java) 维护 `Available = Refundable - Confirmed Refunded - Reserved` 与 `RESERVED -> CONSUMED | RELEASED | HELD_FOR_RECONCILIATION` 生命周期。
- **4 段持久化执行管线与幂等本地结账**：[RefundTransactions.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RefundTransactions.java) 拆分 Transaction A（Prepare）→ Transaction B（Acquire Execution）→ External Call（无 DB 锁）→ Transaction C（Record Outcome）→ Transaction D（幂等 Local Finalization，失败降级至 `FINALIZATION_PENDING` 而非丢失外部回执）。
- **恢复检查器**：[RecoveryInspector.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RecoveryInspector.java) 提供 `/api/v1/recovery/effects`、`/api/v1/effects/{id}/inspection`、`/api/v1/effects/{id}/recover`。
- **供应商能力契约**：[ProviderCapabilities.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ProviderCapabilities.java) 与 `GET /api/v1/providers/{id}/capabilities`，并在 `UNKNOWN`/`EXECUTING` 视图和检查报告中关联能力声明。
- **隔离故障注入点**：[TransactionFaultInjector.java](../../applications/commerce/src/main/java/dev/nexus/commerce/TransactionFaultInjector.java) 实现 `F01`–`F08`（默认关闭，仅隔离测试模式 `NEXUS_TRANSACTION_FAULTS=true` + `ADMIN` 可启用）。
- **Agent Harness 集成**：更新 [transactions.py](../../src/nexus/integrations/transactions.py)、[commerce_agent.py](../../src/nexus/integrations/commerce_agent.py)、[commerce.py](../../src/nexus/cli/commerce.py) 以支持新状态契约、`query_refund_intent` 与 `RunWriteFence` 保守保护。

## 2. 前置阶段审计结论

基线 `codex/nexus-p2-3`（`aca6290`）267 项 Python 测试与 2 项 Java 测试均通过。审计确认原实现将 `PREPARED`/`EXECUTING` 合并在单事务 `admit()`，并将外部结果记录与本地账务结算合并在 `settle()`，导致本地结账失败时丢失外部回执并退化为 `UNKNOWN`；且缺少 `execution_attempts`、`resource_reservations`、`ownership_epoch`、恢复检查器及供应商能力契约。本阶段已完成全部升级并修复上述边界缺口。

## 3. 最小进程中断验证结果（真实 JVM 终止 + 重启恢复）

通过 [durable_smoke.py](../../applications/commerce/durable_smoke.py) 在独立 PostgreSQL 16 + 双 Java 进程（Commerce / Payment Sandbox）上执行真实 `Runtime.getRuntime().halt(99)` 进程终止与重启恢复验证，证据保存于 [durable-result.json](../../evidence/p3-1/durable-result.json)：

- **Scenario A（支付成功，结果未保存 — `ORD-1024` / `29900` 分）**：
  - 在 Payment Sandbox 提交退款并响应后、Transaction C 落库前触发 `F04:halt`，Commerce JVM 真实退出（`exit_code = 99`）。
  - 重启前 Commerce 库状态为 `EXECUTING`，独立支付库 Oracle 确认 `PAY-1024` 存在 **1** 条退款（`29900` 分）。
  - 重启后 `GET /api/v1/recovery/effects` 识别为 `EXECUTING_INDETERMINATE`；执行受控恢复转为 `UNKNOWN` 并保持 `HELD_FOR_RECONCILIATION`（`reserved_minor = 29900`）；再次调用 `execute(intent_id)` 返回 `UNKNOWN` 且 `retry_allowed = false`，支付库始终仅 **1** 条退款。
- **Scenario B（外部成功已保存，本地最终更新未完成 — `ORD-NORETURN` / `6000` 分）**：
  - 在 Transaction C 提交 `EXTERNAL_CONFIRMED` 后、Transaction D 前触发 `F05:halt`，Commerce JVM 真实退出（`exit_code = 99`）。
  - 重启后识别为 `EXTERNAL_CONFIRMED_PENDING_LOCAL`（`allowed_next_action = FINALIZE_LOCAL`）；首次调用 `/effects/{id}/recover` 不重新请求支付沙箱，幂等补齐本地 `refund_history` 与 `order_items.refunded_minor = 6000`（`reserved_minor = 0`），状态收敛至 `COMMITTED`。
  - 重复调用 `/effects/{id}/recover` 与 `execute(intent_id)` 均幂等返回 `COMMITTED`，未重复累计退款，支付库始终仅 **1** 条退款（`6000` 分）。

## 4. 实际测试与质量检查

- **Java 单元测试**：`mvn -B -f applications/commerce/pom.xml package` — **5/5 通过**（`RefundRulesTest` 2 项 + `TransactionStateMachineTest` 3 项）。
- **Python 自动化测试**：`pytest -q` — **268/268 通过**（含新增 P3.1 状态契约与 `RunWriteFence` 保护测试）。
- **静态检查**：`ruff check` 0 错误、`mypy src` 72 个源文件 0 错误。
- **端到端与回归验证**：
  - P3.1 `--durable`（含 Scenario A/B 真实 JVM 崩溃重启、并发所有权、`UNKNOWN` 预留保护、Provider Capability、Observability Metrics）：**PASS**（[durable-result.json](../../evidence/p3-1/durable-result.json)）
  - P2.2 `--transactions` 回归（含 `FINALIZATION_PENDING` 降级与幂等恢复、资金预留拦截）：**PASS**（[p2-2-regression.json](../../evidence/p3-1/p2-2-regression.json)）
  - P2.3 `--agent` 回归（E2E-01 至 E2E-11 与跨进程审批续办）：**PASS**（[p2-3-regression.json](../../evidence/p3-1/p2-3-regression.json)）

## 5. 验收门禁核对（G01–G17）

G01–G17 全部满足：无重复退款、无超额退款、无非法状态转换、无执行记录丢失、无未经确认的自动外部重放。

## 6. 已知限制与延期实验

- 自动外部对账、`UNKNOWN` 能力感知恢复、跨入口业务意图统一及多 Agent 分布式调度留待 P3.2–P3.4。
- 大规模故障注入矩阵、压测、长时间稳定性测试及大样本模型评测继续延期至 P6（见 [DEFERRED_EXPERIMENTS.md](../evaluation/DEFERRED_EXPERIMENTS.md)）。

[持久化事务架构](../architecture/DURABLE_TRANSACTION_EXECUTION.md) · [供应商能力契约](../contracts/PROVIDER_CAPABILITY_CONTRACT.md) · [P3.2 接续](P3_2_HANDOFF.md)
