# Reconciliation & Recovery API Contract (P3.2)

所有接口沿用 Commerce Bearer 认证与结构化错误契约。普通 Agent 工具仅可发起受控核对与只读状态查询，不可修改能力声明、恢复策略、资金预留或直接解决人工接管工单。

## 核心管理与恢复端点

| HTTP | 权限 | 行为 |
| --- | --- | --- |
| `GET /api/v1/effects/{effectId}/evidence` | 订单归属 / ADMIN | 查询不可变外部核对证据列表 |
| `POST /api/v1/effects/{effectId}/reconcile` | 事务服务 / ADMIN | 触发一次能力感知型核对与确定性恢复决策 |
| `GET /api/v1/effects/{effectId}/recovery` | 订单归属 / ADMIN | 聚合查询 Effect、证据、恢复作业、人工工单与停机开关状态 |
| `GET /api/v1/recovery-jobs/{jobId}` | 订单归属 / ADMIN | 查询持久化恢复作业状态、预算与下次调度时间 |
| `POST /api/v1/recovery-worker/run-once` | ADMIN | 执行一次恢复 Worker 扫描、租约领取与到期任务处理 |
| `POST /api/v1/recovery-worker/stop-switch` | ADMIN | 开关恢复写停机开关（阻断新外部写，保留查询） |
| `GET /api/v1/manual-reviews/{reviewId}` | 订单归属 / ADMIN | 查询人工接管工单详情 |
| `POST /api/v1/manual-reviews/{reviewId}/resolve` | **仅 ADMIN** | 提交已核验外部结果（`CONFIRMED` 触发幂等本地结账；`NO_EFFECT` 释放预留） |
| `POST /api/v1/webhooks/payment-sandbox` | ADMIN / SERVICE | 可信支付异步通知入口（按 `event_id` 去重、8 项校验、忽略已终态迟到事件） |
| `POST /api/v1/providers/{id}/capabilities/mode` | ADMIN + 测试模式 | 隔离测试模式切换 Level A–D 能力配置 |

## Agent 受控工具端点（`/api/v1/transaction-tools/`）

- `POST /api/v1/transaction-tools/reconcile_transaction` (`effect_id`)
- `GET /api/v1/transaction-tools/query_recovery_status` (`effect_id`)
- `GET /api/v1/transaction-tools/query_transaction_evidence` (`effect_id`)
- `GET /api/v1/transaction-tools/query_manual_review_status` (`effect_id`)

## 恢复结果结构示例

```json
{
  "effect_id": "effect-...",
  "external_effect_certainty": "EFFECT_CONFIRMED",
  "recovery_action": "FINALIZE_LOCAL_STATE",
  "reason_code": "EXTERNAL_EFFECT_CONFIRMED",
  "policy_version": "recovery-policy-v1",
  "recovery_status": "COMPLETED",
  "business_status": "COMMITTED",
  "external_refund_id": "00000000-0000-4000-8000-000000000001",
  "evidence_refs": ["ev-..."],
  "external_write_repeated": false
}
```
