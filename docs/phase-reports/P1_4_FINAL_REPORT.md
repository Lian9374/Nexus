# Nexus P1.4 阶段报告

**阶段验收为 PASS。** P1.3 回归基线实际通过 224 项。本阶段复核了 PRD、交接契约和前置行为，沿用网关、消息、工具、生命周期、预算及事件协议。P1.4 新增 AgentRuntime 和独立运行控制模块，真实模型曾完成自主多轮电商调查，后续真实重复试次另有输出截断，全部已归档。

## 实现和验证

| 交付 | 实际行为 | 入口 |
| --- | --- | --- |
| Agent Runtime 和 Agent Loop | run 与 stream 共享同一生命周期，以模型完整调用驱动工具批次，按调用 ID 回传结果 | [源码](../../src/nexus/runtime/engine.py) · [完整调用链](../architecture/AGENT_LOOP_DESIGN.md) |
| Context 和 Prompt | 限制模型窗口、工具定义与消息数，保留当前任务和未结清历史，支持独立领域提示版本 | [上下文](../architecture/CONTEXT_BUILDER_DESIGN.md) · [提示版本](../architecture/PROMPT_VERSION_REGISTRY.md) |
| Completion 与 Termination | 通用文本、结构验证、业务证据和用例 Oracle 可替换，等待用户、审批、UNKNOWN、预算和失败具有独立状态 | [验收](../architecture/COMPLETION_VERIFIER_DESIGN.md) · [终止策略](../architecture/TERMINATION_POLICY.md) |
| Budget 与 Progress | 限制模型轮次及尝试、工具调用及执行尝试、Token、时间和可定价成本；提供重复调用和无进展控制 | [预算](../architecture/RUNTIME_BUDGET_DESIGN.md) · [进展](../architecture/PROGRESS_DETECTION_DESIGN.md) |
| Reliability 与生命周期 | Dispatcher 在执行前再查授权并持有 Run 写锁至结果归档。取消可关闭流，工具迟到时保持副作用确定性 | [可靠性](../architecture/RELIABILITY_GUARD_DESIGN.md) · [生命周期](../architecture/RUNTIME_LIFECYCLE_DESIGN.md) |
| 会话、事件和指标 | 按租户与会话存储，限制同会话活跃 Run，使用统一事件包记录状态并给消费者实时文本 | [指标实现](../../src/nexus/runtime/metrics.py) · [离线轨迹](../../evidence/p1-4/fake/commerce/README.md) |

Claude Code 的公开循环、工具反馈、上下文和中断行为都映射到 Nexus 的具体路径与测试。Runtime 独立于 Knowledge 和产品服务。新增 RunState 与 EventType 的消费者兼容说明见 ADR。 [Claude Code 映射](../research/CC_AGENT_LOOP_MAPPING.md) · [ADR-014](../adr/ADR-014.md)

## 实验结果

- FakeModel 完成多轮电商任务及工具参数修正，取消、循环、预算、UNKNOWN、上下文超限均按预期停止。等待审批由本地授权撤回回归用例验证。 [离线演示](../../evidence/p1-4/fake/README.md) · [行为矩阵](../evaluation/AGENT_LOOP_TEST_MATRIX.csv)
- 真实模型 deepseek-v4-flash 的成功试次共 3 轮、4 次只读工具调用，确定性工具得出 **CNY 299.00**，模型答复正确。六类真实场景均已尝试；R04 在接收参数失败后因输出上限未能修正，R03 后续复测也有截断。真实 R06 访问合成 SQLite 后因响应丢失暂停。 [真实联调报告](../evaluation/AGENT_RUNTIME_LIVE_INTEGRATION.md)
- 故障消融对照中，写入保护组账本 1 条，控制组 2 条。进展检测把重复任务的模型和工具调用从 6 次分别降为 3 次。 [故障与原始账本](../evaluation/RUNTIME_FAULT_INJECTION_REPORT.md)
- 各模式 15 次测量，八个合成工具并发上限 4 时中位耗时 66.53 ms，串行 266.31 ms。 [性能基线](../evaluation/AGENT_RUNTIME_BENCHMARK.md)

## 工程验收与接续

全量 **253 项通过，0 失败、0 跳过**。核心行覆盖率 **94.50%**（653/691），分支覆盖率 **82.61%**（114/138），范围包括 core Runtime 和指标，排除 Demo 与性能实验驱动。mypy 严格模式覆盖 56 个源文件，Ruff lint、格式、依赖和编译检查通过。验收逐项对应 G01–G25。 [测试日志](../../evidence/p1-4/P1_4_TEST_RESULTS.txt) · [覆盖率原始数据](../../evidence/p1-4/P1_4_COVERAGE.json) · [需求矩阵](../prd/P1_4_REQUIREMENT_TRACEABILITY.csv)

暂停恢复为进程内停止并交还控制，恢复执行、跨进程所有权、生产事务、业务幂等、持久化审批与 RAG 留待对应阶段。真实端点未提供可核对价格，价格预算的限额和结算通过确定性测试。P1.5 可以接续 Runtime API、SessionStore 与事件流。 [P1.5 接续条件](P1_5_HANDOFF.md)
