# Model Gateway benchmark

在同一 Python 3.12.10 / Windows 环境使用 HTTPX MockTransport 重放合成响应。比较 Direct HTTP 和 Model Gateway 时使用相同模型请求参数、相同响应字节与分片。Direct HTTP 只读取响应。Gateway 额外完成正常化、组装、验证和有界观测。另分别计量 SSE 字节解析和标准块组装。本基准适用于本地协议开销，不代表真实端点速度、Agent 完整耗时或生产吞吐。

覆盖普通文本、大文本、单工具、并行工具和大参数。在 64、1024、8192 字节切片下分别记录每组 15 个样本。另测 16 并发和消费者关闭后的资源清理。tracemalloc 的峰值仅反映 Python 内存分配，活跃连接在 MockTransport 中指并行响应体。真实连接取消另有 loopback 测试。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.model.benchmark --repetitions 15 --output .venv-foundation/bench-p1-2
```

原始 CSV 保存秒、模式、样本序号、响应大小、切片大小、活动响应和分配峰值。环境文件保存基线 commit 和实际工作树源码摘要，方便核对本地复跑。真实 relay 的时延独立报告于阶段交付。 [原始 CSV](../../evidence/p1-2/benchmark/model-gateway.csv) · [环境与源码摘要](../../evidence/p1-2/benchmark/environment.json)

## 实测

930 个样本。下表为 1,024 字节分片下的中位数，单位为毫秒。

| 场景 | SSE | 组装 | Direct HTTP | Gateway |
|---|---:|---:|---:|---:|
| 普通文本 | 0.018 | 0.021 | 0.233 | 0.912 |
| 长文本 | 0.575 | 0.038 | 0.341 | 2.685 |
| 单工具 | 0.037 | 0.066 | 0.262 | 1.298 |
| 并行工具 | 0.059 | 0.091 | 0.248 | 1.596 |
| 大参数 | 0.300 | 0.120 | 0.312 | 1.767 |

16 请求并发组的批次中位耗时为 23.051 ms，同时最多 16 个响应体活跃。消费者读取首个事件并关闭流的中位耗时为 1.119 ms，15 次均确认计数归零。
