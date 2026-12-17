# Provider Capability Contract (P3.1.08)

用于向 Transaction Engine、Recovery Inspector 和 P3.2 Capability-aware Recovery 声明外部支付系统的可信能力边界。能力声明由服务端代码和配置权威提供，禁止由模型猜测供应商是否支持安全重试。

## 数据契约

接口：`GET /api/v1/providers/{provider_id}/capabilities`

```json
{
  "provider_id": "payment-sandbox",
  "supports_idempotency_key": true,
  "supports_lookup_by_reference": true,
  "supports_lookup_by_idempotency_key": false,
  "idempotency_retention": "PERSISTENT_DB",
  "lookup_consistency": "STRONG_READ_AFTER_WRITE",
  "supports_cancellation": false,
  "supports_compensation": false,
  "capability_version": "v1"
}
```

## 字段语义

| 字段 | 含义 | 允许值 |
| --- | --- | --- |
| `provider_id` | 外部供应商稳定标识 | 非空字符串（如 `payment-sandbox`） |
| `supports_idempotency_key` | 是否支持请求幂等键去重与载荷冲突检测 | `boolean` |
| `supports_lookup_by_reference` | 是否支持按外部退款 ID 或 `merchant_reference` 查询 | `boolean` |
| `supports_lookup_by_idempotency_key` | 是否支持直接按 `Idempotency-Key` 查询 | `boolean` |
| `idempotency_retention` | 幂等键保留策略 | `NONE` / `WINDOWED` / `PERSISTENT_DB` |
| `lookup_consistency` | 外部查询读写一致性模型 | `STRONG_READ_AFTER_WRITE` / `EVENTUAL` / `UNKNOWN` |
| `supports_cancellation` | 是否支持退款撤销 | `boolean` |
| `supports_compensation` | 是否支持自动补偿 API | `boolean` |
| `capability_version` | 能力声明版本 | 非空字符串（如 `v1`） |

## `payment-sandbox` 能力依据

严格基于 [PaymentSandbox.java](../../applications/commerce/src/main/java/dev/nexus/commerce/PaymentSandbox.java) 与 [V1__payments.sql](../../applications/commerce/src/main/resources/db/payment/V1__payments.sql) 的实际实现：
- `UNIQUE(tenant, payment_id, idempotency_key)` 持久化于 PostgreSQL，并校验金额、币种和 `merchant_reference` 一致性（`IDEMPOTENCY_CONFLICT`）。
- 提供 `GET /api/v1/refunds/{id}` 与 `GET /api/v1/refunds?merchant_reference=...`，强读后写一致。
- 当前未提供按 `idempotency_key` 查询、退款取消或补偿接口。

## 与 `UNKNOWN` 状态的关联

当 `transaction_effects` 处于 `EXECUTING`、`UNKNOWN` 或 `RECONCILIATION_REQUIRED` 时：
- Effect 视图和 Recovery Inspector 输出自动附带 `provider_capabilities`。
- P3.1 保持保守策略（`retry_allowed=false`，不自动重放外部写入）。
- P3.2 将基于该能力契约执行「先按 `merchant_reference` 查询核对 → 结合证据决定恢复或人工接管」。
