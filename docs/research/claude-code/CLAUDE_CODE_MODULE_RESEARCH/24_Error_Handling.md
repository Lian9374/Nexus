# 24 Error Handling
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 区分前置失败和结果未知，恢复需重新授权 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 文档描述上下文容量及部分 compact 失败处理 |
| 入口／调用链 | 分类错误 →识别副作用状态 →受控 retry 或核对 →终态（Nexus 草案，INFERRED） |
| 函数与数据结构 | RecoveryPolicy.decide(error,contract,state)；RunError / EffectCertainty（Nexus 草案） |
| 与整体交互／开源对应 | Temporal Activity worker；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 断流、进程退出、过期审批、晚可见 |
| 设计模式、收益与代价 | 按接口隔离 RunError / EffectCertainty，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 区分前置失败和结果未知，恢复需重新授权；P1 |
| 暂缓内容 | 延后智能体直接重试支付 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-24-T01：断流、进程退出、过期审批、晚可见 |
| 待验证推断／未决 | Claude Code 不公开的退避策略。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["分类错误"] --> S1["识别副作用状态"] --> S2["受控 retry 或核对"] --> S3["终态"]
```

[CC-24 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
