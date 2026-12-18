# Nexus P4 接续说明

Phase 3（Transaction Engine v1.0）已完成并通过全部门禁（`P4_READINESS: READY`）。后续开发切换至 P4 高级 Agent Harness 能力（Context Compaction、Memory、Skills、Hooks、MCP、Plugin System、Subagents）。

## P4 接入 Transaction Engine v1.0 的稳定契约

1. **统一资金写入入口**：任何新增 Skill、MCP Tool、Plugin 或 Subagent 若涉及资金/外部副作用写入，**禁止**直接调用外部支付 API，必须注册至可信 `ToolOperationMapping` 并经由 `TransactionCoordinator` / `IntentResolver` 执行。
2. **权限最小化**：参照 P3.4 `commerce_agent.py` 三类角色（`nexus-commerce` / `nexus-finance` / `nexus-automation`），Subagent 与外部 MCP 工具默认不继承人工审批或资金写权限。
3. **事件与可观测性**：通过 `outbox_events` / `inbox_records` 订阅业务事件，复用 `GET /api/v1/transaction-metrics` 与结构化 Trace/Journal，为 P6 公平评测保留原始证据与独立支付库 Oracle。

[P3 总结](P3_FINAL_REPORT.md) · [Transaction Engine v1.0 架构](../architecture/NEXUS_TRANSACTION_ENGINE_V1.md)
