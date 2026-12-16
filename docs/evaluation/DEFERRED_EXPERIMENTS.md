# P6 延期评测清单

P1.5 采用功能优先策略。以下实验留到 P6，现有 E2E 与安全验证继续作为开发门槛。

- 大规模性能测试、压力测试与长时间稳定性测试。
- 消融、架构性能对照与竞品 Benchmark。
- 大规模故障注入及大样本真实模型评测。
- Token 优化与成本优化对照。

P6 可使用统一事件记录、Runtime 指标、独立工具 Journal、SQLite 检查点和成对的 CLI 运行环境。现有小规模测试验证会话恢复读取、工具关联、终止和保守中断处理。 [当前接口](../architecture/SESSION_PERSISTENCE_ARCHITECTURE.md)
