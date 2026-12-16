# P1.4 Prompt 版本登记

| ID | 版本 | 职责 | 实现 |
| --- | --- | --- | --- |
| nexus-core | 0.1 | 证据优先、处理外部状态未知、工具和用户数据来源隔离 | [context.py](../../src/nexus/runtime/context.py) |
| synthetic-commerce | 0.1 | 核对订单、政策和验收，使用确定性金额，并保留调查范围 | [demo.py](../../src/nexus/runtime/demo.py) |

通过 PromptRegistry.register_domain 注册新领域版本，已使用的版本 ID 只能读。AgentConfig 显式引用领域版本。运行回溯使用 runtime_context_built 的 prompt、domain_prompt 和 prompt_fingerprint。测试按同一运行时选择不同配置。
