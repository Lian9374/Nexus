# 02 Agent Loop
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 显式预算，取消信号贯穿调用链 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 文档描述读取上下文、工具行动、验证结果的迭代 |
| 入口／调用链 | 输入 →模型流 →工具批次 →结果 →下一轮或终态（Nexus 草案，INFERRED） |
| 函数与数据结构 | Runner.run(input,limits)；Turn / ToolBatch / StopReason（Nexus 草案） |
| 与整体交互／开源对应 | Codex run_turn；Agents SDK Runner.run；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 脚本工具结果后继续，工具限额到达后终止 |
| 设计模式、收益与代价 | 按接口隔离 Turn / ToolBatch / StopReason，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 显式预算，取消信号贯穿调用链；P1 |
| 暂缓内容 | 延后开放执行 shell 的自主循环 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-02-T01：脚本工具结果后继续，工具限额到达后终止 |
| 待验证推断／未决 | 内部终止函数与 retry budget。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["输入"] --> S1["模型流"] --> S2["工具批次"] --> S3["结果"] --> S4["下一轮或终态"]
```

[CC-02 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
