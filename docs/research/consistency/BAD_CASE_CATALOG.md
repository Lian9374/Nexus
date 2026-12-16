# 失败案例目录
| 案例 | 触发/来源 | 影响及风险 | 最小复现 / 处理 |
|---|---|---|---|
| BC-01 | 模拟支付落账后丢响应或进程退出 | 本地 B1，换键重发，重复效果 | E01，按不同 provider contract 运行，稳定键或核对 |
| BC-02 | 模拟普通和管理接口采用两种键 | 本地 B1，重规划后可能重复 | E02 + E02-distinct，服务端业务身份 |
| BC-03 | 模拟 worker 并发争用余额 | 本地对照组，两个独立审批均合法但总额超限 | E03-balance，事务内预留 |
| BC-04 | LangGraph 节点中断再恢复 | 官方文档说明节点可重进，interrupt 前的外部副作用须幂等 | 测项为恢复后读取独立账本；待 B2 实跑 |
| BC-05 | Temporal Activity 已执行业务写入但完成回执未记录 | 官方文档的重复执行边界，应用负责幂等 | 测项为 Activity 重试时复用外部幂等键；待 B3 |
| BC-06 | Restate 持久步外部已经提交，journal 尚未记录 | 官方文档建议使用可重试和幂等的副作用，危险在第三方接口边界 | 模拟支付落账后退出；待部署 Restate |
前 3 项适用本次 lab 源码。后 3 项为文档约束和待运行实验，无维护者 issue 或修复版本声明。OpenCode、OpenHands、Agents SDK 的真实维护者 issue 逐版本复现尚未完成。
[LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Temporal Activities](https://docs.temporal.io/activities) · [Restate Durable Steps](https://docs.restate.dev/develop/python/durable-steps)

## 公开历史报告

| 案例／版本 | 上游触发及最小复现设计 | 维护处理与风险 |
|---|---|---|
| [Agents SDK #5409](https://github.com/openai/openai-agents-python/issues/5409)，报告为 0.24.0、Python 3.12.10 | Fake Model 发出需批准工具，保存已批准 RunState。模拟支付落账后退出子进程，加载旧状态再调用 Runner，检查权威账本。报告方观察到重复效果。Nexus E01 模拟同一关键窗口，未运行该 SDK 历史版。 | issue 页面显示已关闭、关联 [#5424](https://github.com/openai/openai-agents-python/pull/5424)。讨论建议使用提供商强制键，或证明早先请求不会产生效果。关闭状态不代表外部副作用原子化。 |
| [OpenCode #69515](https://github.com/anomalyco/opencode/issues/69515)，OpenCode 2.x、Windows，确切版本未载明 | 触发自动压缩后中止，对比失败和成功 session_message 行的模型、token、摘要与错误字段。Nexus 未独立运行此历史用例。 | 查询页面显示 Backlog 且标签为新功能/改进。缺少失败时元数据影响恢复可诊断性，未见资金效果受影响的证据。 |
| [OpenHands SDK #4331](https://github.com/OpenHands/software-agent-sdk/issues/4331)，报告为 1.39.1 | 让脚本模型重复同一缺少必选字段的工具调用、记录达到错误阈值后的终态和纠正事件。Nexus 未独立运行该历史版。 | issue 页面已关闭，关联 [#4332](https://github.com/OpenHands/software-agent-sdk/pull/4332)。该报告说明工具参数触发中断的体验问题；不能推出重复退款缺陷。 |
| [LangGraph #6208](https://github.com/langchain-ai/langgraph/issues/6208)，历史版本分布待核 | 同一节点存有多个挂起项，分批恢复其中一项并记录节点重执行及其他挂起项。B2 实验使用单 interrupt。 | 研究“选择性 interrupt 恢复”关联变更，实际影响/修复版本待对照安装验证。 |

Restate 和 Temporal 的条目描述公开执行合同。未发现足以在本阶段归因为这两个框架自身造成重复退款的已复现实证。
