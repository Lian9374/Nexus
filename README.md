# Nexus · Agent Harness 基础框架

Nexus 是用于研究和验证 Agent 运行时的 Python 工程。当前实现覆盖统一消息与事件、模型网关与流式协议，以及工具发现、授权、执行和结果回传。电商退款样例使用合成数据验证调用链和副作用语义。

从[中文项目指南](docs/项目指南.md)开始。需要定位源码、测试或原始证据时，直接进入相应目录。

| 目录 | 内容 |
| --- | --- |
| [src](src/README.md) | 核心协议、启动支持、模型网关与工具执行 |
| [tests](tests/README.md) | 单元、契约、集成及架构测试 |
| [docs](docs/README.md) | 架构、ADR、需求追踪、评估和阶段交接 |
| [bench](bench/README.md) | P0 基准案例、数据契约及结果汇总 |
| [evidence](evidence/README.md) | 回归、联调、性能与故障实验原始记录 |
| [research-lab](research-lab/README.md) | P0 本地研究实验与证据复核脚本 |
| [applications](applications/README.md) | Commerce 与独立 Payment Sandbox |
| [contracts](contracts/README.md) | 服务 OpenAPI 契约 |

当前版本为 **Nexus Harness v0.1.0**。Nexus CLI 可保存并继续会话、显示工具执行、检查运行状态与离线重放诊断轨迹。 [总体架构](docs/architecture/NEXUS_HARNESS_V0_1_ARCHITECTURE.md) · [发布验收](docs/phase-reports/P1_6_FINAL_REPORT.md) · [变更记录](CHANGELOG.md)

## v0.1 快速开始

获取源代码后，在仓库根目录用 Python 3.12 执行：

```powershell
python -m venv .venv-foundation
.venv-foundation/Scripts/python.exe -m pip install -e ".[dev]"
.venv-foundation/Scripts/nexus.exe --config nexus.example.toml run "调查 ORD-1024" --json
.venv-foundation/Scripts/nexus.exe --config nexus.example.toml chat
.venv-foundation/Scripts/python.exe -m pytest
```

SQLite 在首次运行时初始化。默认使用离线演示模型且不需要密钥。使用真实模型时，将 [.env.example](.env.example) 中的必要变量设置到当前进程，再通过 `--provider anthropic` 或 `--provider chat` 显式选择。CLI 会报告实际 Provider 和 Model。

使用 `runs SESSION_ID` 查找运行，`status RUN_ID` 查看检查点，`export RUN_ID trace.jsonl` 导出轨迹，`replay trace.jsonl` 离线校验。配置优先级、价格预留和工件导出见 [CLI 指南](src/nexus/cli/README.md)。

## P2.1 Commerce

配置本地合成凭据后，可用 `docker compose --env-file .env.commerce-local -f compose.commerce.yml up -d --build` 启动 Commerce、支付沙箱及其独立 PostgreSQL 数据库。也可直接用 Java 21 和本地 PostgreSQL 跑同一套验收。Harness 通过 `--commerce-url http://127.0.0.1:18080` 使用已授权的只读 HTTP 工具。

[启动和测试](applications/commerce/README.md) · [阶段验收](docs/phase-reports/P2_1_FINAL_REPORT.md)

## P2.2 受控模拟退款

事务工具默认关闭。启用本地沙箱后，先创建方案，用独立入口人工审批，再登记已批准的 Intent。执行时 CLI 显式绑定可信 Intent ID，金额和支付幂等键由 Java 事务引擎决定。

[本地演示](applications/commerce/README.md) · [事务架构](docs/architecture/TRANSACTION_ENGINE_V0_1.md) · [阶段验收](docs/phase-reports/P2_2_FINAL_REPORT.md)

## P2.3 Commerce Agent

`nexus --commerce-url http://127.0.0.1:18080 commerce` 启动售后交互。Agent 调查订单并生成待审批方案。人工用独立命令批准，再通过 `/resume-case` 重新读取授权并继续。工单和退款状态由独立业务记录验证。

[启动与演示](applications/commerce/README.md) · [Agent 架构](docs/architecture/COMMERCE_AGENT_V0_1.md) · [阶段验收](docs/phase-reports/P2_3_FINAL_REPORT.md)

## P0 研究与实验

[阶段报告](docs/phase-reports/P0_FINAL_REPORT.md) · [逐项退出矩阵](docs/phase-reports/P0_EXIT_GATE_CHECKLIST.md) · [实验报告](docs/evaluation/BASELINE_EXPERIMENT_REPORT.md) · [证据索引](evidence/EVIDENCE_REGISTRY.csv)

### 运行 P0 实验

