# Nexus P3.2 接续说明

P3.1 已完成 Durable Transaction Execution 基础设施验收（`P3_2_READINESS: READY`），P3.2 可直接基于以下稳定接口与数据表推进 **Capability-aware Reconciliation & Controlled Recovery**：

## 可直接复用的基础能力

1. **Durable Effect Ledger (`transaction_effects`)**：保存稳定 `effect_id`、`intent_id`、`idempotency_key`、`merchant_reference`、`request_fingerprint`、`execution_state`、`external_effect_certainty`、`local_finalization_state`、`ownership_epoch`、`version`。
2. **Execution Attempts (`execution_attempts`)**：按 `(effect_id, attempt_number)` 与 `(effect_id, ownership_epoch)` 追踪每次尝试的派发边界与结果确定性；支持 P3.2 在核对确证后记录受控恢复尝试。
3. **Resource Reservations (`resource_reservations` + `order_items.reserved_minor`)**：`UNKNOWN` / `RECONCILIATION_REQUIRED` 状态下额度持续锁定为 `HELD_FOR_RECONCILIATION`，P3.2 核对出 `EFFECT_CONFIRMED` 后可直接复用 `RefundTransactions.finalizeLocalWithFallback` 消费预留并收敛至 `COMMITTED`，核对出确证 `NO_EFFECT_CONFIRMED` 后按策略释放或安全重放。
4. **Recovery Inspector (`RecoveryInspector`)**：已实现未终结 Effect 查询、分类与幂等本地结账入口（`/api/v1/recovery/effects`、`/api/v1/effects/{id}/inspection`、`/api/v1/effects/{id}/recover`），P3.2 在此接入外部核对器。
5. **Provider Capability Contract (`ProviderCapabilities`)**：已声明 `payment-sandbox` 支持 `supports_idempotency_key=true`、`supports_lookup_by_reference=true`、`supports_lookup_by_idempotency_key=false`、`lookup_consistency=STRONG_READ_AFTER_WRITE`，并已关联至 `UNKNOWN` 视图与检查报告。
6. **隔离故障注入点 (`TransactionFaultInjector`)**：已预留 `F01`–`F08`（默认关闭），可直接用于 P3.2 对账与受控恢复测试。

## 接续约束

- 仅在有可信外部查询证据或受控能力契约证明安全时解除 `UNKNOWN` 阻断。
- 复用同一 `effect_id` 与稳定 `idempotency_key`，禁止更换幂等键重放。
- 保持与横向扩展模块（Nexus Knowledge / Chaos Lab / NexusBench 等）解耦。

[P3.1 验收报告](P3_1_FINAL_REPORT.md) · [持久化事务架构](../architecture/DURABLE_TRANSACTION_EXECUTION.md) · [供应商能力契约](../contracts/PROVIDER_CAPABILITY_CONTRACT.md)
