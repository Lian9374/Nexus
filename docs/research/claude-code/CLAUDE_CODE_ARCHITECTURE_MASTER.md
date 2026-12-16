# Claude Code 架构研究
证据层级：公开文档为 DOCUMENTED；已锁定开源代码片段为 VERIFIED（仅对应自身实现）；基于产品文档和代码对照归纳的 Nexus 方案为 INFERRED。未获授权的 Claude Code 内部源码、路径、内部类与函数保持 UNKNOWN。本地 `claude --version` 返回 2.1.336。
```mermaid
sequenceDiagram
  participant U as User or CLI
  participant R as Runtime
  participant M as Model
  participant P as Tool permission
  participant T as Tool
  U->>R: prompt / session resume
  R->>M: context and tool declarations
  M-->>R: tool use or text
  R->>P: permission decision
  P->>T: allowed action
  T-->>R: correlated outcome
  R->>M: next turn
  R-->>U: response / stop
```
这是公开行为模型。工具消息按关联 ID 串接，项目指令、技能、会话和工具结果组装到上下文，压缩改变供模型读取的历史。子代理隔离上下文但权限仍须经运行策略。定时运行分本地会话内、外部宿主或云触发，需独立确认进程与身份生命周期。checkpoint 主要反映受支持的文件变更，资金交易需查询独立账本。
集成设计以 Nexus 对应模块接口、合同、测试和优先级为准。25 个模块文档提供独立的证据索引，Crosswalk 用 [映射矩阵](../../architecture/ARCHITECTURE_MAPPING_MATRIX.csv) 查找。25 架构分类是 Nexus 的分析模型。开源样本可查 [源码对照](../open-source-harness/OPEN_SOURCE_HARNESS_COMPARISON.md)。
[Claude Code 运行](https://code.claude.com/docs/en/how-claude-code-works) · [权限](https://code.claude.com/docs/en/permissions) · [Checkpoint](https://code.claude.com/docs/en/checkpointing) · [定时任务](https://code.claude.com/docs/en/scheduled-tasks)
