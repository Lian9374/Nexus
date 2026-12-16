# 本地持久化仓库

[项目首页](../../../README.md) · [总体架构](../../../docs/architecture/SESSION_PERSISTENCE_ARCHITECTURE.md)

[schema.py](schema.py) 定义事务迁移，[sqlite.py](sqlite.py) 为 SessionStore、EventSink、Execution Journal 及 ArtifactWriter 提供本地 SQLite 实现。应用先创建受作用域保护的 Session，再预约 Run。检查点伴随持久事件写入，可使用 CLI status 进行只读检查。
