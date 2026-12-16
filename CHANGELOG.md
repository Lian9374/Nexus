# Nexus Harness 变更记录

## v0.1.0

- 统一 CLI 和程序接入的本地 Bootstrap，支持缺省配置、TOML、进程环境和显式覆盖。真实供应商须显式配置，CLI 标出实际 Provider 和 Model。
- 集成统一消息协议、模型网关、工具执行、Agent Runtime、SQLite 历史与检查点、交互 CLI、检查器和 JSONL 导出。
- 修复已暂停的 UNKNOWN Run 允许同会话开始新 Run 的缺口。新预约检查历史执行 Journal 与检查点。
- 新增只读离线 Trace Replay、配置化工件导出和本地 wheel 验证。
- 建立 Commerce 接入指引及可复用的模型、工具、Middleware、Session 和事件扩展边界。

[阶段验收](docs/phase-reports/P1_6_FINAL_REPORT.md)
