# 上下文构建和轮次裁剪

每轮将版本化系统提示、Session 历史及当前可见工具组装成 P1.2 ModelRequest。工具视图从固定快照取定义，并与当前 Registry 和权限再次求交，不会把后来注册的新工具悄悄接入同一 Run。模型声明不授予执行权限。

```mermaid
flowchart TD
  P[Versioned prompt] --> C[Context Builder]
  S[Session history] --> C
  A[Current permissions plus run snapshot] --> C
  C --> B{Within message and token budgets?}
  B -- Yes --> M[ModelRequest and trace summary]
  B -- No --> D[Drop oldest complete prior run]
  D --> B
  B -- No droppable history --> X[Stop with context limit]
```

裁剪仅删除已经结清的旧 Run 消息组。当前任务及有未结清工具调用的旧组完整保留。Token 为序列化 UTF-8 字节的保守代理，另加固定结构开销，受配置窗口与供应商声明的较小值限制。大型工具内容沿用 P1.3 的引用和截断能力。 [消息协议](MESSAGE_PROTOCOL.md)
