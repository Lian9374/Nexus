# 系统提示版本管理

PromptRegistry 以 core 0.1 和独立的领域版本组合系统提示。电商域使用 synthetic-commerce-0.1，要求查询证据、用确定性工具算金额并说明结果范围。输入内容和工具输出按各自角色进入历史。

```mermaid
flowchart TD
  A[Core prompt 0.1] --> P[Trusted system message]
  B[Optional vetted domain version] --> P
  P --> M[ModelRequest]
  C[User message] --> M
  D[Tool results as data] --> M
```

上下文事件记录核心和领域版本、指纹、工具版本和数量。缓存仍由 P1.2 适配层按提供商配置处理。提示词更换不会改变 Dispatcher 的授权。 [Prompt 版本登记](PROMPT_VERSION_REGISTRY.md)
