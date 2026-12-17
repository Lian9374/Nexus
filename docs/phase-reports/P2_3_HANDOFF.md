# P2.3 与 P3 接续条件

正常模拟退款已通过 Java Transaction Engine。接续保持方案、审批、Intent、Effect、供应商退款 ID 和执行关联各有独立身份。

- 读取 Effect 状态、确定性、商户引用和安全诊断；不可将 EXECUTING 或 UNKNOWN 重置为待执行。
- 供应商退款查询和 Commerce 业务状态是两个独立证据源。若支付已成功但本地结算未完成，下一阶段应依据独立证据补齐本地状态。
- P3 实现跨入口业务身份解析、更细粒度的可用额度预留、超时核对和受控恢复。当前以同一订单活动 Effect 为保守防线。
- 继续将审批交给可信用户入口，将支付凭据保留在 Java 服务，并限制模型只执行运行时绑定的已知 Intent。

[架构](../architecture/TRANSACTION_ENGINE_V0_1.md) · [接口](../contracts/TRANSACTION_API_CONTRACT.md)
