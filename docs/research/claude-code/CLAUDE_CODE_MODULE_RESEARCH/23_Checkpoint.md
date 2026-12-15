# 23 Checkpoint
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 显式分离会话回放与账本核对 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 公开 checkpoint 主要跟踪工具修改的文件，回退边界有限 |
| 入口／调用链 | 记录前态 →保存 →选择诊断恢复 →独立核对外部交易（Nexus 草案，INFERRED） |
| 函数与数据结构 | CheckpointStore.save(cursor,state)；ConversationCheckpoint / TransactionRef（Nexus 草案） |
| 与整体交互／开源对应 | LangGraph PregelLoop；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | checkpoint 回退后不能重复发款 |
| 设计模式、收益与代价 | 按接口隔离 ConversationCheckpoint / TransactionRef，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 显式分离会话回放与账本核对；P1 |
| 暂缓内容 | 省略文件 rewind 和自动资金补偿 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-23-T01：checkpoint 回退后不能重复发款 |
| 待验证推断／未决 | 内部快照粒度和文件保留细节。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["记录前态"] --> S1["保存"] --> S2["选择诊断恢复"] --> S3["独立核对外部交易"]
```

[CC-23 官方文档](https://code.claude.com/docs/en/checkpointing)
