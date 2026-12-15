# 22 Session Management
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 会话和外部交易采用独立状态机器 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 公开支持新会话、继续、恢复；有效配置可能变动 |
| 入口／调用链 | 创建 →运行 →保存 →恢复前核验 →结束（Nexus 草案，INFERRED） |
| 函数与数据结构 | SessionStore.restore(id,principal)；SessionRef / JournalOffset（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands LocalConversation；Agents Runner；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 强退后恢复、分支、授权撤销、跨租户拒绝 |
| 设计模式、收益与代价 | 按接口隔离 SessionRef / JournalOffset，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 会话和外部交易采用独立状态机器；P1 |
| 暂缓内容 | 延后跨会话合并写入权限 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-22-T01：强退后恢复、分支、授权撤销、跨租户拒绝 |
| 待验证推断／未决 | 内部格式和历史兼容策略。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["创建"] --> S1["运行"] --> S2["保存"] --> S3["恢复前核验"] --> S4["结束"]
```

[CC-22 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
