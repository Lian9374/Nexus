# Nexus P3.3 接续说明

P3.2 已完成 Capability-aware Reconciliation & Autonomous Recovery Engine 验收（`P3_3_READINESS: READY`）。

## 已就绪的 P3.3 扩展基础

1. **Intent Registry & Effect Identity (`business_intents`, `transaction_effects`)**：已分离业务意图身份、执行状态、外部结果确定性与本地结账状态；P3.3 可在其上扩展 `Intent Resolver` 与 `Canonical Business Identity`，解决不同工具名/不同入口/重规划生成的语义等价操作去重。
2. **Provider Capability Registry (`ProviderCapabilities`)**：已按 `(provider_id, operation_type, provider_account_ref)` 版本化注册，并可与多种业务动作解耦复用。
3. **Reconciliation Engine & Evidence Contract (`ReconciliationEngine`, `ReconciliationEvidenceService`)**：已形成标准化 8 项校验、不可变证据与确定性恢复策略（`RecoveryPolicyEngine`）。
4. **Durable Recovery Worker & Human Handoff (`RecoveryWorker`, `ManualReviewService`)**：PostgreSQL `FOR UPDATE SKIP LOCKED` 持久化作业队列、停机开关与管理员核验闭环已就绪。
5. **Transaction Middleware & Per-Effect Reliability Guard (`transactions.py`, `dispatcher.py`)**：`RunWriteFence` 已支持按 Effect 粒度锁存与可信核对后定点解除。

[P3.2 验收报告](P3_2_FINAL_REPORT.md) · [能力感知恢复架构](../architecture/CAPABILITY_AWARE_RECOVERY.md)
