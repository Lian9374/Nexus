# 25 Observability
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | trace 允许采样，资金审计始终保留 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 官方公开有 OpenTelemetry 监控配置与遥测种类 |
| 入口／调用链 | 发出事件 →关联 trace/run/intent →采样运行 trace →保留资金审计（Nexus 草案，INFERRED） |
| 函数与数据结构 | AuditSink.append(immutableEvent)；AuditEvent / TraceLink（Nexus 草案） |
| 与整体交互／开源对应 | Temporal worker 与 SDK tracing 对照；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 抽样关闭也有完整资金证据 |
| 设计模式、收益与代价 | 按接口隔离 AuditEvent / TraceLink，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | trace 允许采样，资金审计始终保留；P1 |
| 暂缓内容 | 延后全文日志与原始模型输入留存 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-25-T01：抽样关闭也有完整资金证据 |
| 待验证推断／未决 | 默认遥测范围随版本及配置核对。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["发出事件"] --> S1["关联 trace/run/intent"] --> S2["采样运行 trace"] --> S3["保留资金审计"]
```

[CC-25 官方文档](https://code.claude.com/docs/en/monitoring-usage)
