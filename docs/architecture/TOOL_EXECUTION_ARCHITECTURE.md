# P1.3 Tool Execution Architecture

正式 PRD 第 6 章 HR02 描述注册、Hooks 和权限，TR01–TR04 保留给意图账本、核对和并发控制。P1.3 采用 `src/nexus/tools`，沿用 Model Gateway、ToolCall、ToolResult 和 EventSink。用户可信身份、Run、租户、取消引用和授权从 RunBinding 进入。核心既有 ToolDispatcher Protocol 仍支持原方法签名。

```mermaid
flowchart TD
    M[Model Gateway] --> C[Validated ToolCall]
    C --> D[ToolDispatcher]
    D --> R[Tool Registry and run snapshot]
    D --> P[Schema and permission]
    D --> B[Run budget]
    D --> S[ToolScheduler]
    S --> H[Middleware continuation]
    H --> X[Async / sync / HTTP implementation]
    X --> O[Result normalization]
    D --> J[Journal and EventSink]
    O --> T[ToolResult]
    T --> M
```

固定顺序为校验、授权、预算、队列、前置/环绕钩子、执行前再检查、写入启动记录、执行、后置、输出校验、归档终态及反馈。所有调用只能以服务器绑定的主体执行。工具原始输入输出不作为诊断日志内容。记账摘要与工具结果分开，消费方按 call ID 配对。HTTP 适配器和 Commerce fixture 共享 ToolImplementation 协议。

[注册](TOOL_REGISTRY_DESIGN.md) · [调度](TOOL_SCHEDULER_DESIGN.md) · [事务边界](TRANSACTION_ENGINE_INTEGRATION.md)
