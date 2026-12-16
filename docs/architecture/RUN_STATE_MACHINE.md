# Run 状态机和 Session

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> RUNNING
    RUNNING --> WAITING_FOR_MODEL
    RUNNING --> WAITING_FOR_TOOL
    RUNNING --> WAITING_FOR_APPROVAL
    RUNNING --> PAUSED
    WAITING_FOR_MODEL --> RUNNING
    WAITING_FOR_TOOL --> RUNNING
    WAITING_FOR_APPROVAL --> RUNNING
    WAITING_FOR_MODEL --> PAUSED
    WAITING_FOR_TOOL --> PAUSED
    WAITING_FOR_APPROVAL --> PAUSED
    PAUSED --> RUNNING
    RUNNING --> COMPLETED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

所有非终态允许 FAILED 或 CANCELLED。只有 RUNNING 可以进入 COMPLETED。终态禁止重新运行，重复取消返回原快照。状态变更记录原因和时间。审批等待与暂停不计入自动执行工作时间，RUNNING、等待模型和等待工具按经校验的运行时间计入。持久化恢复用 Run.from_json 读取原快照。失败后由后续调度创建新 Run 并保留 resumed_from_run_id。迟到外部结果可由未来独立对账处理，取消的 Run 保持终态。CompletionVerifier 由后续 Runtime 在语义完成前使用。

Session 按 tenant + session_id 获取，包含主体、创建/更新时间、版本、历史、Run 引用和元数据。内存适配器会拒绝失效快照覆盖及追加历史改写。Run 的生命周期与 Session 的历史持有期分开。
