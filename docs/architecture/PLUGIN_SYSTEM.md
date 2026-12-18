# Nexus Plugin System Architecture (P4.3)

## 1. Research Baseline

- **P0 Reference**: `docs/research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/17_Plugins.md` (`DOCUMENTED`, `code.claude.com/docs/en/plugins/overview`, 2026-12-15; internal CLI source `UNKNOWN`).
- **Separation of Concerns**: `PluginRegistry` manages packaging, compatibility, permissions, and component lifecycle; `MCPClientManager` manages protocol communication.

## 2. Lifecycle & Atomic Rollback

```text
DISCOVERED -> VALIDATED -> INSTALLED -> ENABLED <-> DISABLED -> UNINSTALLED
                                 │
                                 └──(partial failure)──▶ FAILED (full rollback)
```

- **Install ≠ Enable**: `install()` parses and validates `plugin.yaml` without registering skills, hooks, or starting MCP servers.
- **Explicit Permission Approval**: `enable()` requires operator-approved permissions covering all `requested_permissions`.
- **Atomic Rollback**: If any component (skill registration or MCP connection) fails during `enable()`, all partial registrations and connections are cleanly rolled back.
- **Update Re-Verification**: `update()` blocks if the new version expands `requested_permissions` without explicit re-approval, and rolls back to the prior record on activation failure.
- **Transaction-Safe Uninstall**: `uninstall()` is blocked if unresolved `UNKNOWN` transaction effects are tied to the plugin's MCP servers.

## 3. Execution Isolation & Known Limits

- Declarative plugins (skills + approved MCP server configs) are enabled by default.
- Untrusted executable plugins (`executable: true`, `trust_level: untrusted`) are **blocked** unless a verified container sandbox (`container_sandbox_available=True`) is configured. Ordinary subprocesses are NOT claimed to be a full security sandbox.

## 4. P4.4 Subagent Readiness

`AgentCapabilityScope` (`src/nexus/plugins/models.py`) provides per-agent plugin, MCP server, tool, and skill scoping with strict `delegate_child()` intersection so subagents can never exceed parent privileges.
