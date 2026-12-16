# Tool Execution Benchmark

Python 3.12 和 Windows 环境下使用固定延迟为 25 ms 的合成只读工具。并发度 1、5、10、20 各比较 Direct、串行提交与有界并行提交。每组合先预热 1 次，再采集 12 次，每次 20 个调用。Direct 也受对应并发上限。额外记录同一无等待工具的直接调用、参数校验、权限、Hook、Journal、完整分发、超时和取消共八组测项。使用系统高精度时钟记录运行时和排队耗时，使用 tracemalloc 估计 Python 分配峰值。卷内无业务或供应商网络时延。

实测环境为 Windows 11、Python 3.12.10、AMD Ryzen 9 8945HX（32 个逻辑处理器）和 31.30 GiB 可见物理内存。输入固定，无随机种子。基线提交为 `bb37237`，本次执行的 P1.3 源文件 SHA-256 随原始数据保存。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.tools.experiments benchmark --output .venv-foundation/p13-benchmark
```

并行度的收益以只读且彼此独立的任务为样本。测试有效性依赖实际开始和结果终态。CSV 保留吞吐、p50/p95/p99、并发峰值、内存、排队和失败计数。 [原始测量](../../evidence/p1-3/benchmark/tool-benchmark.csv) · [复现环境和源码摘要](../../evidence/p1-3/benchmark/environment.json)

| 并发上限 | Direct 批次中位数 | 串行分发批次中位数 | 并行分发批次中位数 | 串行相对并行耗时 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 621.12 ms | 622.40 ms | 634.58 ms | 0.98× |
| 5 | 121.50 ms | 619.33 ms | 150.16 ms | 4.12× |
| 10 | 60.03 ms | 619.41 ms | 102.85 ms | 6.02× |
| 20 | 29.27 ms | 617.64 ms | 73.55 ms | 8.40× |

共采集 240 条样本，各批次失败计数为 0。无等待工具直接调用的中位数为 0.004 ms，完整分发为 0.671 ms，相差约 0.667 ms。超时和取消路径的中位数分别为 15.420 ms 和 0.257 ms。
