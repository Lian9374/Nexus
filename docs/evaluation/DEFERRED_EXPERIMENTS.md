# P6 延期评测清单

P1.5 到 P4.1 采用功能优先策略。以下实验留到 P6，现有 E2E、安全、崩溃恢复、4 级能力核对、跨工具幂等、多 Agent 并发及上下文/记忆安全验证继续作为开发门槛。

- 大规模长上下文 Benchmark、不同压缩策略消融实验、记忆召回率大样本评测、不同 Embedding 模型与 Decay 策略对照、Prompt Cache 性能对比。
- 大规模性能测试、压力测试与长时间稳定性测试。
- 大规模语义识别评测、真实模型动态重规划行为统计、大规模故障注入矩阵及大样本真实模型评测（包括 60 条开发任务的完整模型对照）。
- Token 优化与成本优化对照。

P6 可使用统一事件记录、Runtime 指标、独立工具 Journal、SQLite 检查点、P3.1 隔离故障注入点（F01–F08）、P3.2 4 级能力 Payment Sandbox（Level A–D）、P3.3 `business_identity_registry` / `intent_resolution_events` 与独立支付库 Oracle。 [当前接口](../architecture/SESSION_PERSISTENCE_ARCHITECTURE.md) · [持久化事务执行](../architecture/DURABLE_TRANSACTION_EXECUTION.md) · [能力感知恢复](../architecture/CAPABILITY_AWARE_RECOVERY.md) · [跨工具业务幂等](../architecture/CROSS_TOOL_IDEMPOTENCY.md)

## P4.2 — Skills & Hooks Extension Engine (Deferred to P6)

- Large-scale skill discovery recall/precision benchmarks across diverse user queries.
- Prompt vs. Skill progressive disclosure token-efficiency and accuracy ablation studies.
- Lifecycle hook latency overhead microbenchmarks under high tool-dispatch throughput.
- Large-sample live LLM prompt-injection & untrusted external skill security evaluations.

## P4.3 — MCP Integration & Plugin System (Deferred to P6)

- Large-scale third-party MCP Server compatibility matrix benchmarks.
- MCP tool discovery and Streamable HTTP vs. stdio latency microbenchmarks.
- Plugin load/activation performance profiling and large-scale concurrent MCP stress testing.
- Large-sample live LLM security red-teaming against malicious MCP prompt/resource injections.

## P4.4 — Subagent Runtime & Multi-Agent Collaboration (Deferred to P6)

- Single-Agent vs. Multi-Agent large-scale task accuracy and latency comparative benchmarks.
- Agent count and model-routing cost/quality ablation studies.
- Complex dynamic task decomposition accuracy evaluation on live LLMs.
- High-concurrency multi-agent stress and long-running stability benchmarks.

## P5.1 — Autonomous Automation Engine (Deferred to P6)

- High-throughput automation scheduler/worker benchmark and long-duration soak testing.
- Large-scale fault injection and multi-worker contention benchmarks.
- Live LLM autonomous background task success rate and token/cost optimization experiments.

## P5.2 — Saga Orchestration & Commerce Platform v1.0 (Deferred to P6)

- Large-scale cross-service Saga throughput and high-concurrency inventory contention stress tests.
- Comparative Saga recovery strategy ablations and fault-injection matrix benchmarks.
- Live LLM multi-step composite proposal generation accuracy evaluations.
