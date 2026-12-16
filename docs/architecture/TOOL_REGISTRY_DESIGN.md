# Tool Registry 与发现

```mermaid
flowchart LR
  A[Trusted definition, policy and implementation] --> B[Validate namespace, version, schema and effect]
  B --> C[Register with generation ID]
  C --> D[Discover using the server run grant]
  D --> P[Immutable snapshot and model-facing definitions]
  P --> V[Verify generation, fingerprint and version before execution]
```

公共名遵循供应商允许的 1–64 位字母数字、下划线和连字符。自定义命名空间要求使用 `namespace__name`，公共名仍全局唯一。同名注册拒绝；显式替换必须更新版本且保留命名空间。注销、停用、重注册均经过版本与 generation 校验。HTTP adapter 的自有 effect 声明必须与注册定义一致。Run 内固定 snapshot 身份，旧模型调用遇到工具变化返回 TOOL_SNAPSHOT_STALE。查询停用工具返回结构化拒绝。给模型的描述和 Schema 不携带实现对象、凭据或内部权限明细。

示例为 `query_order`，版本 1，builtin namespace，read_only，synthetic-commerce 域，输入必须有字符串 order_id。运行时注册的实例见 [builtins.py](../../src/nexus/tools/builtins.py)。
