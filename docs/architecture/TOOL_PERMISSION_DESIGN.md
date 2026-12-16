# 工具权限

```mermaid
flowchart TD
  A[Server Run binding] --> B{Actor tenant session run and cancellation match}
  B -->|no| D[DENY]
  B -->|yes| C{Allow/deny list, namespace, tenant, domain, role and effect}
  C -->|no| D
  C -->|yes| E{Approval required and missing}
  E -->|yes| P[APPROVAL_REQUIRED, no executor]
  E -->|no| F[ALLOW]
  F --> R[Recheck current grant immediately before execution]
```

Tool Discovery 提前过滤工具。Dispatcher 仍会独立验证当前绑定及权限，支持同一 Run 的规则更新和取消。Actor、租户、域、角色、审批和可执行副作用分类由注册策略及服务端上下文提供。参数可影响传给工具的数据，无法增加权限。写与未知副作用必须出现在显式授权范围内；默认只读。审批结果表示目前是否允许启动，完整审批工作流属于后续阶段。
