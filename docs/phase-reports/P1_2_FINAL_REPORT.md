# Nexus P1.2 阶段报告

**P1.2 验收状态为 PASS。** P1.1 的 80 项既有测试在开发前全部通过。正式 PRD 第 6 章 HR01、NFR01、NFR02 和附录 A P1.01 为对应的上游目标。P0 的真实用户研究仍有未完成事项。P1.2 对话任务书是本阶段范围依据。P1.3 尚未开始。

## 实际交付

`src/nexus/model` 提供确定性 ModelRouter、ProviderRegistry、Anthropic Messages 和 Chat Completions 适配器、可替换 ScriptedModel、异步 HTTP 连接池、增量 SSE、标准事件和 P1.1 组装。同步式非流响应和流响应均通过 P1.1 v1 消息模型。JSON 对象、工具声明、调用 ID、内容顺序和终止边界均校验。截断或取消的输出不会生成可执行工具调用。重试只在公开内容之前发生，保持同一供应商，并使用统一截止时间。结构化观测区分逻辑调用与实际尝试。预算已支持单 Run 的串行前置检查、尝试次数、分项 token 与 unknown 标记。

Claude Code 的吸收依据为公开 Messages 协议、P0 行为研究及固定版本的开源对照。采用内容块、独立传输、流式事件和统一错误语义。Core 增加 JsonValue 显式类型导出，P1.1 wire 结构保持 v1。 [架构及源码边界](../architecture/MODEL_GATEWAY_ARCHITECTURE.md) · [Claude Code 对应](../research/CC_MODEL_GATEWAY_MAPPING.md) · [ADR-012](../adr/ADR-012.md)

## 真实模型验证

使用用户已配置的 Anthropic-compatible relay，模型为 `deepseek-v4-flash`。沙箱默认网络首次调用获得 CONNECTION_ERROR，未收到 HTTP 响应。经授权网络完成 8 次上游请求，无自动重试。正常文本非流式、文本 SSE、单工具、多工具及模拟工具结果回传均有真实响应。首轮多工具和回传各在 80 输出 token 处截断，网关保留截断状态。两次限额提高至 192 token 的同模型复测分别返回 2 个工具意图和正常的后续文本。受控输出上限用例同样正确标记为截断。所有业务输入、工具定义与结果均为合成数据，实际工具执行次数为 0。relay 价格未知，联调记录为空成本。Chat Completions 和 Anthropic 官方直连只有对应协议证据，真实联调未运行。

- [默认网络失败证据](../../evidence/p1-2/smoke/live.json)
- [授权网络首轮结果](../../evidence/p1-2/live-authorized/live.json) · [脱敏轨迹](../../evidence/p1-2/live-authorized/live-trace.jsonl)
- [两次补充验证](../../evidence/p1-2/live-followup/live.json) · [补充轨迹](../../evidence/p1-2/live-followup/live-trace.jsonl)

## 验收与覆盖

全量 154 项测试通过，0 失败、0 跳过。核心模型包行覆盖率 91.40%（1190/1302），分支覆盖率 80.29%（334/416），排除 smoke 和 benchmark 命令入口。全量覆盖 JSON 保留入口的单独数据。mypy、Ruff、pip check 和 compileall 全部通过。性能基线保存 930 个样本。

30 个 MP 编号有自动化证据，适用的两套供应商协议均在相同测试覆盖。关键路径包括随机分片、UTF-8、跨块工具参数、无终止标记、429/Retry-After/5xx、连接与内容空闲超时、取消真实 loopback HTTP 连接、队列、背压和凭据重定向隔离。性能基线覆盖解析、组装、Gateway、Direct HTTP、并发及清理，全部固定合成字节和环境。G01–G18 的测试、真实样本和性能数据逐项列于追踪矩阵。

[测试日志](../../evidence/p1-2/P1_2_TEST_RESULTS.txt) · [覆盖率](../../evidence/p1-2/P1_2_COVERAGE.json) · [30 项测试矩阵](../evaluation/MODEL_PROTOCOL_TEST_MATRIX.csv) · [验收追踪](../prd/P1_2_REQUIREMENT_TRACEABILITY.csv) · [能力矩阵](../evaluation/MODEL_CAPABILITY_MATRIX.csv) · [性能基线](../evaluation/MODEL_GATEWAY_BENCHMARK.md)

## 后续边界

生产价格、跨租户延迟/吞吐和未配置的供应商能力仍需各自的验证。Chat Completions 保持单 Choice 配置，工具历史的业务 schema 验证和实际执行由 P1.3 负责。流消费者须耗尽或显式关闭迭代器。真实联调的历史轨迹以当时记录的字段为准，最新离线轨迹包含 UTC 开始与结束记录时间。Git 分支为 `codex/nexus-p1-2`，用本地 git log 确认提交。 [P1.3 交接](P1_3_HANDOFF.md)
