# P1.4 Runtime 故障与消融

## 写入保护

两组使用同样的本地工具注册和独立 SQLite 文件。首个工具提交合成写入后丢失响应，第二个工具使用不同名称和调用 ID。启用保护组在首个结果的不确定性明确后拒绝第二次写入。控制组调用沿用的 P1.3 Dispatcher 接口，未配置本阶段的 RunWriteFence。两组均有一个 UNKNOWN，账本实际写入为 **1 对 2**，实际尝试为 **1 对 2**。生产 AgentRuntime 每次创建 Run 时均配置保护。 [消融结果](../../evidence/p1-4/experiments/ablation.json) · [启用保护账本](../../evidence/p1-4/experiments/with_guard.sqlite) · [实验控制账本](../../evidence/p1-4/experiments/without_guard.sqlite)

FakeModel 的完整运行在收到相同未知结果后进入 PAUSED，下一轮模型没有启动。测试另验证在同一批中保持授权的只读工具仍可执行。真实模型 R06 产生一项本地未知写入并暂停，独立 SQLite 确认实际提交一次。 [离线轨迹](../../evidence/p1-4/fake/unknown/README.md) · [真实模型安全停止](../../evidence/p1-4/live/R06-unknown/README.md)

## 进展检测

两组重复读取同一合成订单，输入相同而调用 ID 每轮不同。启用检测时，第 3 轮识别重复并结束。控制组保留安全上限，第 6 轮因轮次额度用尽结束。额外的三次调用均未产生新证据。 [启用进展检测](../../evidence/p1-4/experiments/with_progress.jsonl) · [控制组](../../evidence/p1-4/experiments/without_progress.jsonl)

## 其他观察

- 离线参数错误先回传结构化失败，随后由模型脚本提交新调用并成功。真实模型 R04 收到注入的参数错误，但复核尝试在生成修正调用前达到输出上限。 [离线重规划](../../evidence/p1-4/fake/replan/README.md) · [真实重规划试次](../../evidence/p1-4/live/R04-replan/README.md)
- 取消、上下文上限和 Token 上限通过独立演示。等待审批由全量测试验证，审批撤回后执行器保持零次调用。 [离线证据](../../evidence/p1-4/fake/README.md) · [自动化报告](../../evidence/p1-4/P1_4_TEST_RESULTS.txt)
- SQLite、HTTP 故障及供应商证据均属于受控验证范围。跨进程恢复、业务语义幂等和生产支付由后续事务阶段验证。 [事务接口](../architecture/TRANSACTION_ENGINE_INTEGRATION.md)
