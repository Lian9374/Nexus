# 04 Message System
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 独立保存消息和财务意图 ID |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 公开 API 有 content block 级工具调用与结果关联，模型会话协议需独立版本化 |
| 入口／调用链 | 保留 call ID → 校验消息排序 → 编码供应商格式 → 保存原始可公开元数据（Nexus 草案，INFERRED） |
| 函数与数据结构 | Transcript.append(event)；Message / ToolUse / ToolResult（Nexus 草案） |
| 与整体交互／开源对应 | Agents SDK run_internal；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 未知 call ID、重复结果、错序流均结构化拒绝 |
| 设计模式、收益与代价 | 按接口隔离 Message / ToolUse / ToolResult，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 独立保存消息和财务意图 ID；P1 |
| 暂缓内容 | 不复制 Claude 私有会话格式 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-04-T01：未知 call ID、重复结果、错序流均结构化拒绝 |
| 待验证推断／未决 | CLI 内部序列化及历史迁移。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["保留 call ID"] --> S1["校验消息排序"] --> S2["编码供应商格式"] --> S3["保存原始可公开元数据"]
```

[CC-04 官方文档](https://platform.claude.com/docs/en/build-with-claude/streaming)
