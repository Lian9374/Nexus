# Nexus P4.1 — Context Engine & Context Compaction 架构

Context Engine 复用并扩展既有 `ContextBuilder`（[context.py](../../src/nexus/runtime/context.py)），在保证原始消息永不丢失与模型 Tool Calling 协议完整性的前提下，支持多轮长任务自动/手动压缩及关键业务状态保护。

## 1. 参考机制与架构吸收

基于 P0 文档证据（`11_Context_Compaction.md`、`12_Memory_System.md` — Claude Code 公开文档 `DOCUMENTED`，内部 CLI 源码 `UNKNOWN`）及 LangGraph / Anthropic Context Engineering 公开资料：

| 参考体系 | 参考机制 | 解决的问题 | Nexus P4.1 实现 | 设计取舍 |
| --- | --- | --- | --- | --- |
| **Claude Code** (`DOCUMENTED`) | 自动/手动 `/compact`、指令保持、保留关键上下文 | 长对话突破上下文窗口导致任务中断或遗忘关键约束 | `ContextCompactor` + `TokenBudgetManager`（软阈值 0.75 / 硬阈值 0.90）+ CLI `/compact` 与 `/context` | 内部阈值与摘要算法为独立确定性实现，不虚构未公开源码 |
| **Anthropic Context Engineering** | 工具结果精简、结构化摘要、数据与指令分层 | 大型 ToolResult 挤爆输入窗口、Prompt Injection 越权 | `compress_tool_result_message` 保留关键业务字段与 `source_artifact`；摘要与记忆显式标注为 `untrusted data` | 关键业务字段（金额、Effect ID、确定性）优先确定性提取而非依赖 LLM 复述 |
| **LangGraph** | 检查点与上下文边界隔离 | 摘要失败或并发压缩破坏历史一致性 | `session_summaries` 乐观锁版本控制（`expected_version`）；摘要失败自动回退确定性压缩 | 原始消息永久保留于 `messages` 表，压缩仅生成受控上下文视图 |

## 2. Context Build Pipeline

```mermaid
flowchart TD
  A[Agent Loop] --> B[ContextBuilder.build]
  B --> C[Collect System/Domain Prompts + Facts + Contributors]
  C --> D[MemoryRetriever - Scoped & Budgeted]
  D --> E[CriticalStateProtector - Pin P0 States]
  E --> F[TokenBudgetManager.assess]
  F -->|Soft / Hard Threshold| G[ContextCompactor - Tool Compress + Incremental Summary]
  G --> H[Validate Critical Refs & Atomic Save Summary]
  F -->|OK| I[Assemble Protocol-Safe Messages]
  H --> I
  I --> J[Model Gateway]
```

## 3. Token Budget 与硬限制

`TokenBudgetManager`（[budget.py](../../src/nexus/context/budget.py)）严格区分 `context_window_limit`、`output_reserve`、`context_input_budget`、`soft_threshold_ratio`、`hard_threshold_ratio` 与 `compaction_budget_tokens`；`TokenCount` 区分 `PROVIDER_ACTUAL / LOCAL_ESTIMATE / CONSERVATIVE / UNKNOWN`，绝不将未知用量记为 0。若保留必要 P0 上下文及未完成 ToolCall 后仍超硬限制，抛出 `RuntimeStop(CONTEXT_LIMIT_EXCEEDED, "CONTEXT_BUDGET_EXCEEDED")` 安全暂停。

## 4. Critical State Protector 与压缩失败恢复

[CriticalStateProtector](../../src/nexus/context/protection.py) 提取并锁定 P0 关键状态（`tenant`、`actor`、`case_ids`、`intent_ids`、`unresolved_effects`、`pending_tool_calls`、`evidence_references`、`has_unknown_external_effect`）。
- 任何候选摘要若遗漏未解决 Effect 或包含越权/伪造授权声明，立即拒绝并回退至确定性摘要。
- 摘要模型超时或报错时，原消息与旧有效摘要不受影响，自动降级至确定性压缩。
- 未配对 ToolCall / ToolResult 的 Run 绝不被截断或压缩；并发压缩通过 `SQLiteStore.save_summary(..., expected_version=...)` 拒绝脏覆写。
