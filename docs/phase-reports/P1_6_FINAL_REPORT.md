# Nexus P1.6 发布验收

Nexus Harness v0.1.0 完成了 P1.1–P1.5 的集成审计和本地版本交付。以 P1.5 提交 ae9a1c4 为基线复跑 259 项测试，使用正式 wheel 安装到干净 Python 3.12 虚拟环境。P2 现可从只读 Commerce 服务接入开始。

| 验收维度 | 状态 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| SECURITY_GUARDS | PASS，在单 Run 及同一 SQLite 会话的现有保护范围内 |
| LIVE_INTEGRATION | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P2_READINESS | READY |

## 实际修复

- 统一 CLI 与本地程序的 Bootstrap，接通 TOML、进程环境和显式参数。修复真实 Provider 的旧 Smoke 输出上限覆盖 CLI 配置的问题，价格存在时复用 Gateway 和 Runtime 的版本化费率。
- 修复持久化缺口。UNKNOWN 写入后的暂停状态曾允许同一会话预约新 Run，现在预约在同一事务中检查历史 Journal 和检查点。
- 新增脱离 Runtime 的只读 Replay，校验 Run、Session、顺序和时间；可通过已授权的工件仓库导出文件。离线电商模型根据当前缺失证据和可见工具决定调用，没有把步骤顺序固化在 Runtime。
- 保留既有消息、权限、工具和会话契约。SQLite 仍作为本地 Harness 方案。 [总体架构](../architecture/NEXUS_HARNESS_V0_1_ARCHITECTURE.md) · [扩展契约](../contracts/HARNESS_EXTENSION_CONTRACT.md)

## 核心验收

| 场景 | 核对结果 |
| --- | --- |
| E2E-01 普通问答 | 干净环境中的已安装 CLI，单轮、零工具 |
| E2E-02 单工具 | 已注册 Calculator 计算 150，模型收到结果后回复 |
| E2E-03 电商调查 | 离线 3 轮、4 个工具，合成金额 CNY 299.00 |
| E2E-04 动态重规划 | P1.4 部分失败回归验证结构化参数错误后重新调用 |
| E2E-05 权限拒绝 | 模拟写入撤权和非法参数均不启动执行，独立账本零写入 |
| E2E-06 预算终止 | 模型、工具批次、时间及费用的既有预留与拒绝用例通过 |
| E2E-07 取消 | SIGINT 结束已启动的模型流并保存终态 |
| E2E-08 会话继续 | 新 CLI 进程读回 SQLite 历史，新增 Run，历史工具没有再次执行 |
| E2E-09 结果 UNKNOWN | 实际写入一次后丢失响应，同批次另一写工具拒绝；重开数据库后同会话新 Run 被拒绝。另以数据库故障拦截启动记录，账本零写入 |
| E2E-10 Trace Replay | 导出有序轨迹，离线回放未创建数据库，原执行计数不变 |

[测试日志](../../evidence/p1-6/P1_6_TEST_RESULTS.txt) · [Wheel 验证](../../evidence/p1-6/wheel-smoke.json) · [模型协议 30 项用例](../evaluation/MODEL_PROTOCOL_TEST_MATRIX.csv) · [关键安全测试](../../tests/integration/test_p16_release.py)

最终 **263 项通过，0 失败、0 跳过**。mypy 严格检查 64 个源文件，Ruff、依赖和编译检查通过。Wheel 已安装到干净环境，并在源码目录之外且未提供模型凭据时运行验证。

## 真实模型与版本边界

在用户已配置的 Anthropic-compatible 端点，deepseek-v4-flash 实际完成普通问答、流式输出和计算器调用。首次多工具 Smoke 因旧上限截断。修正后，模型在 3 轮内自行发起 5 次只读工具调用，确定性工具和最终回复均给出 CNY 299.00。没有生产退款，已配置端点没有可核对的费率。 [真实模型记录](../../evidence/p1-6/live-final.json) · [首次试次](../../evidence/p1-6/live-initial.json)

运行保护不跨会话或代理做语义幂等。自动恢复、生产事务、完整上下文压缩、长记忆、Skills、Hooks Engine、MCP、Subagents、Automation 和完整 Commerce 产品由后续阶段接续。现有 Middleware 是独立扩展接口。 [P2 交接](P2_HANDOFF.md) · [P6 延期清单](../evaluation/DEFERRED_EXPERIMENTS.md)
