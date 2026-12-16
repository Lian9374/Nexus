# Provider Adapter 设计

Anthropic 使用 Messages / anthropic-version 2023-06-01，系统说明在顶层 system，assistant 内容为块数组。ToolResult 在 user 内容块回传，多工具同一轮结果按调用关系组合。OpenAI-compatible 适配 Chat Completions，系统说明用 system，工具声明用 function，逐项发出 tool 角色消息，并要求单 Choice 的 index 0。由部署方选择 max_completion_tokens 或 max_tokens，显式启用 stream_options.include_usage 和可选 parallel_tool_calls。Anthropic 仅在明确启用时为稳定系统前缀加 ephemeral cache_control。Responses API 是另一套线上协议。

Provider configuration 优先级为 NEXUS_MODEL_NATIVE_ID / NEXUS_MODEL_BASE_URL / NEXUS_MODEL_API_KEY，随后读取当前协议对应的 ANTHROPIC_* 或 OPENAI_*。Anthropic API Key 用 x-api-key，ANTHROPIC_AUTH_TOKEN 用 Bearer。TLS 默认验证，明文 HTTP 仅允许 loopback，重定向不跟随。Base URL 与凭据由受信配置提供。测试和日志只保存合成字段或安全元数据。默认 relay 未知特性需要能力矩阵和实测。

- [Claude Messages Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
- [Claude Prompt Caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
- [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)
