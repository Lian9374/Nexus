# 任务完成验证

Verifier 是可替换的可信依赖。GeneralVerifier 对纯文本结果返回 UNVERIFIED。StructuredVerifier 检查 JSON 输出结构。EvidenceVerifier 用注入的确定性回调验证证据，可用于领域规则和测试 Oracle。

```mermaid
flowchart TD
  A[Final assistant message] --> B[Verifier]
  E[Trusted tool results] --> B
  B --> C[Complete / unverified]
  B --> D[Continue]
  B --> H[Pause / handoff / fail]
```

电商演示从四项成功工具结果中检查订单、SKU、政策、仓库状态和核算值。验证成功表示本地合成调查完成。RunResult 提供状态、结果、证据引用、缺失条件及人工行动。 [终止策略](TERMINATION_POLICY.md)
