# Nexus Harness v1.0 — Development Milestone Overview

Nexus Harness v1.0 integrates P1 (Core Runtime), P2 (Commerce Agent), P3 (Transaction Engine v1.0), and P4 (Context/Memory, Skills/Hooks, MCP/Plugins, Multi-Agent Subagent Runtime) into one unified, transaction-aware Agent Harness.

## Architectural Convergence Audit

| Subsystem | Single Authority / Entry | Core Safety Boundary |
|---|---|---|
| Runtime & Tools | `AgentRuntime` + `ToolDispatcher` + `PermissionEngine` | Zero circular imports (`test_dependencies.py`); structured `ToolCall`/`ToolResult` pairing |
| Context & Memory | `ContextBuilder` + `ContextCompactor` + `SQLiteMemoryStore` | `CriticalStateProtector` preserves P0 transaction/UNKNOWN state across compaction; memories are `UNTRUSTED_DATA` |
| Skills & Hooks | `SkillRegistry`/`SkillActivationManager` + `HookRegistry`/`HookDispatcher` | 3-level Progressive Disclosure; skills never expand permissions; core security hooks (`FAIL_CLOSED`) non-disableable |
| MCP & Plugins | `MCPClientManager` + `MCPToolAdapter` + `PluginRegistry` | Audited tools only; no blind write retries; `TransactionAwareMCPBridge` shares `CanonicalBusinessIdentity`; untrusted executable plugins disabled without container sandbox |
| Multi-Agent | `AgentRegistry` + `DelegationManager` + `SharedBudgetManager` | Reuses `AgentRuntime`; isolated child context; atomic root budget; conflict detection without majority-vote overrides |
| Transactions | Java Spring Boot `TransactionCoordinator` + PostgreSQL Effect Ledger | Durable state machine, capability-aware recovery, cross-tool idempotency, distributed lease + fencing |

*Note: v1.0 is a development milestone and does not represent production certification, enterprise load testing, or full security audit.*
