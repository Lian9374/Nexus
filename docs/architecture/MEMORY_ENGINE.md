# Nexus P4.1 — Memory Engine 架构

Memory Engine（`src/nexus/memory/`）负责 Agent 跨会话的用户偏好、任务经历与可复用操作经验持久化与检索，与协作者负责的企业知识库（Nexus Knowledge / RAG）保持清晰解耦边界。

## 1. Context vs Memory 与存储设计

- **Context**：单次模型调用的受控输入视图（随窗口与压缩变化）。
- **Memory**：跨会话持久化的结构化长期记忆记录（SQLite `memories` + `memories_fts` FTS5 全文索引，复用 P1.5 SQLite 持久化基础设施，不引入额外向量数据库）。

## 2. 记忆模型与生命周期

[models.py](../../src/nexus/memory/models.py) 定义 `MemoryRecord`（含 `memory_id`、`tenant_id`、`owner_id`、`agent_scope`、`memory_type`、`visibility_scope`、`content`、`source_reference`、`verification_status`、`confidence`、`sensitivity_level`、`retention_policy`、`status`、`version`、`access_count`、`expires_at`）。
- **作用域隔离**：严格按 `(tenant, owner, visibility_scope, agent_scope)` 过滤；跨用户与跨租户记忆零泄露。
- **敏感信息与注入拦截**（[policy.py](../../src/nexus/memory/policy.py)）：确定性拒绝 API Key、Bearer Token、密码、银行卡号、验证码以及伪造审批/忽略授权指令。
- **检索与衰减**（[retrieval.py](../../src/nexus/memory/retrieval.py)）：FTS5 + CJK 子串回退，支持可配置衰减策略（`NONE` / `RECENCY` / `EXPONENTIAL` / `IMPORTANCE_AWARE`），`PINNED` 记忆免受时间衰减；按 `memory_budget_tokens` 裁剪，注入上下文时显式标注为 `untrusted reference data`。
- **更新、替代与删除**：`supersede()` 标记旧版 `SUPERSEDED` 并移除旧 FTS 索引；`delete()` / `clear_owner()` 立即失效 FTS5 索引条目，同时明确原始 Session History 与业务审计记录不受影响。
