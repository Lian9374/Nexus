# Nexus P1.1 最终开发报告

**P1.1 验收状态为 PASS。** 本阶段授权允许在 P0 为 PARTIAL 时开展基础工程。指定 PRD、真实用户访谈、真实模型权限及同等领域保护的强对照未补齐。正式 PRD 需求号未获确认，追踪表采用任务书的 G01–G15。这些条件仍限制业务和生产结论，当前基础协议可独立验收。

## 已实现

- `src/nexus/core/` 提供版本化 Message、ContentBlock、ToolCall、ToolResult、ModelRequest、ModelResponse、StreamEvent、Run、Session、Event、ErrorInfo 和预算模型。结构化值在校验后冻结。工具调用、执行尝试和外部业务意图使用独立的引用。
- `src/nexus/contracts.py` 定义模型、工具、上下文、权限、完成验证、预算、存储与事件接口。`config.py` 合并默认值、环境和显式覆写。`bootstrap/` 组合运行配置、内存 SessionStore、EventSink 与可替换组件。
- 依据 P0 的 Claude Code 公开行为吸收内容块、调用关联、流式增量、权限分层和会话生命周期。CC 映射只引用公开证据。Python 3.12 沿用 P0 候选方向，ADR-011 固定 P1.1 JSON 校验方案。
- Run 支持创建、运行、模型/工具/审批等待、暂停和三个终态。自动执行时间排除人工等待和暂停。可确认的 Run 生命周期与外部交易状态分别建模。

## 验证证据

安装后的 nexus-foundation-smoke 命令完成一轮确定性流程。样本包含 3 条消息、8 个模型流事件与 11 个运行事件，最终 Run 为 completed。记录的合成用量为 16 token，其中缓存输入 2 token 已计入 11 个输入 token。合成工具结果由脚本构造。 [消息与状态](../../evidence/p1-1/P1_1_MESSAGES.json) · [运行事件](../../evidence/p1-1/P1_1_SMOKE_TRACE.jsonl)

自动化测试执行 80 项，80 项通过，0 项失败，0 项跳过。Core 行覆盖率 661/663，分支覆盖率 158/160。mypy 严格检查、Ruff lint 与格式、pip 依赖一致性及 compileall 通过。Windows 沙箱的默认临时目录含花括号，首次 editable 安装触发 setuptools 的路径格式化问题。独立虚拟环境复验使用其内部临时目录后安装成功。 [实际测试日志](../../evidence/p1-1/P1_1_TEST_RESULTS.txt)

| 验收 | 状态 | 交付 |
|---|---|---|
| G01 / G02 / G03 | PASS | 安装、消息编解码、供应商无关接口 |
| G04 / G05 | PASS | 调用/执行/意图引用、UNKNOWN 和超时区分 |
| G06 / G07 / G08 | PASS | 状态约束、事件唯一/有序与预算边界 |
| G09 / G10 / G11 | PASS | 可替换依赖、安全错误与日志、安装后 smoke |
| G12 / G13 / G14 / G15 | PASS | 自动化验证、追踪矩阵、CC 映射与 P1.2 契约 |

## 交付与接续

本地分支为 `codex/nexus-p1-1`。同一提交包含源码、文档及复验证据，提交 SHA 可从 `git log -1 --oneline` 查询。真实模型/SSE、Agent Loop、完整工具执行、持久化恢复、上下文压缩、调度、事务引擎和电商实现仍属于后续阶段。当前内存适配器的并发和可靠性范围限单进程，诊断日志与事后资金审计相互独立。获得 P1.2 授权与项目模型访问后，可直接重放规范化流样本。

- [总体架构与配置](../architecture/P1_1_FOUNDATION_ARCHITECTURE.md) · [ADR-011](../adr/ADR-011.md) · [需求与验收追踪](../prd/P1_1_REQUIREMENT_TRACEABILITY.csv)
- [消息协议](../architecture/MESSAGE_PROTOCOL.md) · [模型接口](../architecture/MODEL_PROVIDER_CONTRACT.md) · [工具契约](../architecture/TOOL_CONTRACT.md) · [Run 状态机](../architecture/RUN_STATE_MACHINE.md) · [事件协议](../architecture/EVENT_PROTOCOL.md)
- [Claude Code 对应矩阵](../architecture/CC_TO_NEXUS_FOUNDATION_MAPPING.csv) · [P1.2 交接](P1_2_HANDOFF.md)
