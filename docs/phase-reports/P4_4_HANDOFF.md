# P4.4 Handoff — Subagent Runtime & Multi-Agent Collaboration

## 1. Current Baseline

- Branch: `main` (P4.3 committed locally; push to `origin/main` tracked in commit summary).
- Verified baseline: `288 passed` Python tests, `0` ruff errors, `0` mypy errors (104 source files), `12 passed` Java tests.

## 2. Ready Interfaces for P4.4

- **Per-Agent Capability Scoping**: `AgentCapabilityScope` (`src/nexus/plugins/models.py`) with `delegate_child()` ensures subagents receive only explicitly intersected plugins, MCP servers, tools, and skills (never exceeding parent scope).
- **Unified Extension Registries**: `SkillRegistry` + `SkillActivationManager`, `HookRegistry` + `HookDispatcher`, `MCPClientManager` + `MCPToolAdapter`, and `PluginRegistry` are all cleanly decoupled from `AgentRuntime` and `ToolDispatcher` with zero circular imports.
- **Transaction Safety**: Both Native tools and `MONEY_WRITE` MCP tools enforce `CanonicalBusinessIdentity`, trusted `intent_ref`, and `EffectCertainty.UNKNOWN` preservation.

## 3. Deferred to P6

- Large-scale MCP server compatibility benchmarks, tool discovery latency tests, plugin load overhead tests, and concurrent MCP stress tests (tracked in `docs/evaluation/DEFERRED_EXPERIMENTS.md`).
