# Context & Memory CLI & Extension Contract (P4.1)

## CLI 命令（`nexus chat` / REPL）

| 命令 | 行为 |
| --- | --- |
| `/context` / `/context stats` / `/context inspect` / `/budget` | 展示当前模型、Context Window、Output Reserve、Input Budget、估算 Token、压缩触发状态、摘要版本、活跃记忆数与 P0 保护状态数 |
| `/compact` | 手动触发当前会话上下文压缩，原子持久化 `SessionSummary` 并输出压缩前后估算 Token、保留关键状态数与摘要版本 |
| `/memory` / `/memory list` | 列出当前用户在当前租户下的活跃长期记忆 |
| `/memory search <query>` | 基于 FTS5 + Decay 排序检索相关长期记忆 |
| `/memory add <content>` | 经敏感词与注入过滤后显式保存长期记忆 |
| `/memory forget <memory_id>` | 删除指定长期记忆并立即失效 FTS5 索引 |
| `/memory clear --confirm` | 需显式 `--confirm` 确认后清除当前用户长期记忆（不影响原始 Session History 与业务审计） |

## P4.2 扩展接口

- **`ContextContributor`**（[models.py](../../src/nexus/context/models.py)）：`collect(ContextRequest) -> ContextContribution`，供 P4.2 Skills、Hooks、MCP、Plugins、Subagents 与 Nexus Knowledge 贡献受控上下文，禁止任意 Contributor 覆盖系统指令或授予权限。
- **`MemoryStore`**（[store.py](../../src/nexus/memory/store.py)）：可替换持久化存储协议（当前实现为 `SQLiteMemoryStore`）。
