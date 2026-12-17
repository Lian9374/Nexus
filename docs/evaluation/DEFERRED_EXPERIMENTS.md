# P6 延期评测清单

P1.5 到 P3.1 采用功能优先策略。以下实验留到 P6，现有 E2E、安全与最小崩溃恢复验证继续作为开发门槛。

- 大规模性能测试、压力测试与长时间稳定性测试。
- 消融、架构性能对照与竞品 Benchmark。
- 大规模故障注入矩阵（F01–F08 多轮重复统计与随机混沌注入）及大样本真实模型评测，包括 60 条开发任务的完整模型对照。
- Token 优化与成本优化对照。

P6 可使用统一事件记录、Runtime 指标、独立工具 Journal、SQLite 检查点、P3.1 隔离故障注入点（`TransactionFaultInjector` F01–F08）、Durable Effect Ledger / Execution Attempts 与独立支付库 Oracle。现有小规模测试已验证会话恢复读取、工具关联、终止、保守中断处理及 Scenario A / B 真实进程崩溃恢复。 [当前接口](../architecture/SESSION_PERSISTENCE_ARCHITECTURE.md) · [持久化事务执行](../architecture/DURABLE_TRANSACTION_EXECUTION.md)
