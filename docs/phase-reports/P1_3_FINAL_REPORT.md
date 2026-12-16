# Nexus P1.3 阶段报告

**P1.3 验收状态为 PASS。** 开发前通过 P1.1/P1.2 的 154 项回归测试。PRD HR02 的工具基础能力已落实，P0 的真实业务研究及后续 P3 的业务一致性验收分别保留原阶段条件。本次范围依据 P1.3 任务书，交付止于工具执行基础设施。

Python 工程在 `src/nexus/tools` 实现固定版本 Registry、权限发现、不可变 Run 快照、Draft 2020-12 参数校验、统一 Dispatcher、预算及有界 Scheduler、可替换 Middleware、内存 Journal、输出管理与工具遥测。Async、受控 Sync、HTTP 与 FakeTool 共用实现契约。版本、调用、执行、意图和外部交易分开关联。框架复用 P1.2 的 Model Gateway 和 P1.1 v1 消息/事件系统。新增可选工具字段，既有样本兼容。公开工具行为及源码映射已单独记录。 [架构](../architecture/TOOL_EXECUTION_ARCHITECTURE.md) · [Claude Code 对应](../research/CC_TOOL_EXECUTION_MAPPING.md) · [ADR-013](../adr/ADR-013.md)

真实联调使用已有 Anthropic 兼容端点的 `deepseek-v4-flash`。三轮内，模型发起四个本地只读调用，Dispatcher 实际运行订单查询、政策查询、仓库验收和退款核算，随后回传四个对应结果。确定性工具算出 **29,900 分（CNY 299.00）**，模型在后续自然响应中报告了该值。未执行真实退款或任何支付操作。ScriptedModel 另覆盖有限调用与 ToolResult 回传，自动化测试覆盖失败、权限撤回和 UNKNOWN 的回传。 [真实结果](../../evidence/p1-3/live/integration.json) · [真实 Journal](../../evidence/p1-3/live/journal.jsonl) · [ScriptedModel 证据](../../evidence/p1-3/fake/integration.json)

七类故障注入在八个新建的 SQLite 数据库中验证，包含受控 HTTP 本地提交后连接中断、同步线程迟到、应用在写前/写后无法记录 Journal、以及不同 ID 的同意图重复提交。HTTP 故障样本只启动一次写入，独立数据库实际写入一次，ToolResult 保留 UNKNOWN。已开始的同步函数仍可能继续执行，Dispatcher 保持资源许可直到退出并忽略迟到结果。跨进程恢复、跨工具意图去重、生产级锁和真实支付留待事务阶段。 [故障报告](../evaluation/TOOL_FAULT_INJECTION_REPORT.md) · [独立账本](../../evidence/p1-3/faults/T03.sqlite)

- G01–G23 的源码、测试和产物对应关系见 [验收追踪](../prd/P1_3_REQUIREMENT_TRACEABILITY.csv) 与 [工具测试矩阵](../evaluation/TOOL_TEST_MATRIX.csv)。
- 全量回归 224 项通过，失败和跳过均为 0。mypy 严格模式检查 47 个文件，Ruff lint 与格式检查覆盖 60 个文件，依赖和编译检查通过。工具核心模块覆盖 1,034/1,089 行（94.95%）和 244/276 个分支（88.41%），统计分母排除联调脚本 `runner.py` 和实验脚本 `experiments.py`。 [测试日志](../../evidence/p1-3/P1_3_TEST_RESULTS.txt) · [覆盖率数据](../../evidence/p1-3/P1_3_COVERAGE.json)
- 性能基线比较相同只读实现的直接调用、完整分发及 1/5/10/20 并发，数据与逐层开销见 [性能报告](../evaluation/TOOL_EXECUTION_BENCHMARK.md)。
- HTTP 限定固定 URL、origin、数值目标 IP、方法和字段白名单，默认 TLS 验证且拒绝重定向。工作区工具只访问明确授权的只读快照。 [HTTP 示例](../architecture/HTTP_TOOL_POLICY_EXAMPLE.md)
- Git 分支为 `codex/nexus-p1-3`。 [P1.4 交接](P1_4_HANDOFF.md)
