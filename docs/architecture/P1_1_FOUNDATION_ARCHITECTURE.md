# P1.1 Harness Foundation

P0 保持 PARTIAL。本阶段根据 P1.1 授权使用 ADR-001、003、006 和 008 的候选方向，建立独立的 Python 3.12 协议层。指定 PRD、真实访谈、Claude Code 私有实现证据、真实模型和同等保护条件下的事务对照仍待补充。对基础协议没有关键冲突。Pydantic 用于入站校验和序列化，与 P0 实验锁文件使用同一版本。JSON 对象在验证后递归冻结，序列化恢复为常规 JSON。依赖倒置通过小型 Protocol，组合根按对象注入实现。

```mermaid
flowchart TB
    B[bootstrap 和本地适配器] --> C[配置]
    B --> P[contracts]
    B --> K[core]
    P --> K
    C --> K
    K --> M[消息、模型、工具和流]
    K --> S[Run、Session、事件和预算]
    K --> E[错误、JSON 和关联 ID]
```

```mermaid
sequenceDiagram
    participant A as 入口
    participant C as Settings
    participant B as Bootstrap
    participant S as SessionStore
    participant E as EventSink
    A->>C: 默认值、环境变量、显式覆盖
    C-->>A: 校验后的设置或安全错误
    A->>B: 注入设置及可选适配器
    B-->>A: RuntimeDependencies
    A->>S: 保存新会话快照
    A->>E: 发布有序运行事件
```

生产代码位于 `src/nexus`。Core 只依赖标准库和 Pydantic。Contracts 引用 Core 类型。Config 负责加载设置，Bootstrap 仅选择和组装适配器。内存存储提供进程内锁、追加历史与乐观快照比较。依赖接口还覆盖上下文、注册、权限、预算与完成验证。P1.3 可以把权限或事务策略包装在 ToolDispatcher 外层。同一 ModelProvider 和消息结构可继续使用。P1.1 Smoke 用人工构造的消息和只读模拟结果检查组合边界。

配置优先级为默认值 → `NEXUS_*` → 显式覆盖。环境和显式预算可逐字段合并。测试通过 `environ={}` 隔离运行环境。`NEXUS_ENVIRONMENT` 取 development 或 test。其余全局项为 LOG_LEVEL、MODEL_PROVIDER、MODEL_ID、MODEL_TIMEOUT_SECONDS、MAX_OUTPUT_TOKENS、RUNTIME_NAME。预算项前缀为 `NEXUS_BUDGET_`，支持 MODEL_ROUNDS、TOOL_CALLS、TOKEN_WARNING、TOKEN_LIMIT、AUTOMATIC_SECONDS、NO_PROGRESS_ROUNDS，默认值依次为 20、60、30000、60000、120、3。配置只包含供应商选择及运行参数。未来适配器应在本层外独立取得凭据。

[CC 对应矩阵](CC_TO_NEXUS_FOUNDATION_MAPPING.csv) · [阶段验收](../phase-reports/P1_1_FINAL_REPORT.md)
