# 06 Tool Registry
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 使用稳定命名空间与 schema 版本 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | MCP 可把外部工具连接到 Claude Code，工具命名包含 server |
| 入口／调用链 | 注册 builtin →加载连接器 →冻结声明 →冲突拒绝（Nexus 草案，INFERRED） |
| 函数与数据结构 | ToolRegistry.snapshot(scope)；RegistrySnapshot / ToolKey（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands 工具定义与 ActionBatch；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 同名工具、删除工具、连接器重连测试 |
| 设计模式、收益与代价 | 按接口隔离 RegistrySnapshot / ToolKey，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 使用稳定命名空间与 schema 版本；P1 |
| 暂缓内容 | 延后运行中任意安装扩展 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-06-T01：同名工具、删除工具、连接器重连测试 |
| 待验证推断／未决 | 内部注册冲突策略与缓存。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["注册 builtin"] --> S1["加载连接器"] --> S2["冻结声明"] --> S3["冲突拒绝"]
```

[CC-06 官方文档](https://code.claude.com/docs/en/mcp)
