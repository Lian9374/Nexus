# Nexus P3.2 阶段验收报告 — Capability-aware Reconciliation & Autonomous Recovery Engine

| 维度 | 结果 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| RECONCILIATION | PASS |
| CAPABILITY_AWARE_RECOVERY | PASS |
| SAFE_RETRY | PASS |
| TRANSACTION_SAFETY | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P3_3_READINESS | READY |

## 1. 实际完成模块

在既有 Transaction Engine（`applications/commerce/`）与 Agent Harness（`src/nexus/`）基础上原位扩展：
- **数据库迁移**：[V4__capability_modes.sql](../../applications/commerce/src/main/resources/db/payment/V4__capability_modes.sql)（Payment Sandbox 幂等强制开关、可见性延迟、幂等 TTL、PENDING 状态）与 [V6__capability_aware_recovery.sql](../../applications/commerce/src/main/resources/db/commerce/V6__capability_aware_recovery.sql)（扩展 `transaction_effects`，新增 `reconciliation_evidence`、`recovery_jobs`、`manual_review_cases`）。
- **版本化能力注册表**：[ProviderCapabilities.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ProviderCapabilities.java) 按 `(provider_id, operation_type, provider_account_ref)` 管理能力契约、幂等有效期与可见性窗口，未知能力默认保守按 Level D 处理。
- **Payment Sandbox 四级真实行为模式**：[PaymentSandbox.java](../../applications/commerce/src/main/java/dev/nexus/commerce/PaymentSandbox.java) 实现 `LEVEL_A`（幂等+查询）、`LEVEL_B`（仅幂等，查询返回 `501`）、`LEVEL_C`（仅查询+可见性延迟，不强制幂等）、`LEVEL_D`（Opaque，既不强制幂等也不支持查询）。
- **外部证据模型与 8 项校验器**：[ReconciliationEvidenceService.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ReconciliationEvidenceService.java) 持久化不可变证据，严格区分 `EFFECT_CONFIRMED / NO_EFFECT_CONFIRMED / PROVIDER_PENDING / NOT_FOUND / UNKNOWN / CONFLICT`，支持 Webhook `event_id` 去重与迟到事件忽略。
- **确定性恢复策略引擎**：[RecoveryPolicyEngine.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RecoveryPolicyEngine.java)（`recovery-policy-v1`）按优先级评估已提交、外部成功、证据冲突、能力漂移、预算耗尽、PENDING、Level A–D 矩阵与停机开关。
- **外部核对引擎与安全重试**：[ReconciliationEngine.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ReconciliationEngine.java) 与 [RefundTransactions.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RefundTransactions.java)（`safeRetry` 复用原 `effect_id`、`idempotency_key`、`request_fingerprint` 与统一 `ExecutionOwnershipService`）。
- **持久化恢复 Worker 与 Stop Switch**：[RecoveryWorker.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RecoveryWorker.java) 基于 PostgreSQL `FOR UPDATE SKIP LOCKED` 原子领取、支持重启后孤儿任务与过期租约发现、支持停机开关。
- **人工接管**：[ManualReviewService.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ManualReviewService.java) 与仅 `ADMIN` 可调用的核验解决接口。
- **Recovery API 与 Agent 集成**：[TransactionApi.java](../../applications/commerce/src/main/java/dev/nexus/commerce/TransactionApi.java)、[transactions.py](../../src/nexus/integrations/transactions.py)、[commerce_agent.py](../../src/nexus/integrations/commerce_agent.py) 与按 Effect 粒度解除的 [dispatcher.py](../../src/nexus/tools/dispatcher.py)（`RunWriteFence.latch/resolve`）。

## 2. 四类能力恢复场景实际结果（独立 Payment DB Oracle 验证）

证据保存于 [reconciliation-result.json](../../evidence/p3-2/reconciliation-result.json)：
- **Scenario A（Level A：幂等 + 查询，`ORD-1024` / `29900` 分）**：响应丢失入 `UNKNOWN` → Recovery Worker 查询沙箱获取可信回执 → `FINALIZE_LOCAL_STATE` → `COMMITTED`，`external_write_repeated = false`，独立支付库确认 **1** 笔 `29900`。
- **Scenario B（Level B：仅幂等，`ORD-LIVE` / `12500` 分）**：沙箱查询真实返回 `501 QUERY_NOT_SUPPORTED` → 核对策略选择 `RETRY_WITH_EXISTING_KEY`（复用原 `idempotency_key`，共 2 条 Attempt）→ 返回原退款回执并 `COMMITTED`，独立支付库确认 **1** 笔 `12500`。
- **Scenario C（Level C：仅查询 + 2500ms 可见性延迟，`ORD-PARTIAL` / 新增 `4001` 分、累计 `10001` 分）**：首次核对返回 `NOT_FOUND` → 决策 `WAIT_AND_QUERY`（不盲重试、保持 `reserved_minor = 4001`）→ 过可见性窗口后 Worker 复查成功 → `FINALIZE_LOCAL_STATE` → `COMMITTED`，`external_write_repeated = false`，独立支付库确认 **1** 笔。
- **Scenario D（Level D：Opaque，`ORD-PENDING` / `8500` 分）**：核对决策 `REQUEST_HUMAN_REVIEW`，创建 `ManualReviewCase`，状态转 `MANUAL_REVIEW_REQUIRED` 且保持 `reserved_minor = 8500`；非管理员解决返回 `403`；金额不匹配 Webhook 触发 `CONFLICT` 阻断；`ADMIN` 提交经核验回执后幂等本地结账至 `COMMITTED`，独立支付库确认 **1** 笔 `8500`。

## 3. 自动化测试与回归结果

- **Java 单元测试**：`mvn -B -f applications/commerce/pom.xml test` — **9/9 通过**（`RecoveryPolicyEngineTest` 4 项 + `TransactionStateMachineTest` 3 项 + `RefundRulesTest` 2 项）。
- **Python 自动化测试**：`pytest -q` — **269/269 通过**（含 `verify_reconciliation` 与 per-effect `RunWriteFence` 保护测试）。
- **静态检查**：`ruff check` 0 错误、`mypy src` 72 个源文件 0 错误。
- **E2E 与回归**：P3.2 `--reconciliation` **PASS**、P3.1 `--durable`（真实 JVM 崩溃重启）**PASS**。

## 4. 已知限制与延期实验

- 跨工具/跨入口语义等价业务意图统一与多 Agent 分布式资源协调留待 P3.3–P3.4。
- 大规模故障注入矩阵、压测、长时间稳定性测试及大样本模型评测继续延期至 P6（[DEFERRED_EXPERIMENTS.md](../evaluation/DEFERRED_EXPERIMENTS.md)）。

[能力感知恢复架构](../architecture/CAPABILITY_AWARE_RECOVERY.md) · [核对恢复契约](../contracts/RECONCILIATION_CONTRACT.md) · [P3.3 接续](P3_3_HANDOFF.md)
