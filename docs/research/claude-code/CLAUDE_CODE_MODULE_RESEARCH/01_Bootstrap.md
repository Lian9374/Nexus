# 01 Bootstrap
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 注入不可变配置；记录版本与来源 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | claude 启动交互会话，支持打印模式及恢复入口 |
| 入口／调用链 | 解析命令 → 加载项目配置 → 建立 run 上下文 → 接受首轮（Nexus 草案，INFERRED） |
| 函数与数据结构 | ConfigLoader.load(workspace,principal)；ConfigSnapshot / SessionRef（Nexus 草案） |
| 与整体交互／开源对应 | Codex run_turn 入口；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 同目录更改配置，再对比首轮与恢复的配置来源 |
| 设计模式、收益与代价 | 按接口隔离 ConfigSnapshot / SessionRef，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 注入不可变配置；记录版本与来源；P1 |
| 暂缓内容 | 丢弃 IDE 启动联动 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-01-T01：同目录更改配置，再对比首轮与恢复的配置来源 |
| 待验证推断／未决 | 优先级及内部服务装配顺序。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["解析命令"] --> S1["加载项目配置"] --> S2["建立 run 上下文"] --> S3["接受首轮"]
```

[CC-01 官方文档](https://code.claude.com/docs/en/how-claude-code-works)
