# Model Provider Contract v1

`ModelProvider.complete(request)` 返回标准 ModelResponse，`stream(request)` 返回标准 StreamEvent 的异步迭代器。请求包含模型、消息、可用工具、工具选择、温度、输出 token 上限、秒级超时、请求 ID 和 RunContext。响应包含标准 assistant 消息、结束原因、用量、供应商请求 ID、模型、耗时和诊断元数据。适配器负责供应商字段映射和脱敏。

```mermaid
stateDiagram-v2
    [*] --> Started: MessageStart seq 0
    Started --> Started: TextDelta or UsageUpdate
    Started --> Started: ToolCallStart / ArgumentsDelta / ToolCallComplete
    Started --> Done: MessageComplete
    Started --> Done: StreamError
    Done --> [*]
```

同一流固定 request_id、message_id，序号从 0 连续递增。内容块通过 index 排序；工具块通过 index 和 call_id 双重关联，可交错传输。增量直到 ToolCallComplete 才解析，必须是无重复键的完整 JSON 对象。只有正常 ToolCalls 终态才发布可执行调用，截断、错误和取消只保留文本。UsageUpdate 表示累计快照。输入包含缓存输入，故 total = input + output，另记缓存子量。供应商缺失数据为 unknown，可记录已知分项，但 total 保持空值。费用用 micro-USD 与 rate_version 配对。P1.2 通过供应商适配器接入流，当前只消费已经标准化的事件。 [流式事件样本](../../evidence/p1-1/P1_1_STREAM_FIXTURE.jsonl)
