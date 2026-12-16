# Agent Loop 与动态重规划

循环在构建上下文前检查取消和预算。模型流通过 P1.2 聚合为完整回复，只有完整 ToolCall 可以进入运行时工具路径。每个批次原子消费调用额度。Dispatcher 返回后，运行时按模型声明顺序附加同一 ToolResult 消息，并将结果原样归入下一轮。

```mermaid
sequenceDiagram
  participant R as Runtime
  participant G as Model Gateway
  participant D as Dispatcher
  participant S as SessionStore
  R->>G: Prompt, scoped history, permitted tools
  G-->>R: Complete assistant ToolCalls
  R->>S: Save assistant message
  R->>D: Submit budgeted batch
  D-->>R: Ordered ToolResults
  R->>S: Save tool role message
  R->>G: Continue with tool feedback
  G-->>R: Final response
  R->>R: Evaluate evidence
```

参数错误和部分失败会留在工具角色，模型可选择修正或改走其他安全路径。流中断、输出截断、未声明工具名和无效协议会停止模型路径。模型响应的文本结束进入完成验证。 [工具执行](TOOL_EXECUTION_ARCHITECTURE.md)

```mermaid
flowchart TD
  R[Start run] --> C[Check cancel and limits]
  C --> M[Build context and collect model response]
  M --> T{Complete tool calls?}
  T -- Yes --> E[Run budgeted tools and append feedback]
  E --> G{Safe and making progress?}
  G -- Yes --> C
  T -- No --> V[Verify completion]
  V -- Continue --> C
  G -- No --> F[Finalize once]
  V -- Terminal --> F
```
