# 09 Sandbox
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 凭据只下发到特定 provider adapter |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 文档区分权限决策与 Bash 文件/网络隔离 |
| 入口／调用链 | 创建受限任务 →执行 →采集有限输出 →释放资源（Nexus 草案，INFERRED） |
| 函数与数据结构 | IsolationPolicy.forTool(context)；ExecutionProfile / OutputRef（Nexus 草案） |
| 与整体交互／开源对应 | Codex 工具所在运行时需另审；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 网络与文件访问合同由独立假服务验证 |
| 设计模式、收益与代价 | 按接口隔离 ExecutionProfile / OutputRef，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 凭据只下发到特定 provider adapter；P2 |
| 暂缓内容 | P1 省略 shell 及通用沙箱 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-09-T01：网络与文件访问合同由独立假服务验证 |
| 待验证推断／未决 | 目标 OS 支持与子进程细节。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["创建受限任务"] --> S1["执行"] --> S2["采集有限输出"] --> S3["释放资源"]
```

[CC-09 官方文档](https://code.claude.com/docs/en/sandboxing)
