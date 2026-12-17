# Nexus P2.1 Commerce 阶段验收

| 验收项 | 状态 |
| --- | --- |
| IMPLEMENTATION | PASS |
| CORE_TESTS | PASS |
| BUSINESS_RULES | PASS |
| HARNESS_INTEGRATION | PASS |
| LIVE_INTEGRATION | PASS |
| RESEARCH_EVALUATION | DEFERRED |
| P2_2_READINESS | READY |

Commerce 与 Payment Sandbox 使用 Java 21、Spring Boot MVC、JDBC、PostgreSQL 16 和 Flyway。分模式运行两个进程，各用独立数据库。Commerce 有真实订单、退货、验收、政策、报价、方案和授权状态。精确金额使用最小货币单位，服务端重新检查所有权、数量、政策、验收和余额。 [架构](../architecture/COMMERCE_ARCHITECTURE.md) · [API](../contracts/COMMERCE_API_CONTRACT.md)

- 退款方案有效期为 15 分钟，审批绑定指纹及额度。金额变化可使已批准的记录不可用。替换方案会撤销旧审批。受控 HTTP 工具仅提供九项只读操作。
- Payment Sandbox 独立处理模拟退款。两笔各 7000 分的并发请求争用 10000 分余额时，仅一笔提交。重复请求直接返回原退款记录，异参复用幂等键得到冲突。模拟提交后响应异常通过独立状态查询核对。
- 离线 Nexus CLI 共 4 轮模型调用和 5 次实际 Commerce HTTP 工具调用，ORD-1024 报价 **CNY 299.00**，最终回复注明尚未退款。真实模型 deepseek-v4-flash 共 3 轮和 7 次工具调用，也给出 CNY 299.00、POLICY-V1。Agent 使用的工具没有支付权限，联调期间支付沙箱记录未增加。 [实测结果](../../evidence/p2-1/acceptance.json) · [真实模型记录](../../evidence/p2-1/live.json)
- Java 2 项测试和 Python 263 项回归通过。两个 Spring Boot 进程在独立的本地 PostgreSQL 数据库上完成六组 HTTP 验收。Docker Compose 通过配置检查。本机 Docker daemon 未运行，容器启动使用等效原生进程验收。 [Java 测试](../../evidence/p2-1/java-tests.txt) · [Python 回归](../../evidence/p2-1/python-tests.txt) · [启动说明](../../applications/commerce/README.md)

P2.2 可接入可信审批验证与受控事务执行。跨工具业务幂等、UNKNOWN 对账和多 Agent 恢复属于后续阶段。研究级性能、消融和模型评测延期至 P6。 [P2.2 交接](P2_2_HANDOFF.md) · [延期清单](../evaluation/DEFERRED_EXPERIMENTS.md)
