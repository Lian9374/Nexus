# SSE 解析及结束协议

HTTPX 池使用异步连接、连接/读取/写入/池超时及取消传播。SSEParser 增量解码 UTF-8，支持 BOM、CR、LF、CRLF、多 data 行、注释、事件名、事件 ID，忽略规范未定义字段。未完成数据帧在 EOF 时拒绝。层级独立限制请求/响应字节、单帧字符、所有工具参数、内容块和连接数。迭代消费者按需读，没有独立生产队列。上层必须耗尽或关闭流。

```mermaid
flowchart LR
  A[message_start] --> B[content block start/delta/stop]
  B --> C[message_delta and cumulative usage]
  C --> D[message_stop]
  D --> E[required EOF and valid normal termination]
```

```mermaid
flowchart LR
  A[choice 0 delta] --> B[text and tool call index]
  B --> C[finish_reason]
  C --> D[optional usage chunk then DONE]
  D --> E[required EOF and valid normal termination]
```

```mermaid
stateDiagram-v2
  [*] --> CONNECTING
  CONNECTING --> STREAMING: HTTP headers
  STREAMING --> COMPLETED: verified terminal
  STREAMING --> INTERRUPTED: missing termination or lost body
  CONNECTING --> FAILED: HTTP or connection error
  STREAMING --> FAILED: invalid framing or provider error
  CONNECTING --> CANCELLED
  STREAMING --> CANCELLED
```

Anthropic ping 和明确的 thinking 扩展在安全边界内处理，推理块被丢弃且不进入标准消息。影响完整性的未知事件、消息块或 stop reason 会失败。限额或拒绝保留已收到的文本并撤销工具调用。两个协议均在已知终止标记后检查额外帧，方可发布 MessageComplete。此策略需要供应商及时关闭响应体，兼容端点须实测。

[SSE 标准](https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream) · [HTTPX Async Support](https://www.python-httpx.org/async/)
