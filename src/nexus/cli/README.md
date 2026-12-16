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

全局 `--db` 选项位于子命令前，默认使用 `~/.nexus/sessions.sqlite3`。REPL 可使用 /new、/sessions、/resume、/runs、/rename、/archive、/status、/help 和 /exit。
