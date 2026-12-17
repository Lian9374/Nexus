# P3 接续

Commerce Agent 已接入静态政策、持久工单、可信客户审批和跨 Run 续办。P3 可沿用 Case → Proposal → Approval → Intent → Effect → Payment Refund 的标识及关联证据。未知或执行中的记录保留；自动对账应对照独立 Payment Sandbox 和 Commerce 本地结算记录，通过显式恢复流程处理。工单展示是权威记录的投影，修复底层业务记录后会反映新状态。

P3 后续范围包括支付结果核对、受控恢复、跨入口业务语义、租约和 fencing。模型对比、压力测试及成本研究继续留待 P6。

[工单接口](../contracts/COMMERCE_CASE_CONTRACT.md) · [P2.3 验收](P2_3_FINAL_REPORT.md)
