# Nexus MCP Integration Architecture (P4.3)

## 1. Protocol & Research Baseline

- **MCP Protocol Version**: `2025-03-26` (also accepts `2024-11-05` during negotiation).
- **Wire Implementation**: Native JSON-RPC 2.0 MCP Client & Server over Python stdlib (`asyncio.create_subprocess_exec`, `ThreadingHTTPServer`) + `httpx 0.29.0` (the external `mcp` PyPI package was not installed in the offline `.venv-foundation` environment).
- **P0 Reference**: `docs/research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/16_MCP.md` (`DOCUMENTED`, `code.claude.com/docs/en/mcp`, 2026-12-15; internal CLI source `UNKNOWN`).

## 2. Architecture

```text
Agent Runtime
      ↓
ToolRegistry (namespaced: <server_ns>__<tool_name>)
      ↓
ToolDispatcher + PermissionEngine + HookMiddleware
      ↓
MCPToolAdapter  ──(MONEY_WRITE)──▶ TransactionAwareMCPBridge (Canonical Identity + Effect Ledger)
      ↓
MCPClientManager (initialize, capability negotiation, schema-digest pinning, tenant scoping)
      ↓
Transport Layer (StdioMCPTransport | StreamableHttpMCPTransport)
      ↓
Real External MCP Server (nexus-commerce-mcp | nexus-knowledge-mcp)
```

## 3. Security & Transaction Invariants

1. **Host-Expanding Capabilities Disabled**: `sampling`, `roots`, and `elicitation` are explicitly disabled by default (`sampling_enabled=False`, `roots_enabled=False`, `elicitation_enabled=False`).
2. **Audited Effect Classification**: External `readOnlyHint` annotations are informational only; execution requires explicit `audited_tool_effects` registration.
3. **No Blind Write Retry**: Side-effecting `tools/call` failures (timeout or transport drop) are NEVER blindly retried and return `EffectCertainty.UNKNOWN`.
4. **Cross-Tool Semantic Idempotency**: `TransactionAwareMCPBridge` resolves Native `execute_refund` and MCP `commerce__refund_return_line` to the same deterministic `CanonicalBusinessIdentity`, reusing existing `intent_id`, `effect_id`, and `idempotency_key`.
5. **Transport Guards**: `StdioMCPTransport` uses allowlisted executables without `shell=True` and minimal env forwarding; `StreamableHttpMCPTransport` enforces HTTPS, SSRF IP/hostname blocking, no unsafe redirects, and explicit `allow_test_loopback` for localhost tests.
