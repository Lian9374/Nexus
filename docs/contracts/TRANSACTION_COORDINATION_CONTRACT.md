# Transaction Coordination & Lease Contract (P3.4)

| HTTP | 权限 | 行为 |
| --- | --- | --- |
| `POST /api/v1/transaction-tools/process_approved_refund` | 事务服务 / Automation Worker | 通过 `TransactionCoordinator` 按 `proposal_id` 统一解析并执行已审批退款 |
| `GET /api/v1/effects/{id}/coordinate` | 订单归属 / ADMIN | 联合查看 Effect、Distributed Lease 与 Compensation Contract |
| `GET /api/v1/effects/{id}/lease` | 订单归属 / ADMIN | 查询分布式租约状态及数据库时钟判定 `expired` |
| `POST /api/v1/effects/{id}/lease/renew` | 活跃 Owner | 心跳续约；校验 `(owner_id, ownership_epoch)` 与 `lease_until > now()`，旧 Owner 返回 `409 STALE_EXECUTION_OWNER` |
| `POST /api/v1/effects/{id}/lease/takeover` | ADMIN / 事务服务 | 仅当 `lease_until <= now()` 时接管并递增 `ownership_epoch`；若原状态为 `EXECUTING` 则保守转 `UNKNOWN`，绝不自动重试支付 |
| `POST /api/v1/effects/{id}/late-evidence` | ADMIN / 事务服务 | 过期 Owner 安全提交迟到外部回执；拒绝覆写状态并落盘 `reconciliation_evidence` 供核对 |
| `GET /api/v1/effects/{id}/compensation` | 订单归属 / ADMIN | 评估补偿能力边界（区分 `PREPARED` 本地取消与外部补偿） |
| `POST /api/v1/effects/{id}/cancel-prepared` | 客户 / ADMIN | 仅允许取消未派发的 `PREPARED` Effect（`attempt_count=0`）并释放本地预留 |
