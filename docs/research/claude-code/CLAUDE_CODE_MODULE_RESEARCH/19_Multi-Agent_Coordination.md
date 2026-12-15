# 19 Multi-Agent Coordination
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 同一资源由事务层原子预留 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | Agent Teams 引入多个会话及任务协调，具体可用性依版本/环境 |
| 入口／调用链 | 分配任务 →并行查询 →合并证据 →协调冲突（Nexus 草案，INFERRED） |
| 函数与数据结构 | Coordinator.merge(children,deadline)；TeamRun / EvidenceSet（Nexus 草案） |
| 与整体交互／开源对应 | Restate durable agent examples；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 两个父任务争一退款额度；取消仅放弃读取 |
| 设计模式、收益与代价 | 按接口隔离 TeamRun / EvidenceSet，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 同一资源由事务层原子预留；P3 |
| 暂缓内容 | 延后自治写权限和跨租户团队 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-19-T01：两个父任务争一退款额度；取消仅放弃读取 |
| 待验证推断／未决 | 内部队列、消息及任务锁实现。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["分配任务"] --> S1["并行查询"] --> S2["合并证据"] --> S3["协调冲突"]
```

[CC-19 官方文档](https://code.claude.com/docs/en/agent-teams)
