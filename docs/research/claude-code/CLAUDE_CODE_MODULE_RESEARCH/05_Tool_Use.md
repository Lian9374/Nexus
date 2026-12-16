# 05 Tool Use
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 读写分开注册；支付通过事务服务 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 代理根据任务选择工具，结果重新进入模型上下文 |
| 入口／调用链 | 发现 → schema 校验 →权限 →执行 →归一结果（Nexus 草案，INFERRED） |
| 函数与数据结构 | ToolInvoker.invoke(call,authority)；ToolSpec / ToolOutcome（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands ActionBatch；Codex run_turn；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 错误参数和工具超时给不同机器可读状态 |
| 设计模式、收益与代价 | 按接口隔离 ToolSpec / ToolOutcome，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 读写分开注册；支付通过事务服务；P1 |
| 暂缓内容 | 排除通用 shell 作为业务工具 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-05-T01：错误参数和工具超时给不同机器可读状态 |
| 待验证推断／未决 | CLI validator 实现位置。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["发现"] --> S1["schema 校验"] --> S2["权限"] --> S3["执行"] --> S4["归一结果"]
```

[CC-05 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
