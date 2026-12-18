# Nexus Hook Engine Architecture (P4.2)

## 1. Research Absorption (Reference → Problem → Nexus Design → Trade-off)

| Reference Mechanism | Evidence Source | Problem Solved | Nexus Implementation | Design Trade-offs |
|---|---|---|---|---|
| Claude Code Lifecycle Hooks | P0 `15_Hooks.md` (DOCUMENTED, `code.claude.com/docs/en/hooks`, 2026-12-15; internal CLI source UNKNOWN) | Deterministic pre/post tool checks, audit logging, and run stop controls without rewriting the Agent Loop | `HookRegistry` + `HookDispatcher` + `HookMiddleware` integrated into `ToolDispatcher` and `AgentRuntime` | Runs in-process Python callables with strict timeout & recursion bounds; arbitrary shell hooks remain disabled by default |
| Fail-closed vs Fail-open policies | P0 `15_Hooks.md` (`CC-15-T01`) | Security checks must block on timeout/error, while observability hooks must not break business execution | `HookFailurePolicy.FAIL_CLOSED` vs `HookFailurePolicy.FAIL_OPEN` per hook definition | Core security hooks (`core:tool-risk`, `core:transaction-state`) are `FAIL_CLOSED` and `disableable=False` |

## 2. Deterministic Priority & Decision Precedence

Hooks for an event execute in strict order:
`(trust_tier, priority, hook_id)` where `CORE_SECURITY (0) < TRUSTED_SYSTEM (10) < PROJECT (20) < USER (30) < TELEMETRY (40)`.

Decision precedence is monotonic:
`BLOCK > PAUSE > ADD_CONTEXT / ANNOTATE / CONTINUE`.

Once any hook returns `BLOCK`, no subsequent hook returning `CONTINUE` can override it.

## 3. Runtime Safety Guards

- **Payload Sanitization**: `sanitize_hook_payload()` redacts `api_key`, `token`, `secret`, `password`, `authorization`, `cookie`, and `credential` before passing `HookContext` to any hook.
- **Timeout & Cancellation**: Async hooks run under `asyncio.wait_for(..., timeout=timeout_ms / 1000.0)`; `asyncio.CancelledError` propagates cleanly.
- **Recursion / Re-entrancy Guard**: `ContextVar` depth counter (`MAX_HOOK_RECURSION_DEPTH = 3`) blocks infinite hook loops (`HOOK_RECURSION_LIMIT_EXCEEDED`).
- **Tool Protocol Integrity**: When `HookMiddleware.before()` blocks a tool call, it raises `ToolFault(..., ToolStatus.DENIED)`, so `ToolDispatcher` emits a structured `ToolResult(status=DENIED)` and preserves `ToolCall` / `ToolResult` pairing.
