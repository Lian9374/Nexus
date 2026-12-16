# Agent Runtime 与运行控制

[仓库首页](../../../README.md) · [上一级目录](../README.md) · [Runtime 架构](../../../docs/architecture/AGENT_RUNTIME_ARCHITECTURE.md)

- [engine.py](engine.py) 提供 run、stream、cancel 和 get_status。
- [policy.py](policy.py) 定义运行配置、可信主体、完成策略和结果。
- [context.py](context.py) 管理 Prompt 版本、历史和工具视图。
- [budget.py](budget.py) 按模型请求及工具批次做额度预留和结算。
- [progress.py](progress.py) 检测重复工具调用和无进展。
- [metrics.py](metrics.py) 从 RunResult 与共享事件汇总运行指标。
- [demo.py](demo.py) 用 FakeModel 或已配置模型运行合成验证。
- [experiments.py](experiments.py) 运行性能实验及独立账本消融。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo commerce --output .venv-foundation/p14-commerce
```
