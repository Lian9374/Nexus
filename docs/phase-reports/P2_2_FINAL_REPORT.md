# Nexus P2.2 事务执行阶段验收

| 验收维度 | 结果 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| TRANSACTION_EXECUTION | PASS |
| SECURITY_GUARDS | PASS，在本地沙箱和已授权方案语义内 |
| HARNESS_INTEGRATION | PASS |
| LIVE_INTEGRATION | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P2_3_READINESS | READY |

Java Commerce 实现持久 Business Intent、Approval Validation、Effect Ledger、托管执行和审计指标。幂等键由服务端创建；订单锁和活动 Effect 唯一索引在跨请求和跨 Run 时保护余额。Effect 的 PREPARED 与 EXECUTING 在本地提交后才调用独立 Payment Sandbox。Python 事务 Middleware 只执行运行时绑定的意图，Completion Verifier 需要匹配的已确认退款回执。 [架构](../architecture/TRANSACTION_ENGINE_V0_1.md) · [接口](../contracts/TRANSACTION_API_CONTRACT.md)

- **旗舰订单**。离线 Agent 发起调查、生成方案并等待人工审批。在独立客户入口批准后完成 **CNY 299.00** 模拟退款，运行结果 VERIFIED。重放同一 Intent 返回原退款编号，独立数据库中仍只有一笔，另一商品未被更改。
- **安全性**。撤销、过期、金额变更、未授权身份和错误的 Run 意图绑定均被拒绝。并发创建返回相同 Intent，两个执行请求只在支付沙箱生成一笔记录。写入启动 Ledger 失败时没有支付记录。
- **不确定性**。支付已提交但响应异常，以及沙箱成功后本地结算失败，均产生 UNKNOWN。独立沙箱各留一笔；同意图再请求不会重付，替代 Intent 也不能绕过订单占用。
- **真实模型**。deepseek-v4-flash 通过固定工具自主查询、建案并报告等待审批。测试人员使用独立客户入口授权后，模型执行一个单独的合成订单 **CNY 125.00**，真实沙箱回执与独立数据库的一笔记录一致。未接触真实支付。

[离线验收](../../evidence/p2-2/offline.json) · [真实模型](../../evidence/p2-2/live.json) · [Harness 轨迹](../../evidence/p2-2/transaction-trace.jsonl)

**265 项 Python 测试和 2 项 Java 测试通过。** 类型、格式、依赖和编译检查通过。P2.1 的六组原生 HTTP 验收全部回归通过。Compose 配置可解析，运行验收使用两个原生 Java 进程与各自 PostgreSQL 数据库。 [自动化记录](../../evidence/p2-2/python-tests.txt) · [P2.1 回归结果](../../evidence/p2-2/p2-1-regression.json)

当前支持同一方案的稳定意图、单订单活动 Effect 屏障和明确的保守诊断。自动核对、跨工具业务语义解析、租约和补偿留待后续阶段。 [延期实验](../evaluation/DEFERRED_EXPERIMENTS.md) · [P2.3 接续](P2_3_HANDOFF.md)
