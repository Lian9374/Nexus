# 工具调用组装

```mermaid
flowchart TD
  I[Tool index / call ID] --> P[Incremental arguments]
  P --> N[Provider normal end]
  N --> J[JSON object, identity and schema version validation]
  J --> M[Immutable assistant ToolCall]
  P --> X[Failure / cancellation / truncation]
  X --> Y[No executable ToolCall]
```

Anthropic 使用 content_block index；Chat 使用 choice 0 内的 tool index。名称和 ID 在预览阶段汇集，身份确定后禁止替换。工具参数只有完整正常终态才解析为 JSON 对象，拒绝重复键、损坏 JSON 和未声明的工具。文本与多个工具块的输出按索引排序。流式 delta 只是预览，Gateway 仅在 MessageComplete 成功且组装通过后提供可交接的终态。

```mermaid
flowchart LR
  M[ModelResponse with verified ToolCall] --> R[P1.3 Registry lookup]
  R --> V[Business input schema and permissions]
  V --> D[Future ToolDispatcher]
  D --> T[ToolResult with call and execution references]
  T --> G[Next ModelRequest]
```

Nexus 通用参数结构经验证后仍须进入 P1.3 的领域 JSON Schema 和授权检查。测试和 smoke 的工具结果来自 fixture，不执行工具。
