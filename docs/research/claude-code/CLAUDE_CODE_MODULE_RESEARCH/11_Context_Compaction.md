# 11 Context Compaction
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 保存审批、政策与订单 ID 的外部引用 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 官方描述自动与手动 compact 和保留内容的指令 |
| 入口／调用链 | 计量预算 →压缩可重建历史 →保存关键引用 →恢复组装（Nexus 草案，INFERRED） |
| 函数与数据结构 | Compactor.compact(context,protectedRefs)；Summary / EvidenceRef（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands 消息适配，压缩实现另审；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 压缩前后支付状态与授权范围保持 |
| 设计模式、收益与代价 | 按接口隔离 Summary / EvidenceRef，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 保存审批、政策与订单 ID 的外部引用；P2 |
| 暂缓内容 | 延后允许模型任意总结交易确认 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-11-T01：压缩前后支付状态与授权范围保持 |
| 待验证推断／未决 | 内部触发阈值及摘要算法。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["计量预算"] --> S1["压缩可重建历史"] --> S2["保存关键引用"] --> S3["恢复组装"]
```

[CC-11 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
