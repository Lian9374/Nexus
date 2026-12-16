# 工具结果

标准 ToolResult 保留 Call、Execution、Run、可选工具/版本、意图、外部交易和错误上下文。正常文本、结构化值、空值映射到 JSON 对象。出参按可信 Schema 验证，安全错误使用固定文本和错误码，结果传给模型时维持 tool 角色。工具输出一般为不可信数据，内容中的权限指令不改变服务端状态。

最大原始结果为 262,144 字节；内联默认 4,096 字节。大结果返回有效 JSON envelope，带 truncated、字节受限的 preview，以及在注入 ArtifactStore 时可用的 artifact_ref。ArtifactStore 按租户、会话和主体隔离且有容量。未部署存储或达到容量时明确返回空引用。解析后的供应商错误只返回状态/类别，认证头和异常堆栈不进入结果。
