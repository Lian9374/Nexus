# 相关工作与可证伪差距
- Cordon 已验证存在。预印本研究 task-level semantic transaction、外部效果暂存和提交检查、委派权威与审计。Nexus 不能将语义事务或防重复作为首创。[Cordon](https://arxiv.org/abs/2606.17573)
- “Agent Tool Action Recovery”未核实为正式题名。核实到直接相关的预印本 Idempotency Is Not Recovery，研究 fault injection 下耐久准备、供应商幂等与核对的作用。当前结果没有独立复现。[Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353)
- LIMBO 用已提交效果账本验证 harness、模型和工具契约对副作用的作用，覆盖晚提交、重投与部分批次。Nexus 必须控制相同契约，比较能正确识别独立退款的能力。[Where Does Exactly-Once Live?](https://arxiv.org/abs/2609.29095)
- Saga 将长事务拆成具有补偿的子事务，事务消息投递可用 outbox，数据库并发使用交易隔离与行级预留。[Sagas 论文](https://dl.acm.org/doi/10.1145/38713.38742) · [Transactional Outbox](https://microservices.io/patterns/data/transactional-outbox.html) · [PostgreSQL 隔离](https://www.postgresql.org/docs/current/transaction-iso.html)
可证伪假设 H1：跨普通、管理接口及并发 worker 复用服务端审批身份，配合订单行余额预留，在相同成熟框架配置下，减少重复和超额，同时保留合法第二退款。对照需要在 B2/B3 同样启用官方推荐稳定键和持久化，另加“成熟框架 + 普通业务层”的强对照。若强对照达到相同正确率、故障恢复和维护成本，则收缩为 Commerce 适配及评测。
H2：查询能力不足时显式 UNKNOWN 可控制资金风险。实验同时报告完成、接管、已落账未确认、完全未提交，避免把停写视作成功。
