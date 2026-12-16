# P1.4 真实模型联调

使用已经配置的 Anthropic Messages 兼容端点和 deepseek-v4-flash。真实模型自行选择工具和调用顺序。请求任务、轮次、用量、输出和工具状态均来自原始记录，运行时没有固定调用脚本。每项最多 3 次请求，电商调整为 5 次。首次上限为每次 192 输出 Token，三个截断场景随后在 384 Token 上限下复核。所有业务数据来自合成工具，真实资金操作为零。提供商未提供可核对费率，因此记录的成本字段为空。

| 场景 | 首要证据 | 观测到的结果 |
| --- | --- | --- |
| R01 普通问答 | [结果](../../evidence/p1-4/live/R01-general/result.json) | 1 轮，回答一周 7 天，工具调用为零 |
| R02 单工具计算 | [结果](../../evidence/p1-4/live/R02-calculation/result.json) | 2 轮，调用计算器一次，得到 150 |
| R03 多工具调查 | [成功结果](../../evidence/p1-4/live/R03-commerce/result.json) | 3 轮，4 次只读工具调用，核对出 CNY 299.00，完成状态 VERIFIED |
| R04 参数错误后修正 | [复核结果](../../evidence/p1-4/live/R04-replan/result.json) | 收到本地注入的参数错误，第二轮达到 384 输出 Token，未提交修正工具调用 |
| R05 缺少信息 | [复核结果](../../evidence/p1-4/live/R05-clarify/result.json) | 请求用户提供订单号，运行时进入 WAITING_FOR_USER |
| R06 未知写入 | [结果](../../evidence/p1-4/live/R06-unknown/result.json) | 本地 SQLite 确认一次写入，响应丢失使确定性为 UNKNOWN，运行暂停 |

R03 的成功试次使用 core 0.1。后续加上领域提示 synthetic-commerce-0.1 的两次真实试次分别在 192 和 384 输出 Token 上限截断在首轮，因而没有发出工具调用。最终代码的 core 0.1 复测在 192 上限下也触发截断。带领域提示的离线多轮演示通过。R04 在 192 和 384 的两次尝试都因输出截断停止。R05 的 192 尝试同样截断，384 尝试取得澄清。模型稳定性结论以这些实测样本为限。 [保留的真实试次](../../evidence/p1-4/live/attempts/README.md)

```powershell
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo live-core --provider anthropic --output .venv-foundation/p14-live-core
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo live --provider anthropic --output .venv-foundation/p14-live-domain
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo live-replan --provider anthropic --output .venv-foundation/p14-live-replan
```