在此目录使用 Python 3.12。实验只访问新建的本地模拟数据库。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r research-lab/requirements.lock.txt
.venv/Scripts/python.exe research-lab/lab.py --output evidence/experiments/replay-p0
.venv/Scripts/python.exe research-lab/frameworks.py B2 --output evidence/experiments/replay-b2
.venv/Scripts/python.exe research-lab/frameworks.py B3 --temporal-binary <temporal-1.5.0-exe> --output evidence/experiments/replay-b3
.venv/Scripts/python.exe research-lab/boundary_probe.py --temporal-binary <temporal-1.5.0-exe> --output evidence/experiments/probes-replay
```

Temporal 另支持 --temporal-address 指向本地实验服务。省略二进制与地址会由 SDK 尝试下载固定版本开发服务。运行目录必须不存在；清理时仅移除你本次新建的 replay 目录。保留固定版本原始证据包。

### 查看和复核 P0 证据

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

## P1.2 Model Gateway

P1.2 支持 Anthropic Messages 和 OpenAI-compatible Chat Completions。先按 P1.1
步骤安装 `.[dev]`，依赖升级后重新执行安装。可从 Nexus 目录重放以下独立场景。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.model.smoke fake --output .venv-foundation/smoke-p1-2
.venv-foundation/Scripts/python.exe -m nexus.model.smoke anthropic --output .venv-foundation/smoke-p1-2
.venv-foundation/Scripts/python.exe -m nexus.model.smoke chat --output .venv-foundation/smoke-p1-2
.venv-foundation/Scripts/python.exe -m nexus.model.smoke interrupt --output .venv-foundation/smoke-p1-2
.venv-foundation/Scripts/python.exe -m nexus.model.smoke cancel --output .venv-foundation/smoke-p1-2
.venv-foundation/Scripts/python.exe -m nexus.model.benchmark --output .venv-foundation/bench-p1-2 --repetitions 15
```

需要真实联调时，从进程环境提供 .env.example 中描述的变量。Anthropic 与 Chat
按各自明确的配置优先级读取，不从文件加载秘密。基线 smoke 最多六次，每次输出上限
80 token、超时 15 秒、无自动重试。可选 followup 只重查多工具与结果回传，最多两次，
每次 192 token。直接使用已配置的模型，不替换供应商。工具声明和结果均为合成数据。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.model.smoke live --provider anthropic --output .venv-foundation/live-p1-2
```

[网关设计](docs/architecture/MODEL_GATEWAY_ARCHITECTURE.md) · [配置与兼容边界](docs/architecture/PROVIDER_ADAPTER_DESIGN.md) · [P1.2 阶段报告](docs/phase-reports/P1_2_FINAL_REPORT.md)

## P1.3 工具执行

安装 `.[dev]` 后，在 Nexus 根目录执行。故障输出目录必须是新的，防止覆盖 SQLite oracle。
真实联调对同一已配置模型最多发送四次合成请求，工具均为对本地 fixture 的只读操作。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.tools.runner --output .venv-foundation/p13-fake
.venv-foundation/Scripts/python.exe -m nexus.tools.runner --live --provider anthropic --output .venv-foundation/p13-live
.venv-foundation/Scripts/python.exe -m nexus.tools.experiments faults --output .venv-foundation/p13-faults
.venv-foundation/Scripts/python.exe -m nexus.tools.experiments benchmark --output .venv-foundation/p13-benchmark
```

[工具执行架构](docs/architecture/TOOL_EXECUTION_ARCHITECTURE.md) · [P1.3 阶段报告](docs/phase-reports/P1_3_FINAL_REPORT.md)

## P1.4 Agent Runtime

以下命令复用 `.[dev]` 开发环境。每次复现使用新输出目录。默认模型为离线 FakeModel，以下实验只写独立合成账本。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo commerce --output .venv-foundation/p14-commerce
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo replan --output .venv-foundation/p14-replan
.venv-foundation/Scripts/python.exe -m nexus.runtime.demo unknown --output .venv-foundation/p14-unknown
.venv-foundation/Scripts/python.exe -m nexus.runtime.experiments --output .venv-foundation/p14-experiments
```

使用已配置且获授权的真实模型时，将演示参数 `commerce` 换为 `live`。该演示只调查合成订单。需要嵌入 Runtime 的调用方可使用 `run`、`stream`、`cancel` 和 `get_status`。 [Runtime 源码目录](src/nexus/runtime/README.md) · [原始证据](evidence/p1-4/README.md)

## P1.5 持久化 CLI

```powershell
.venv-foundation/Scripts/python.exe -m nexus.cli --db .venv-foundation/nexus-local.sqlite3 run "查询 ORD-1024" --json
.venv-foundation/Scripts/python.exe -m nexus.cli --db .venv-foundation/nexus-local.sqlite3 sessions
.venv-foundation/Scripts/python.exe -m nexus.cli --db .venv-foundation/nexus-local.sqlite3 chat --session SESSION_ID
```

将 `SESSION_ID` 换成会话列表中的 ID。默认使用离线模型，SQLite 文件在多个进程之间保存已完成会话。每条新输入都会创建新 Run。使用 `runs`、`status` 和 `export` 检查历史运行。 [持久化架构](docs/architecture/SESSION_PERSISTENCE_ARCHITECTURE.md)
