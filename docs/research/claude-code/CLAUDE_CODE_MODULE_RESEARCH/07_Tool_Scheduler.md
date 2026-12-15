# 07 Tool Scheduler
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 只读并发，资金同聚合由服务端约束 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 文档承认并行子代理及并行工作，普通工具具体调度策略待确认 |
| 入口／调用链 | 规划批次 →按只读与写入域分组 →限流 →结果合并（Nexus 草案，INFERRED） |
| 函数与数据结构 | Scheduler.run(batch,budget)；CallBatch / Deadline / ResourceScope（Nexus 草案） |
| 与整体交互／开源对应 | LangGraph PregelRunner.tick；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 用屏障检查读并行与写争用，取消后记录 UNKNOWN |
| 设计模式、收益与代价 | 按接口隔离 CallBatch / Deadline / ResourceScope，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 只读并发，资金同聚合由服务端约束；P1 |
| 暂缓内容 | 延后跨 worker 公共任务队列 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-07-T01：用屏障检查读并行与写争用，取消后记录 UNKNOWN |
| 待验证推断／未决 | 同批工具取消与排序规则。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["规划批次"] --> S1["按只读与写入域分组"] --> S2["限流"] --> S3["结果合并"]
```

[CC-07 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
