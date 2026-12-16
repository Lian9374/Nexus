# P1.3 接续条件

经授权后，Tool Registry / Dispatcher 消费经过完整终态验证的 ModelResponse.message.tool_calls。先用 ScriptedModel 和已冻结的 P1.2 SSE fixture 验证多工具、工具 JSON Schema 校验、权限拒绝、超时和 ToolResult 返回。工具调用 ID 作为消息关联字段，执行尝试 ID 和业务意图仍由可信服务分配。不得把模型输入或流式预览直接交给执行器。

模型层当前具备异常和截断边界，实际 Tool Executor 的权限、业务状态、持久化重试和事务一致性由后续交付验证。延续 P0 的 UNKNOWN 语义和独立外部状态。 [ToolCall 组装](../architecture/TOOL_CALL_ASSEMBLY.md) · [P1.1 工具契约](../architecture/TOOL_CONTRACT.md)
