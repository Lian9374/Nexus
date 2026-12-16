# P2 Commerce 接续

基础版本为 Nexus Harness v0.1.0。P2 可通过 Runtime API、Registry、ToolImplementation 和现有 HTTP Adapter 接入独立部署的 Spring Boot 服务。使用受控目标、TLS、固定源及请求字段白名单，服务独立验证认证、租户和订单归属。

先接入订单、售后政策、仓库验收、资格与金额查询。服务提供确定性金额、币种、政策版本及证据引用。退款执行、授权审批和外部交易状态必须由可信服务控制。模型理解意图、选择工具并陈述证据，不承担权限授予、退款金额决定或支付成功判定。

最小模拟 API 复用 P1.3 的本地 HTTP fixture，执行真实 loopback HTTP 请求并可使用独立 SQLite 核对测试副作用。无需为 P2 开始而新建 Knowledge、RAG 或 MCP 依赖。 [模拟 API 源码](../../src/nexus/tools/experiments.py) · [HTTP 集成测试](../../tests/integration/test_p13_http.py)

已有写操作前 Journal 检查、Run 内阻断和同一 SQLite 会话预约阻断。跨会话、跨代理、可信业务回执及重新核对由事务阶段接续。先以只读业务接口进入 P2，真实资金写入继续受独立授权和事务设计约束。

[运行和工具契约](../contracts/HARNESS_EXTENSION_CONTRACT.md) · [HTTP 接入示例](../architecture/HTTP_TOOL_POLICY_EXAMPLE.md) · [事务接入](../architecture/TRANSACTION_ENGINE_INTEGRATION.md)
