# 03 Model Gateway
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 建立 provider adapter 和有限重试 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | Claude API SSE 提供内容块事件，支持工具参数增量 |
| 入口／调用链 | 创建流 → 按块累积 JSON → stop 事件与 schema 校验 → 发布（Nexus 草案，INFERRED） |
| 函数与数据结构 | ModelAdapter.stream(request,cancel)；ModelEvent / ContentBlockIndex（Nexus 草案） |
| 与整体交互／开源对应 | Agents SDK Runner 作为入口；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 分块 JSON、断开、429 三条路径分离；断开前禁止写入 |
| 设计模式、收益与代价 | 按接口隔离 ModelEvent / ContentBlockIndex，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 建立 provider adapter 和有限重试；P1 |
| 暂缓内容 | 避免持久化隐藏推理 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-03-T01：分块 JSON、断开、429 三条路径分离；断开前禁止写入 |
| 待验证推断／未决 | Claude Code 生产内部 gateway 与重试实现。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["创建流"] --> S1["按块累积 JSON"] --> S2["stop 事件与 schema 校验"] --> S3["发布"]
```

[CC-03 官方文档](https://platform.claude.com/docs/en/build-with-claude/streaming)
