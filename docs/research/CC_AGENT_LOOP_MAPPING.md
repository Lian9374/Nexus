# Claude Code Agent Loop 研究与 Nexus 映射

Claude Code 的公开指引描述了收集上下文、采取行动和验证结果的交替循环。工具响应会进入后续推理，使用者可以中断并调整任务。公开说明还描述了会话上下文与恢复入口。本文将公开行为作为架构参考，模型供应商内部的停止策略、压缩实现和权限判定细节没有经过独立验证。 [Claude Code 工作机制](https://code.claude.com/docs/en/how-claude-code-works)

| 公开机制 | Nexus P1.4 对应 | 验证 |
| --- | --- | --- |
| 收集上下文并动态迭代 | ContextBuilder 和 AgentRuntime 循环随最新 ToolResult 生成请求 | 电商任务 3 轮自主调用 |
| 行动与工具反馈 | Model Gateway 完整调用组装，Dispatcher 回复回传 | 参数错误和部分失败测试 |
| 验证目标完成 | General、Structured、领域证据验证器 | UNVERIFIED 与 VERIFIED 判定测试 |
| 中断以重新控制流程 | 按可信主体取消，先结束模型流，再由 Dispatcher 处理工具 | SSE 与多 Run 取消测试 |
| 会话和历史 | SessionStore、Run 对象与 ContextBuilder 完整旧组裁剪 | 会话隔离与历史保留测试 |
| 权限与扩展 | 模型看到的快照、执行权限、Middleware 分开处理 | 撤权与跨名称写入保护实验 |

Claude Code 文档把会话文件、权限和 Hooks 作为独立机制公开。Nexus 在现阶段以进程内 SessionStore 与可替换 Dispatcher 钩子提供接入边界。Claude Code 的命令执行、子代理、MCP 和上下文压缩不属于本阶段交付。 [Claude Code Hooks 参考](https://code.claude.com/docs/en/hooks) · [Nexus Runtime 架构](../architecture/AGENT_RUNTIME_ARCHITECTURE.md)
