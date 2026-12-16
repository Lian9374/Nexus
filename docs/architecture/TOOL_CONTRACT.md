# Tool Contract v1

```mermaid
flowchart LR
    A[Assistant Message] --> C[ToolCall / call_id]
    C --> D[Dispatcher 与可信上下文]
    D --> X[一次 Execution / execution_id]
    X --> R[ToolResult / call_id + execution_id]
    D -. 事务扩展 .-> I[Intent / intent_ref]
    X -. 外部证据 .-> T[External transaction ID]
```

ToolDefinition 表明名称、版本、说明、输入对象 schema、可选输出 schema、权限引用、超时及能力元数据。副作用分为 read_only、write、unknown。P1.1 校验参数的 JSON 对象结构和声明形状。工具 Input Schema 的完整实例校验属于 P1.3。

ToolDispatcher 在执行前调用 `context.validate_call(call)`。Session、Run、Trace、取消引用、可信 actor 和 tenant 由调用方提供；模型参数不能赋权。模型中的可选意图引用须与可信上下文匹配。ToolCall ID 仅用于消息关联，外部幂等策略使用后续权威业务意图与提供商合同。Execution ID 关联实际尝试，可按结构化证据追踪。External Transaction ID 仅可与效果确认一起出现。

ToolResult 支持成功、失败、取消、超时、拒绝、参数非法、未知。效果确定性为 none、confirmed 或 unknown。超时可携带 unknown，未知不会被编码成失败。已知终态只能写入一次，未知结果可通过同一 Execution ID 追加核对结果，另一尝试不能覆盖尚未核实的记录。retry 字段是提示，实际策略仍须检查权威状态和授权。工具结果的结构性验证与业务成功证明是两个独立入口。
