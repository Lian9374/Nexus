# 商业产品比较（2026-12-15）
| 产品 | 客户／部署及计费形态 | 执行、权限与审批 | 观测、接管及外部集成 |
|---|---|---|---|
| Gorgias AI Agent | 电商品牌客服，云客服套件 | Shopify 动作覆盖取消、改地址、改商品。商家可配置动作触发与约束 | Shopify 工单工作台，人工可接手；并发、重试、资金级别批准 UNKNOWN |
| Intercom Fin | SaaS 与电商，云，按方案及处理成果计费 | Tasks 可退款，Data connector 模板有取消、更新、退款。文档说明这些模板缺少自带确认步骤，需核对实际配置 | 接 Shopify、BigCommerce 等。内部交易级别追踪和并发 UNKNOWN |
| Shopify | 商家和 App 开发者，平台订阅和 API | GraphQL Admin API 可退款、取消订单，带 scope 与幂等机制。审批由商家或调用方实现方式待核对 | 可查退款、订单、交易。端到端跨 CRM 语义去重 UNKNOWN |
| Zendesk AI | 企业客服，云套件 | Advanced AI Agents 可经 action flows 调用集成。具体退款流程、资金审批机制 UNKNOWN | Zendesk 工单接管，内部幂等和并发 UNKNOWN |
| Ada | 企业客服，云 AI Agent | Actions 集成外部 API，可用于业务动作。当前研究未核验可直接启用的 Shopify 退款模板 | 可供企业集成系统和人工升级，退款审批、补偿、并发 UNKNOWN |
厂商成功案例口径不能与 Nexus 对比。未发现这五者共同公开的资金重复率或恢复率统计。应以同权限、同故障、同支付能力的运行结果建立比较。
- [Gorgias Shopify actions](https://docs.gorgias.com/en-US/ai-agent-actions-make-changes-to-shopify-orders-757792)
- [Intercom Fin Tasks](https://www.intercom.com/help/en/articles/9569407-fin-tasks-explained) · [连接器模板](https://www.intercom.com/help/en/articles/9909996-use-data-connector-templates) · [商业方案](https://www.intercom.com/help/en/articles/9061614-fin-and-intercom-plans-explained)
- [Shopify refundCreate](https://shopify.dev/docs/api/admin-graphql/2026-10/mutations/refundCreate)
- [Zendesk AI Agents 高级动作流](https://support.zendesk.com/hc/en-us/articles/11149761264666-Creating-advanced-action-flows) · [Ada Docs](https://docs.ada.cx/)
