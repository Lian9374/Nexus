# P1.4 Runtime 性能基线

在 Windows 11、Python 3.12.10、AMD Ryzen 9 8945HX with Radeon Graphics、32 个逻辑处理器及 31.30 GiB 可见内存下运行。每个配置预热 1 次、采样 15 次。全部 75 个计时样本使用确定性 FakeModel 和合成数据，无随机种子。源码摘要、依赖和基础提交随结果保存。 [原始性能 CSV](../../evidence/p1-4/experiments/runtime-benchmark.csv) · [实验环境](../../evidence/p1-4/experiments/environment.json)

| 模式 | 样本 | 中位耗时 | 模型调用数 | 工具调用数 | 工具并发峰值 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 网关直调 | 15 | 0.651 ms | 1 | 0 | 0 |
| 普通 Runtime | 15 | 2.665 ms | 1 | 0 | 0 |
| 三轮合成电商 | 15 | 15.966 ms | 3 | 4 | 0 |
| 8 个只读工具串行 | 15 | 266.307 ms | 2 | 8 | 1 |
| 8 个只读工具并发上限 4 | 15 | 66.535 ms | 2 | 8 | 4 |

普通 Runtime 与裸网关的中位耗时相差 2.014 ms，含上下文构建、Session 更新和运行事件。两个只读组为同一批 8 个合成工具，各工具固定等待 25 ms。并发组批次中位耗时为串行的 25.0%。结果描述本地实验，供应商和真实业务服务的等待时间不在这些样本中。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.runtime.experiments --repeats 15 --output .venv-foundation/p14-replay
```

[性能汇总](RUNTIME_BASELINE_RESULTS.csv) · [故障消融](RUNTIME_FAULT_INJECTION_REPORT.md)
