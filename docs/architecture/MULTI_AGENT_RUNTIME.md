# Nexus Multi-Agent Runtime Architecture (P4.4)

## 1. Research Absorption

- **P0 Reference**: `docs/research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/18_Subagents.md` & `19_Multi-Agent_Coordination.md` (`DOCUMENTED`, `code.claude.com/docs/en/sub-agents` & `agent-teams`, 2026-12-15; internal CLI source `UNKNOWN`).
- **Pattern Chosen**: **Supervisor + Parallel Worker** (with optional read-only **Reviewer**). Single-level delegation by default (`max_depth=1`) to prevent unbounded recursive spawning.

## 2. Core Architecture

```text
Main Agent Runtime (Commerce Supervisor)
        │
        ▼
DelegationManager
├── AgentRegistry (5 built-in YAML agents; trusted shadowing blocked)
├── ContextIsolationPolicy (strips parent history/secrets; enforces tenant scope)
├── TaskGraph + SQLiteTaskStore (DAG cycle/depth/limit checks + persistence)
├── SharedBudgetManager (atomic asyncio.Lock reservation + conservative unknown usage)
├── SubagentRuntimeFactory (reuses Nexus AgentRuntime — NO second Agent Loop)
└── ResultAggregator (schema/evidence validation, conflict detection without voting)
        │
        ▼
Existing ToolDispatcher + PermissionEngine + HookMiddleware + Transaction Engine
```

## 3. Core Invariants

1. **Single Runtime Loop**: Every subagent executes Nexus's existing `AgentRuntime`, never a duplicate loop.
2. **Permission Attenuation**: Child capabilities are strictly intersected via `AgentCapabilityScope.delegate_child()`.
3. **True Parallel Execution**: Independent subagents execute concurrently under a bounded `asyncio.Semaphore`; one read-only failure does not cancel unrelated siblings.
4. **No Forged Authorization**: Subagent natural-language claims (`"customer has already approved"`) are flagged and ignored; all money writes route through the authoritative Transaction Engine.
