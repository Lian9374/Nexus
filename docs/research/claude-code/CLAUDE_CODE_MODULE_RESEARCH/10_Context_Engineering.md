# 10 Context Engineering
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 上下文含原始证据引用及授权范围 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | CLAUDE.md 和记忆可影响项目会话；有作用域和加载机制 |
| 入口／调用链 | 收集指令 →加入证据引用 →按预算裁剪 →固定版本（Nexus 草案，INFERRED） |
| 函数与数据结构 | ContextBuilder.build(run,policy)；ContextBundle / PolicyRef（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands Agent 消息适配；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 跨租户、冲突政策及不可信证据 test |
| 设计模式、收益与代价 | 按接口隔离 ContextBundle / PolicyRef，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 上下文含原始证据引用及授权范围；P1 |
| 暂缓内容 | 不导入任意用户目录指令 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-10-T01：跨租户、冲突政策及不可信证据 test |
| 待验证推断／未决 | 私有 system prompt 拼接实现。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["收集指令"] --> S1["加入证据引用"] --> S2["按预算裁剪"] --> S3["固定版本"]
```

[CC-10 官方文档](https://code.claude.com/docs/en/memory)
