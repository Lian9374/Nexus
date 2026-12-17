# 业务服务集成

[事务工具](transactions.py) 注册固定 Commerce 入口并配置 TransactionMiddleware。执行由可信 Run 绑定 intent_id，金额和审批由本地事务服务决定。 [事务接口](../../../docs/contracts/TRANSACTION_API_CONTRACT.md)

[Commerce Agent](commerce_agent.py) 定义领域提示、按 Run 的可见工具和证据判定。建案与退款由 Commerce API 和原事务服务处理。[领域架构](../../../docs/architecture/COMMERCE_AGENT_V0_1.md)
