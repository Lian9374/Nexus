# Nexus P2.3 阶段验收

| 维度 | 结果 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| COMMERCE_E2E | PASS |
| HUMAN_IN_THE_LOOP | PASS |
| TRANSACTION_SAFETY | PASS，隔离模拟范围 |
| LIVE_INTEGRATION | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P3_READINESS | READY |

## 业务闭环

Commerce Agent 复用 Model Gateway、AgentRuntime、Tool Dispatcher 和 SQLite。订单、工单、方案、客户审批、Intent 与 Effect 保存在 Commerce PostgreSQL。支付沙箱有独立数据库。领域提示和工具配置按 Run 应用。后端数据以当前用户消息的数据块提供。方案写入后 Runtime 立即停在人工审批状态。续办通过 Java 重新读取当前业务状态，只向新的 Run 暴露执行已绑定 Intent 的能力。 [架构](../architecture/COMMERCE_AGENT_V0_1.md) · [工单接口](../contracts/COMMERCE_CASE_CONTRACT.md)

旗舰订单 ORD-1024 在新的 CLI 进程中由客户批准并续办，复用原 Session，启动独立 Run。执行 Run 只调用一次退款工具，独立支付库确认一笔 **CNY 299.00**，另一件商品退款累计为零。工单为 REFUND_COMPLETED，沙箱回执为 `e6d873a7-133e-430c-a4a6-76886d759219`。审批前支付库无新增记录。人工审批、Run、Intent、Effect 及回执可按工单串联查询。

咨询、正常退款、跨进程继续、拒绝、过期、金额变更、撤销、订单歧义、资源越权、重复执行、仓库未验收、注入文本与 UNKNOWN 均按合成场景验证。未知结果保留，替代工单和重复执行均被阻断。 [独立业务验收](../../evidence/p2-3/agent-result.json) · [旗舰轨迹](../../evidence/p2-3/agent-trace.jsonl)

## 模型与自动化验证

真实模型 `deepseek-v4-flash` 经 Anthropic-compatible 接口通过普通 SSE 流、失败后的合法重新规划、多工具调查、人工等待和授权后执行。订单查询失败后，模型通过客户订单列表继续调查。建案 Run 使用 4 次模型调用及 9 次工具调用。续办 Run 使用 5 次模型调用及 10 次工具调用，执行工具只调用一次。独立支付库确认 ORD-LIVE 一笔 **CNY 125.00**，回执 `59eca21b-d050-477c-b8cc-672507ead045`。 [真实模型记录](../../evidence/p2-3/live-result.json)

267 项 Python 测试和 2 项 Java 测试通过。mypy、Ruff、依赖检查、P2.1 与 P2.2 回归和 Compose 配置检查通过。Docker 守护进程未运行，实际系统联调使用两个 Java 进程及各自的 PostgreSQL 数据库。 [质量检查](../../evidence/p2-3/checks.txt) · [P2.1 回归](../../evidence/p2-3/p2-1-regression.json) · [P2.2 回归](../../evidence/p2-3/p2-2-regression.json)

## 运行范围与接续

通过 /cases、/case、/approvals、/approve、/reject、/revoke 和 /resume-case 查看或处理工单。当前 CLI 使用服务端固定的模拟客户身份。调查历史存入 SQLite，工单从确定性方案开始持久化。已批准方案在付款前仍须重算和检查。自动对账、跨入口语义匹配和受控恢复留待 P3，评测研究留待 P6。 [PowerShell 启动与操作](../../applications/commerce/README.md) · [P3 交接](P3_HANDOFF.md)
