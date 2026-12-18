# Nexus P3.4 — Multi-Agent Transaction Coordination 架构

本阶段实现多执行者（Customer Service Agent、Finance Agent、Automation Worker、Human Operator）共享同一权威事务状态的并发控制、分布式租约与 Fencing、资源锁序、Transactional Outbox/Inbox 与受控补偿边界。

## 1. 参考机制与设计取舍

| 参考体系 | 参考机制 | 实际问题 | Nexus P3.4 实现 | 设计取舍与已知限制 |
| --- | --- | --- | --- | --- |
| **PostgreSQL 并发控制** | 行锁 (`FOR UPDATE`)、`SKIP LOCKED`、唯一索引、乐观锁 CAS | 多 Agent 并发退款双派发、共享余额超退、死锁 | `ResourceCoordinator` 统一锁序（Payment Ref → Order → Item → Return）+ `order_items` 金额/数量双约束 | 仅单库 PostgreSQL 协调，不引入 Redis/etcd；跨库分布式锁暂不在范围 |
| **分布式协调** | Distributed Lease、Heartbeat、Fencing Token (`ownership_epoch`) | Worker 失联接管后旧所有者迟到覆盖权威状态 | `DistributedLeaseService` 基于数据库时钟 `now()` 判断过期；接管递增 `ownership_epoch` 且保守转 `UNKNOWN` | 本地 Fencing 保护本地状态更新；因外部支付商不校验 Fencing，接管绝不自动重试支付 |
| **可靠事件机制** | Transactional Outbox + Inbox + Aggregate Version 乱序保护 | 本地退款提交后事件发布失败或崩溃重投导致重复消费 | `TransactionalOutboxService` 同事务写 `outbox_events`，`FOR UPDATE SKIP LOCKED` 投递，`inbox_records` 去重 | 进程内持久化消费者闭环，暂不强制接入 Kafka/RabbitMQ |
| **分布式业务事务** | Saga / Compensation Contract / Forward Recovery | 误将退款当作数据库回滚或编造撤销接口 | `CompensationContract` 区分「派发前本地取消预留」与「外部补偿」；外部不支持撤销时走前向本地结账或人工 | 完整跨领域复合 Saga 留待 P5 |

## 2. 多执行者统一协调架构

```mermaid
flowchart TD
  A[Customer Service Agent] --> C[TransactionCoordinator]
  F[Finance Agent - Read & Reconcile] --> C
  W[Automation Worker] --> C
  H[Human Operator / Admin] --> C
  C --> IR[IntentResolver & BusinessIdentityRegistry]
  C --> RC[ResourceCoordinator - Ordered Locks]
  C --> DL[DistributedLeaseService & Fencing]
  C --> RT[RefundTransactions - 4-Stage Pipeline]
  C --> RE[ReconciliationEngine & RecoveryWorker]
  C --> OB[TransactionalOutbox & Inbox Consumer]
  RT -->|outside DB tx| PS[(Independent Payment Sandbox)]
```

## 3. 并发控制与租约边界

- **多执行者同义务并发**：不同入口（`execute_refund`、`refund_return_line`、`process_approved_refund`）经 `IntentResolver` 收敛至同一 Canonical Identity 与唯一 Effect，仅 1 个执行者取得外部派发资格。
- **共享余额并发**：`order_items.reserved_minor/reserved_quantity` 与 `orders.total_minor` 在事务内受行锁保护，不同 Intent 并发争抢共享订单余额时无法突破上限；不同订单可完全并行。
- **过期租约与迟到证据**：租约过期接管递增 `ownership_epoch` 并转 `UNKNOWN`（绝不盲重试）；旧 Owner 续约与直接修改被 `STALE_EXECUTION_OWNER` 拒绝，迟到外部回执经 `/effects/{id}/late-evidence` 安全落入 `reconciliation_evidence` 供当前合法执行者核对。
