# Event Protocol v1

事件封套保存 ID、类型、版本、UTC 时间、source、Session、Run、correlation_id、trace（含 trace_id/span_id）、序号、结构化 payload。EventSink 按 Run 查询。内存适配器要求单 Run 从序号 0 连续追加、时间不回退、Session 保持一致、Event ID 全局唯一。它提供单进程并发保护。进程间投递与耐久存储留给正式适配器。

事件类型为 RunCreated、RunStateChanged、MessageAppended、BudgetUpdated、RunCancelled、RunCompleted、RunFailed，wire 值为 snake_case。Smoke 驱动实际发生的事件并保存 JSONL。Event.as_log 只投影系统事件代码、可信 ID 和 TraceContext。LogRecord 可携带消息、工具、执行和意图引用，支持状态、协议、配置和安全类别。日志采用 JSON Lines，错误描述来自固定分类文本，调用方只传内部错误码和不透明关联引用。原始参数、事件 payload、模型提示、异常文本、支付数据和凭据不进入日志投影。JSON Lines 适配器 write_log 抛出写入或刷新失败，由调用方独立处理，事件记录本身无法作为业务结果。TraceContext 允许后续 OTel 适配。

[Smoke 轨迹](../../evidence/p1-1/P1_1_SMOKE_TRACE.jsonl) · [P0 观测设计](../observability/OBSERVABILITY_DESIGN.md)
