# Message Protocol v1

```mermaid
classDiagram
    Message "1" *-- "1..*" ContentBlock
    ContentBlock <|-- TextBlock
    ContentBlock <|-- ToolUseBlock
    ContentBlock <|-- ToolResultBlock
    ToolUseBlock *-- ToolCall
    ToolResultBlock *-- ToolResult
```

Message 记录 schema_version、role、message_id、sequence、session_id、run_id、created_at、source、blocks、finish_reason、metadata。时间必须带时区，输出为 UTC。重复消息 ID、顺序回退、跨会话混合和无对应工具调用的结果都会被拒绝。角色为 system、user、assistant、tool。assistant 内容按原顺序保存，结束原因有 stop、tool_calls、output_limit、error 和 cancelled。tool 角色只接收结果块。正常已完成调用必须绑定同一 assistant 消息及 Run。排队流式片段只留在 StreamAssembler。

`Message.from_json()` 对不支持的版本返回 UNSUPPORTED_SCHEMA_VERSION，对未知块、异常字段、数据错误返回 INVALID_PROTOCOL_DATA。新内容类型需要显式加入 union 和对应版本适配。P1.1 只接受 v1，未知版本无隐式降级。正常执行期间允许悬挂调用，成功结束候选应调用 `validate_transcript(..., complete_run=run_id)`。JSON 示例含请求、响应、依次排列的三条消息及最终状态。 [消息样本](../../evidence/p1-1/P1_1_MESSAGES.json)
