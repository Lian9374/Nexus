# Transactional Outbox & Inbox Event Contract (P3.4)

## 权威事件类型（`outbox_events`）

- `REFUND_COMMITTED`（与 Transaction D 本地结账原子提交）
- `REFUND_OUTCOME_UNKNOWN`（与 Transaction C `UNKNOWN` 落库原子提交）
- `RESOURCE_RESERVATION_RELEASED`（与 `NO_EFFECT_CONFIRMED` 或 `PREPARED` 本地取消原子提交）
- `RECONCILIATION_REQUIRED` / `RECONCILIATION_COMPLETED` / `APPROVAL_REVOKED` / `MANUAL_REVIEW_CREATED` / `CASE_COMPLETED`

## 端点

| HTTP | 权限 | 行为 |
| --- | --- | --- |
| `GET /api/v1/outbox/events` | ADMIN / SUPPORT | 查询 Outbox 持久化事件队列与投递次数 |
| `POST /api/v1/outbox/publish` | ADMIN | 原子领取到期 Outbox 事件并投递至幂等消费者（测试模式支持 `simulate_crash_before_confirm=true`） |
| `GET /api/v1/inbox/records` | ADMIN / SUPPORT | 查询 `inbox_records` 去重记录与 `consumer_audit_log` 实际业务应用次数 |

## 幂等与乱序保护

- `PRIMARY KEY (tenant, consumer_id, event_id)` 防止重复投递产生重复业务处理。
- 按 `(tenant, consumer_id, aggregate_id)` 校验 `aggregate_version`：过时乱序事件标记 `IGNORED_STALE`，绝不覆盖更新版本状态。
