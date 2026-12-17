# Nexus Harness v0.1 公共扩展契约

| 扩展点 | 当前入口 |
| --- | --- |
| ModelProvider | nexus.contracts.ModelProvider 的完整响应和流接口，使用 ModelRequest、ModelResponse 及 StreamEvent |
| ToolImplementation / Registry | nexus.tools.types.ToolImplementation，ToolRegistry 注册版本化 ToolDefinition 和 ExecutionPolicy |
| ToolDispatcher / Permission | 工具执行统一通过 Dispatcher；活动策略使用 PermissionEngine 和 RunGrant，P1.1 PermissionChecker 保留为接口契约 |
| ExecutionMiddleware | ToolHooks 可实现 before、around、after、error 与 cancelled，around 只调用 continuation 一次 |
| SessionStore / EventSink | nexus.contracts 的持久化接口，参考 SQLiteStore 和内存适配 |
| ContextBuilder / Contributor | 注入 ContextBuilder 或其扩展；v0.1 以 Builder 为贡献者接入点，额外事实应以不可信内容角色进入模型上下文 |
| CompletionVerifier / Runtime | nexus.runtime.policy.Verifier，AgentRuntime 的 run、stream、cancel 与 get_status。应用可注入 after_tools，在已持久记录的工具批次后按业务证据结束或暂停本轮 |

以下片段复用现有类型，适配器或工具函数由接入方实现。

```python
# A. 注册 ModelProvider 实例
provider_registry.register("vendor", adapter, {"local-alias": capabilities})

# B. 在把运行快照暴露给模型之前注册工具
from nexus.tools.builtins import definition
from nexus.tools.types import AsyncTool
registry.register(definition("lookup", "Read trusted data", {}), AsyncTool(lookup))

# C. 用现有 ToolDispatcher 组合中间件
from nexus.tools.dispatcher import ToolDispatcher
dispatcher = ToolDispatcher(registry, permissions, scheduler, journal,
                            middleware=(guard_hook,), events=events)

# D. 用应用组合根及可信身份发起任务
from nexus.bootstrap.local import AGENT, compose
from nexus.core.wire import RunContext
from nexus.runtime.policy import RunRequest
runtime = compose(store, gateway, live=False)
store.reserve(run_id, session_id, AGENT)
result = await runtime.run(RunRequest(
    RunContext(session_id=session_id, run_id=run_id), AGENT, user_text, actor
))

# E. 读取该主体可见的持久事件
lines = [event.model_dump_json() for event in store.for_run(run_id)]
```

store 需要预先创建符合身份和配置的会话；actor 必须来自可信认证层，审批和授权不能由文本赋予。调用者可用 Runtime.stream 订阅同一个 Run，而查询、导出或重放事件不需要启动模型和 Dispatcher。自定义验证器应由工具与业务证据判断成功。

[模型契约](../architecture/MODEL_PROVIDER_CONTRACT.md) · [HTTP 配置示例](../architecture/HTTP_TOOL_POLICY_EXAMPLE.md) · [Bootstrapping 源码](../../src/nexus/bootstrap/local.py)
