# P2.2 接续条件

从 P2.1 Commerce API 和独立支付沙箱开始。订单归属、确定性报价、政策及仓库证据已可查。退款由业务提案和人工审批绑定，下一阶段需要消耗经过当前状态重查的授权。

受控执行入口应在提交前重查租户、主体、审批有效期、可用金额和方案指纹。付款服务提供独立支付和退款记录、已验证的作用域幂等键及商户参考查询。Approval 与 Payment API 当前由不同凭据保护。

P2.2 建立 Business Intent、Approval Validation 和受控 Transaction Middleware 时沿用 Dispatcher。P3 再处理跨工具语义重复、UNKNOWN 恢复及跨 Agent 并发。保持只读 Runtime 与写入口隔离。

[API](../contracts/COMMERCE_API_CONTRACT.md) · [架构](../architecture/COMMERCE_ARCHITECTURE.md)
