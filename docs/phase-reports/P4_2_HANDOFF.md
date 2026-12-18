# Nexus P4.2 接续说明

P4.1（Context Compaction & Memory Engine）已验收通过（`P4_2_READINESS: READY`）。

## 已为 P4.2（Skills & Hooks）就绪的扩展边界

1. **`ContextContributor` 协议**（`src/nexus/context/models.py`）：`ContextBuilder` 已支持注入任意 `ContextContributor` 列表，P4.2 的 Skills（领域知识/操作步骤/模板）可直接以 Contributor 形式注入受控上下文，且不会覆盖 P0 系统指令或事务状态。
2. **生命周期扩展点**：Context Build、Compaction（Before/After）、Tool Execution（`ToolHooks` Middleware）、Session Start/End 均已解耦清晰，P4.2 Hooks 可按阶段挂载。
3. **Memory 与 Permission 隔离**：`SQLiteMemoryStore` 与 `MemoryExtractor` 已严格按 `(tenant, owner, agent_scope)` 隔离并拦截敏感/注入内容，未来经审核的 Procedural Memory 可受控晋升为 P4.2 Skill。

[P4.1 验收报告](P4_1_FINAL_REPORT.md) · [Context Engine](../architecture/CONTEXT_ENGINE.md) · [Memory Engine](../architecture/MEMORY_ENGINE.md)
