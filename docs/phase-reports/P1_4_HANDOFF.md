# P1.4 接续条件

在获得后续阶段授权后，Agent Loop 按每次可信 Run 绑定调用模型、接收完整 ToolCall、调用 ToolDispatcher 或 dispatch_batch、将 ToolResult 作为 tool 角色写回历程，再进入下一轮。用真实 ToolResult 做回归，检查审批待定、指令注入、并发乱序、预算和 UNKNOWN。只有权威证据支持业务完成时由 CompletionVerifier 决定闭环。自动批准、业务恢复、事务账本及分布式运行不属于 P1.3。

同一 Run 共享 ToolBudget、取消事件和模型可见快照；仅更新许可与诊断关联。调用方不要重复向 transcript 追加已经返还的同一结果。线程迟到结果由调度边界隔离。后续持久化实现须评审 Run 活跃时间计量、跨进程恢复及新的业务幂等约束。

[执行架构](../architecture/TOOL_EXECUTION_ARCHITECTURE.md) · [事务接入](../architecture/TRANSACTION_ENGINE_INTEGRATION.md)
