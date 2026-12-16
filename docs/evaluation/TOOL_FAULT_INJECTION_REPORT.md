# Tool Fault Injection Report

八个独立 SQLite 数据库覆盖 T01–T07，其中 T06 拆为两项。每个场景先创建空数据库。支付类数据完全合成。进程在执行后用新连接查询权威账本，避免用运行日志单独推断副作用。

| 场景 | Executor 实际启动 | Oracle 写入 | 观察 |
|---|---:|---:|---|
| T01 执行前拒绝 | 0 | 0 | 权限拒绝，未触发实现 |
| T02 受控正常写入 | 1 | 1 | 已确认，ToolCall ID、Execution ID 与合成回执关联 |
| T03 外部写入后 HTTP 连接中断 | 1 | 1 | 受控 loopback 服务提交 SQLite 后断开连接，结果 UNKNOWN，未重试 |
| T04 并发只读 | 9 | 0 | 峰值 4，结果按原输入顺序返回，调度许可清零 |
| T05 取消后同步线程迟到 | 1 | 1 | 本地 CANCELLED，外部 UNKNOWN；线程继续运行并在结束后归还许可 |
| T06-A 写前日志异常 | 0 | 0 | Journal starting 失败，写操作停止 |
| T06-B 写后日志异常 | 1 | 1 | 完成记录无法写入，返回 UNKNOWN，保留此前记录并禁止重放 |
| T07 不同 Call ID 同一合成意图 | 2 | 2 | 两次写入串行执行；没有业务语义去重 |

```powershell
.venv-foundation/Scripts/python.exe -m nexus.tools.experiments faults --output .venv-foundation/p13-faults-new
```

[Oracle 及标准化结果](../../evidence/p1-3/faults/oracle-results.json) · [T03 独立数据库](../../evidence/p1-3/faults/T03.sqlite) · [T03 Journal](../../evidence/p1-3/faults/T03-journal.jsonl) · [T07 独立数据库](../../evidence/p1-3/faults/T07.sqlite)
