# Token、缓存与成本

```mermaid
flowchart LR
  A[Provider cumulative usage] --> S[Latest validated snapshot]
  S --> N[Standardized TokenUsage and cache detail]
  N --> B[Budget lower bound and unknown flag]
  N --> R{Complete usage and versioned rate}
  R -->|yes| C[Decimal estimated micro-USD]
  R -->|no| U[Unknown cost]
```

Anthropic 的 input_tokens 是非缓存输入，加 cache_read 和 cache_creation 得到标准总输入。OpenAI prompt_tokens 已含缓存输入，prompt_tokens_details.cached_tokens 或兼容字段只作为子量。重复累计消息按覆盖更新，不作为新增 token。未报告缓存量的 Chat 供应商可保留已知输入和输出，P1.1 的总用量保持 unknown。观测提供 reported、partial、unknown，用量本身不做估算。

Rates 按模型注入，记录 USD 币种、四种 token 单价、版本、来源及生效日期。Decimal 单价以美元/百万 token 为单位，计算结果取整为 micro-USD。失败和重试按尝试记账，不能将未报告用量补作零。真实 relay 的费率未知，联调不声称账单成本。调用可附加串行 Run 的 ModelBudget，跟踪尝试和可确认的消耗，unknown 时拒绝假设剩余充足。多轮并发额度由后续运行时管理。
