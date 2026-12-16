# 20 Task Management
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 保留 CAS 与授权到期检查 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 公开 Agent Teams 使用共享任务及依赖 |
| 入口／调用链 | 创建 →等待依赖 →领取 →完成/暂停/失败（Nexus 草案，INFERRED） |
| 函数与数据结构 | TaskStore.claim(id,expectedVersion)；TaskSpec / TaskRevision（Nexus 草案） |
| 与整体交互／开源对应 | LangGraph PregelLoop 执行任务；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 重复领取、任务恢复及旧 worker 写入拒绝 |
| 设计模式、收益与代价 | 按接口隔离 TaskSpec / TaskRevision，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 保留 CAS 与授权到期检查；P2 |
| 暂缓内容 | 延后共享 Kanban 界面 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-20-T01：重复领取、任务恢复及旧 worker 写入拒绝 |
| 待验证推断／未决 | CLI 普通任务队列的持久化格式。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["创建"] --> S1["等待依赖"] --> S2["领取"] --> S3["完成/暂停/失败"]
```

[CC-20 官方文档](https://code.claude.com/docs/en/agent-teams)
