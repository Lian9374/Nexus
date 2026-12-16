# 外部操作一致性
五类状态分别持有独立证据。会话描述意图，工具执行记录尝试，支付账本记录效果，审批记录当下授权，任务终态需业务 Oracle 支持。超时后的“已执行”和“未执行”在没有可靠查询、幂等或强制仲裁时可观测等价。旧执行者可能在租约过期后完成外部调用，fencing 只有在外部接收方校验时才能隔离旧执行者。
| 技术 | 作用 | 外部边界 |
|---|---|---|
| 幂等与业务操作身份 | 把所有尝试映射为已批准操作；键含租户、工单、动作、审批项，冻结载荷指纹 | 按 API 的作用域、保留期、载荷冲突规则判断；禁止换键盲重试 |
| 分布式事务／Saga | 受控资源可协调提交，Saga 用各步本地提交与补偿 | 无法要求任意外部 API 参与；退款后的补偿须另行授权 |
| Outbox／Inbox／WAL | 在数据库事务内准备状态和待发送记录，消费端去重；WAL 支持数据库重启 | 无法原子写入独立供应商账本 |
| Event sourcing／Durable execution | 事件可回放，工作结果可跨崩溃续跑 | 未记录外部确认前存在不确定区间 |
| Reconciliation | 用精确引用匹配交易、金额、货币、账户和时间窗 | 查询暂未返回不能作为未提交证据 |
| CAS／乐观锁 | 原子执行额度预留、版本确认 | 竞争失败重读额度和授权，保持 UNKNOWN 预留 |
| 分布式锁／租约／fencing | 降低并行重复，拒绝过期所有者提交 | 不共享锁的人工渠道与供应商仍可能修改资源 |
| MCP 能力契约 | 注册时定义是否有可审计键、查询、可见性和取消规则 | 服务声明须通过合同测试，工具注解不承担权限 |
外部退款模式 A 有键和查询，优先核对并在已证实保留期内以稳定键安全再发。B 依赖供应商返回同一结果，必须识别已接受但未结算。C 只接受权威正证据，缺失继续等待或接管。D 首次写入可按策略审批，未知交接人工取得独立依据。禁止在缺少可信终态时释放额度。
[Stripe 幂等约定](https://docs.stripe.com/api/idempotent_requests) · [Restate Durable Steps](https://docs.restate.dev/develop/python/durable-steps) · [Temporal Activities](https://docs.temporal.io/activities) · [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
