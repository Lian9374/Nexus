# 08 Permission System
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 审批绑定金额、政策版本、权限版本和作用域 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 公开配置包含 allow、ask、deny 和权限模式 |
| 入口／调用链 | 识别主体、工具与资源 →评估配置 →若需审批则挂起 →执行前再验证（Nexus 草案，INFERRED） |
| 函数与数据结构 | Authorizer.evaluate(principal,effect,now)；Authority / ApprovalBinding（Nexus 草案） |
| 与整体交互／开源对应 | OpenHands LocalConversation 管线；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 过期、撤销、受限租户做确定性拒绝 |
| 设计模式、收益与代价 | 按接口隔离 Authority / ApprovalBinding，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 审批绑定金额、政策版本、权限版本和作用域；P1 |
| 暂缓内容 | 避免把用户同意提示当业务授权 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-08-T01：过期、撤销、受限租户做确定性拒绝 |
| 待验证推断／未决 | 权限规则内部表示。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["识别主体、工具与资源"] --> S1["评估配置"] --> S2["若需审批则挂起"] --> S3["执行前再验证"]
```

[CC-08 官方文档](https://code.claude.com/docs/en/permissions)
