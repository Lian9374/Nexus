# Nexus 命令行与 REPL

[项目首页](../../../README.md) · [架构](../../../docs/architecture/SESSION_PERSISTENCE_ARCHITECTURE.md)

在项目根目录执行 `python -m nexus.cli`，或者编辑安装后使用 `nexus`。默认 FakeModel，无需配置凭据。只有主动指定 `--provider anthropic` 或 `--provider chat` 才读取真实模型配置。CLI 只装配受限的只读工具。

| 命令 | 用途 |
| --- | --- |
| run "查询 ORD-1024" --json | 非交互运行并输出一个 JSON 结果 |
| chat --session ID | 延续已有会话，Ctrl+C 取消当前执行 |
| sessions --json | 查看近期会话 |
| new --title TITLE | 创建命名会话 |
| rename ID TITLE / archive ID | 修改标题或归档 |
| history ID / runs ID | 读取消息或列出历史 Run |
| status RUN | 查看检查点、用量和 UNKNOWN 诊断 |
| export RUN path.jsonl | 导出有序事件到新文件 |

全局 `--config`、`--db`、`--provider` 与 `--model` 位于子命令前。默认使用 `~/.nexus/sessions.sqlite3`。REPL 可使用 /new、/sessions、/resume、/runs、/rename、/archive、/status、/calc、/help 和 /exit。

配置优先级从低到高为 Bootstrap 默认值、[TOML 配置](../../../nexus.example.toml)、进程环境变量和 CLI 显式参数。程序调用方还可通过 RunRequest 的预算覆盖收紧运行限额。

- `NEXUS_MODEL_PROVIDER`、`NEXUS_MODEL_ID`、`NEXUS_MODEL_BASE_URL` 配置模型。既有供应商环境变量仍可提供默认原生模型和认证。密钥仅来自进程环境。
- `NEXUS_MODEL_TIMEOUT_SECONDS`、`NEXUS_MAX_OUTPUT_TOKENS`、`NEXUS_BUDGET_MODEL_ROUNDS`、`NEXUS_BUDGET_TOOL_CALLS`、`NEXUS_BUDGET_TOKEN_LIMIT`、`NEXUS_BUDGET_AUTOMATIC_SECONDS` 和 `NEXUS_TOOL_CONCURRENCY` 控制执行。
- `NEXUS_COST_LIMIT_MICROUSD` 需要有来源的 TOML 版本化 Rates，否则拒绝模型请求。没有供应商价目时，真实账单为未知。
- `NEXUS_SESSION_DATABASE` 优先于旧的 `NEXUS_DB`。使用 `NEXUS_LOG_LEVEL` 控制工具进度输出，`NEXUS_TRACE_EXPORT` 为 export 提供缺省输出文件。
- 设置 `NEXUS_ARTIFACT_DIRECTORY` 后，使用 `artifact SESSION_ID REF` 导出拥有访问权的工件。Replay 只解析事件文件，不访问模型、工具或数据库。
