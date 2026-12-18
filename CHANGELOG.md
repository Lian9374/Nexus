# Nexus 变更记录

## Transaction Engine v1.0 (Phase 3: P3.1–P3.4)

- **P3.1 Durable Transaction Execution**：4 段持久化执行管线（Prepare / Acquire / Record Outcome / Idempotent Local Finalization）、`execution_attempts`、`resource_reservations`、`RecoveryInspector`、隔离故障注入点（F01–F08）与真实 JVM 崩溃重启验证。
- **P3.2 Capability-aware Reconciliation**：版本化 `ProviderCapabilities`、Payment Sandbox 四级真实能力模式（Level A–D）、8 项外部证据校验器、`RecoveryPolicyEngine`、`RecoveryWorker`（`FOR UPDATE SKIP LOCKED` + Stop Switch）、Webhook 去重与 `ManualReviewService`。
- **P3.3 Cross-tool Semantic Idempotency**：`CanonicalBusinessIdentity`、`SemanticNormalizer`、`ToolOperationMapping`、`IntentResolver`、`business_identity_registry` 原子唯一性、跨工具/跨会话去重与动态重规划保护。
- **P3.4 Multi-Agent Coordination**：`TransactionCoordinator`、`ResourceCoordinator` 确定性锁序、`DistributedLeaseService` + `ownership_epoch` Fencing、`TransactionalOutboxService` + `inbox_records` 幂等消费、`CompensationContract` 与多 Agent 权限隔离。

## v0.1.0

- 统一 CLI 和程序接入的本地 Bootstrap，支持缺省配置、TOML、进程环境和显式覆盖。真实供应商须显式配置，CLI 标出实际 Provider 和 Model。
- 集成统一消息协议、模型网关、工具执行、Agent Runtime、SQLite 历史与检查点、交互 CLI、检查器和 JSONL 导出。
- 修复已暂停的 UNKNOWN Run 允许同会话开始新 Run 的缺口。新预约检查历史执行 Journal 与检查点。
- 新增只读离线 Trace Replay、配置化工件导出和本地 wheel 验证。
- 建立 Commerce 接入指引及可复用的模型、工具、Middleware、Session 和事件扩展边界。

[阶段验收](docs/phase-reports/P1_6_FINAL_REPORT.md)
