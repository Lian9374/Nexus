# 进展检测与重复调用

默认检测器记录工具名、规范参数、工具状态和结果内容的摘要。新成功证据可以重置无进展计数。提供相同内容的重复调用达到阈值会触发 LOOP_DETECTED，连续无新增证据会触发 NO_PROGRESS。该策略可通过 RuntimeDependencies 注入替换。

```mermaid
flowchart TD
  A[Tool batch feedback] --> B[Fingerprint results and arguments]
  B --> C{New successful evidence?}
  C -- Yes --> D[Reset stagnation]
  C -- No --> E[Increment stagnation]
  E --> F{Repeat or no-progress threshold?}
  F -- Yes --> G[Stop]
  F -- No --> H[Continue planning]
```

读取状态变化可能属于合法重复，因此摘要包括结果。检测器只处理可观测结果变化，不能识别跨工具业务语义等价。对照实验中移除检测器后仍有绝对模型轮次上限。 [消融实验](../evaluation/RUNTIME_FAULT_INJECTION_REPORT.md)
