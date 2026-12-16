# Nexus Phase 0

[阶段报告](docs/phase-reports/P0_FINAL_REPORT.md) · [逐项退出矩阵](docs/phase-reports/P0_EXIT_GATE_CHECKLIST.md) · [实验报告](docs/evaluation/BASELINE_EXPERIMENT_REPORT.md) · [证据索引](evidence/EVIDENCE_REGISTRY.csv)

## 运行

在此目录使用 Python 3.12。实验只访问新建的本地模拟数据库。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r research-lab/requirements.lock.txt
python research-lab/lab.py --output evidence/experiments/replay-p0
.venv/Scripts/python.exe research-lab/frameworks.py B2 --output evidence/experiments/replay-b2
.venv/Scripts/python.exe research-lab/frameworks.py B3 --temporal-binary <temporal-1.5.0-exe> --output evidence/experiments/replay-b3
.venv/Scripts/python.exe research-lab/boundary_probe.py --temporal-binary <temporal-1.5.0-exe> --output evidence/experiments/probes-replay
```

Temporal 另支持 --temporal-address 指向本地实验服务。省略二进制与地址会由 SDK 尝试下载固定版本开发服务。运行目录必须不存在；清理时仅移除你本次新建的 replay 目录。保留固定版本原始证据包。

## 查看和复核证据

汇总 [BASELINE_RESULTS.csv](bench/baseline-results/BASELINE_RESULTS.csv) 的 evidence 列对应 [P0_RAW_EVIDENCE.zip](evidence/experiments/P0_RAW_EVIDENCE.zip) 内目录。各试验包含 trace.json、payments.db、commerce.db，框架组另提供 checkpoint 或 history。SHA-256 在同目录。解压后用 Python sqlite3 查询 payments.db 的 refunds 表，或调用 export_evidence.py 交叉核对所有 CSV、trace 和数据库。合成数据及实验环境禁止用于真实资金。

## P1.1 Harness Foundation

在 Nexus 目录用 Python 3.12 安装并运行。以下 PowerShell 命令使用
`.venv-foundation` 隔离开发工具与 P0 实验依赖。

```powershell
python -m venv .venv-foundation
.venv-foundation/Scripts/python.exe -m pip install -e ".[dev]"
.venv-foundation/Scripts/nexus-foundation-smoke.exe --output .venv-foundation/smoke
.venv-foundation/Scripts/python.exe -m pytest --cov=nexus.core --cov-branch
.venv-foundation/Scripts/python.exe -m mypy
.venv-foundation/Scripts/python.exe -m ruff check src tests
.venv-foundation/Scripts/python.exe -m ruff format --check src tests
.venv-foundation/Scripts/python.exe -m pip check
```

Smoke 使用脚本构造的模型消息和工具结果，输出可由后续 Adapter 测试重放的 JSON 与 JSONL 样本。
[阶段报告](docs/phase-reports/P1_1_FINAL_REPORT.md) · [基础架构](docs/architecture/P1_1_FOUNDATION_ARCHITECTURE.md) · [Smoke 轨迹](evidence/p1-1/P1_1_SMOKE_TRACE.jsonl)
