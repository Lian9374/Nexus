# Nexus Transaction Engine v1.0 总体架构

Nexus Transaction Engine v1.0 是面向隔离模拟环境的事务感知型 Agent 后端基础设施，完整整合 P3.1–P3.4 能力，无重复账本、无平行幂等表、无绕过路径。

## 端到端统一调用链

```text
Business Intent → Canonical Identity → Transaction Coordinator → Authorization
  → Resource Reservation (Amount + Quantity) → Execution Ownership (Lease + Epoch)
  → Effect Ledger → Durable 4-Stage Execution → Provider Adapter (Levels A–D)
  → Capability-aware Reconciliation & Safe Retry → Idempotent Local Finalization
  → Transactional Outbox & Inbox Idempotent Consumer
```

## 核心能力清单（v1.0 开发版）

1. **Business Identity（P3.3）**：`CanonicalBusinessIdentity`、`SemanticNormalizer`、`ToolOperationMapping`、`IntentResolver`、`business_identity_registry` 跨工具/跨会话原子唯一性。
2. **Authorization & Policy（P2.2–P3.3）**：独立人工审批、指纹绑定、撤销线性化边界、多 Agent 最小权限隔离（Customer / Finance / Automation / Admin）。
3. **Durable Execution（P3.1）**：4 段本地事务边界（Prepare / Acquire / Record Outcome / Idempotent Local Finalization）、`execution_attempts`、`RecoveryInspector`、真实进程崩溃可恢复。
4. **Capability-aware Reconciliation（P3.2）**：版本化 `ProviderCapabilities`、Payment Sandbox Levels A–D、`ReconciliationEvidenceService` 8 项校验、`RecoveryPolicyEngine`、`RecoveryWorker`（`FOR UPDATE SKIP LOCKED` + Stop Switch）、`ManualReviewService`。
5. **Multi-Agent Coordination & Event Reliability（P3.4）**：`TransactionCoordinator`、`ResourceCoordinator` 确定性锁序、`DistributedLeaseService` + `ownership_epoch` Fencing、`TransactionalOutboxService` + `inbox_records` 去重、`CompensationContract`。

## 明确边界声明

- 本版本为隔离模拟环境下的开发里程碑，**不代表生产级支付系统认证**。
- 不宣称无条件 Exactly-once 或未经验证的大规模压力容灾能力。
- 未来 P4（Skills / Hooks / MCP / Plugins / Subagents）所有资金写入工具均须通过统一 `TransactionCoordinator` 与 `ToolOperationMapping` 接入。
