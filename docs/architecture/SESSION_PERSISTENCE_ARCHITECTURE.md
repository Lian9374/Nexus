# P1.5 会话持久化、CLI 与观测

CLI 复用 P1.4 AgentRuntime。Python 自带的 SQLite 提供本地目录数据库，ADR-004 保留的产品级 PostgreSQL 候选继续由后续阶段验证。版本 1 通过事务初始化，旧版本未定义迁移路径之外的未知版本会拒绝打开。

```mermaid
flowchart TD
  CLI[CLI or REPL] --> Runtime[Existing AgentRuntime]
  Runtime --> Session[SessionStore]
  Runtime --> Events[EventSink]
  Runtime --> Dispatcher[Existing Dispatcher]
  Dispatcher --> Journal[Execution Journal and ArtifactWriter]
  Session --> SQLite[(Local SQLite)]
  Events --> SQLite
  Events --> CP[Checkpoint]
  CP --> SQLite
  Journal --> SQLite
  SQLite --> Inspector[Read-only status and JSONL export]
```

| 职责 | 实现 |
| --- | --- |
| 会话 | 租户和主体作用域，标题、归档、父会话引用、近期列表；会话快照与逐条消息分表 |
| 运行 | CLI 创建 Run 预约，同会话唯一活跃运行由事务加局部唯一索引约束；结束状态随终止事件提交 |
| 消息 | 重新加载后使用 P1.1 Session 和 Message 校验。版本、呼叫关联和次数保留在协议对象，助手消息附模型和请求引用 |
| 事件 | 沿用 EventEnvelope；Run 内顺序与时间检查；模型增量只写诊断字符数，最多 128 条一批 |
| 检查点 | 在创建、上下文、模型响应、完整消息、额度更新、未知操作和终止处跟同一事件事务提交，以 CHECKPOINT_CREATED 标记输出 |
| Journal | Dispatcher 在获得执行许可后持久化启动记录，持久化失败按既有执行语义处理 |
| Artifact | 使用既有结果归一化接口，以租户、会话和主体读取大结果引用 |
| 观测 | CLI 渲染实时文本与工具进度；status 提供检查点、UNKNOWN、用量和统计，export 输出 JSONL |

SQLite 以参数化语句、WAL、外键及同步提交保护本地数据。会话保存使用比较后写入，避免旧进程覆盖新消息。运行和对账状态只能由可信框架写入。JSONL 导出包含诊断字段，模型原始增量留在临时输出流。会话本身保存原始消息，数据库应放在用户本地目录。跨账号授权应由调用方的身份层提供。

## 延续与中断

已有终止 Run 不会被再次执行。重新启动 CLI 后选择原会话，下一条用户输入建立新的 Run 和新的只读授权。进程异常退出时，status 展示最后持久化的检查点和 Journal 中可能已发生的写入。该会话保留活跃标记，防止重复提交。P1.5 没有跨进程自动恢复、强制解锁、持续租约或可信业务对账。需要继续其它工作时可使用独立会话。

## Claude Code 设计映射

| 参考机制 | Nexus 实现 | 调整 |
| --- | --- | --- |
| 历史列表及继续会话 | CLI 的 sessions、chat --session 与 /resume | 复用同一会话的新 Run |
| REPL 与斜杠命令 | main.py 的 repl | 保留本地诊断与会话管理 |
| 流式文本和工具状态 | render.py、Runtime.stream | 文本显示与持久诊断分离 |
| 调试与会话回放 | status、export 与 Checkpoint | 人工查看历史，不执行旧工具 |

参考既有公开机制研究。 [Claude Code Session 研究](../research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/22_Session_Management.md) · [Runtime 接续](../phase-reports/P1_5_HANDOFF.md) · [持久化源码](../../src/nexus/persistence/sqlite.py)
