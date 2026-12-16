# Model Gateway

PRD v0.1 第 6 章 HR01 和附录 A P1.01 定义模型网关与协议目标。P1.2 任务书授权交付真实协议和联调。A 中的 P1.02 以及对话中的 P1.3 另有各自范围。P1.1 的 ModelProvider、ModelRequest、ModelResponse 和 StreamEvent 保持 v1。

```mermaid
flowchart LR
  H[Harness / ModelProvider] --> G[ModelGateway]
  G --> R[Router / ProviderRegistry]
  R --> A[Anthropic or Chat adapter]
  R --> F[ScriptedModel]
  A --> T[HTTPX transport]
  T --> S[SSE parser]
  S --> N[Provider normalizer]
  N --> C[P1.1 StreamAssembler]
  G --> O[Telemetry observer]
```

```mermaid
sequenceDiagram
  participant H as Caller
  participant G as Gateway
  participant A as Adapter
  participant Ht as HTTP transport
  participant P as Configured provider
  H->>G: ModelRequest + optional ModelBudget
  G->>G: route, capability, semaphore, deadline
  G->>A: complete / stream
  A->>Ht: provider wire body and trusted configuration
  Ht->>P: POST
  P-->>Ht: bytes
  Ht-->>A: HTTP status or bounded bytes
  A-->>G: normalized provider events
  G->>G: validate and assemble v1 protocol
  G-->>H: content events and successful terminal or safe error
```

默认配置只用于加载受信任的供应商选项，模型选择按别名确定。调用期间固定 provider，连接池在组合根复用。HttpTransport 与官方 SDK 无耦合，registry 也可注入测试模型。终态由 StreamAssembler 和结束标记共同确认。P1.3 可消费 ToolCall 意图，再进入确定性政策和工具层。日志只记录安全错误码和关联 ID。

[协议映射](../research/CC_MODEL_GATEWAY_MAPPING.md) · [验收追踪](../prd/P1_2_REQUIREMENT_TRACEABILITY.csv)
