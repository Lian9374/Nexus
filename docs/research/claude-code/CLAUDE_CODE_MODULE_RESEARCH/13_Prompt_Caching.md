# 13 Prompt Caching
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 冻结文本与工具顺序；分离动态授权 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | Claude API 支持缓存可重用前缀，变更前缀影响命中 |
| 入口／调用链 | 固定前缀 →缓存标记 →后缀插入动态数据 →观测命中（Nexus 草案，INFERRED） |
| 函数与数据结构 | PromptBuilder.render(revision,context)；PromptRevision / Usage（Nexus 草案） |
| 与整体交互／开源对应 | Agents SDK 独立 adapter 接入点；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 前缀变更与后缀更改分别测冷、热 token |
| 设计模式、收益与代价 | 按接口隔离 PromptRevision / Usage，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 冻结文本与工具顺序；分离动态授权；P2 |
| 暂缓内容 | 避免用缓存充当业务状态 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-13-T01：前缀变更与后缀更改分别测冷、热 token |
| 待验证推断／未决 | Claude Code 实际前缀，模型具体验证。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["固定前缀"] --> S1["缓存标记"] --> S2["后缀插入动态数据"] --> S3["观测命中"]
```

[CC-13 官方文档](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
