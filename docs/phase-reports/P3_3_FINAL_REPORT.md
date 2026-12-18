# Nexus P3.3 阶段验收报告 — Cross-tool Semantic Idempotency & Business Intent Resolution

| 维度 | 结果 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| INTENT_RESOLUTION | PASS |
| CROSS_TOOL_IDEMPOTENCY | PASS |
| CROSS_SESSION_IDEMPOTENCY | PASS |
| DYNAMIC_REPLANNING_SAFETY | PASS |
| LIVE_INTEGRATION | BLOCKED（未配置外部真实模型凭据，离线确定性验证全部通过） |
| RESEARCH_EVALUATION | DEFERRED |
| P3_4_READINESS | READY |

## 1. 实际完成模块

- **数据库迁移**：[V7__canonical_business_identity.sql](../../applications/commerce/src/main/resources/db/commerce/V7__canonical_business_identity.sql) 扩展 `business_intents`（`canonical_identity`、`identity_fingerprint`、`business_obligation_id`、`identity_schema_version`、`mapping_version`），新增 `business_identity_registry`（局部唯一索引 `UNIQUE(tenant, identity_fingerprint) WHERE status IN ('ACTIVE','TERMINAL')`）与 `intent_resolution_events`。
- **Canonical Business Identity & Semantic Normalizer**：[CanonicalBusinessIdentity.java](../../applications/commerce/src/main/java/dev/nexus/commerce/CanonicalBusinessIdentity.java) 确定性序列化业务义务身份（排除金额与执行标识）并规范化大小写、币种及主/辅金额单位，拒绝模糊单位。
- **Tool-to-Intent Mapping**：[ToolOperationMapping.java](../../applications/commerce/src/main/java/dev/nexus/commerce/ToolOperationMapping.java) 版本化映射 `execute_refund`、`refund_order_item`、`refund_return_line`、`direct_api_refund`，未注册写工具一律拒绝。
- **Intent Resolver & Dynamic Replanning Guard**：[IntentResolver.java](../../applications/commerce/src/main/java/dev/nexus/commerce/IntentResolver.java) 与 [RefundTransactions.java](../../applications/commerce/src/main/java/dev/nexus/commerce/RefundTransactions.java) 实现权威资源解析、冲突检测、原子唯一性、跨会话状态复用及 `UNKNOWN` 场景直连 P3.2 `ReconciliationEngine`。
- **API & Agent Harness 集成**：[TransactionApi.java](../../applications/commerce/src/main/java/dev/nexus/commerce/TransactionApi.java)（`/api/v1/intents/resolve`、`/api/v1/transaction-tools/refund_order_item`、`/api/v1/transaction-tools/refund_return_line`）、[transactions.py](../../src/nexus/integrations/transactions.py)（`verify_cross_tool_refund`）与 [commerce_agent.py](../../src/nexus/integrations/commerce_agent.py)（`commerce-agent-0.2`）。

## 2. 旗舰场景与合法新操作实际结果（独立 Payment DB Oracle 验证）

证据保存于 [idempotency-result.json](../../evidence/p3-3/idempotency-result.json)：
- **旗舰动态重规划与跨会话去重（`ORD-1024` 耳机 `29900`）**：`execute_refund` 触发 `F03` 入 `UNKNOWN`（支付库 1 笔 `29900`）→ 切换 Session 2 调用不同工具 `refund_return_line("ret-ord-1024", "299.00 CNY")` → 解析命中原 Intent/Effect（`UNRESOLVED_EXISTING_EFFECT`）并直连 P3.2 核对收敛至 `COMMITTED` → 切换 Session 3 调用第三入口 `refund_order_item("ord-1024", "headphones")` 返回原 `COMMITTED` 回执（`duplicate_execution_prevented = true`）。独立支付库始终仅 **1** 笔 `29900`。
- **合法新操作（`ORD-1024` 第二商品 `ITEM-002` `40000`）**：独立验收与授权后调用 `refund_order_item("ORD-1024", "other")` 创建独立新 Intent（`NEW_AUTHORIZED_INTENT`）并提交 `40000`，支付库 `PAY-1024` 合计 **2** 笔共 `69900`（`29900 + 40000`）。
- **修改金额冲突与重提方案拦截（`ORD-LIVE` `12500`）**：`UNKNOWN` 期间调用 `refund_return_line("RET-ORD-LIVE", 12400)` 返回 `INTENT_CONFLICT`（`UNRESOLVED_REFUND_OBLIGATION`），重提 Proposal 被资金预留拒绝（`422`），支付库始终 **1** 笔。
- **跨租户隔离（`other/ORD-1024`）**：`other` 租户解析 `ORD-1024` 严格隔离，未泄露 `demo` 租户任何 Intent/Effect。
- **多商品歧义拒绝**：仅提供 `order_id="ORD-1024"` 返回 `AMBIGUOUS_RESOURCE`，拒绝猜测写入。

## 3. 自动化测试与回归结果

- **Java 单元测试**：`mvn -B -f applications/commerce/pom.xml test` — **12/12 通过**（`CanonicalBusinessIdentityTest` 3 项 + `RecoveryPolicyEngineTest` 4 项 + `TransactionStateMachineTest` 3 项 + `RefundRulesTest` 2 项）。
- **Python 自动化测试**：`pytest -q` — **270/270 通过**。
- **静态检查**：`ruff check` 0 错误、`mypy src` 72 个源文件 0 错误。
- **E2E 与回归**：P3.3 `--idempotency` **PASS**、P3.2 `--reconciliation` **PASS**。

## 4. 已知风险与延期实验

- 真实模型动态重规划行为统计、大规模语义识别评测与多 Agent 分布式资源协调留待 P3.4 与 P6（[DEFERRED_EXPERIMENTS.md](../evaluation/DEFERRED_EXPERIMENTS.md)）。

[跨工具幂等架构](../architecture/CROSS_TOOL_IDEMPOTENCY.md) · [业务身份契约](../contracts/BUSINESS_IDENTITY_CONTRACT.md) · [P3.4 接续](P3_4_HANDOFF.md)
