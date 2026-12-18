# P4.3 Handoff — MCP & Plugin System

## 1. Current Baseline

- Branch: `main` (pushed to `origin/main` after P4.2 commit).
- Verified baseline: `283 passed` Python tests, `0` ruff errors, `0` mypy errors (94 source files), `12 passed` Java tests.

## 2. Stable Extension Contracts Ready for P4.3

- **Context**: `ContextContributor` (`src/nexus/context/models.py`) — ready for MCP resource contributors and Plugin context contributors.
- **Skills**: `SkillRegistry`, `SkillActivationManager`, `SkillContextContributor` (`src/nexus/skills/`) — plugins can register namespaced external skills via `nexus.extensions.register_extension_skill`.
- **Hooks**: `HookRegistry`, `HookDispatcher`, `HookMiddleware` (`src/nexus/hooks/`) — plugins can register `HookTrustTier.USER` hooks via `nexus.extensions.register_extension_hook` without weakening core security hooks.
- **Tools**: `ToolRegistry`, `ToolDispatcher`, `PermissionEngine` (`src/nexus/tools/`) — MCP tool adapters in P4.3 should map remote tools into `ToolDefinition` with explicit `EffectClass` and `permission_ref`.

## 3. Deferred to P6

- Large-scale skill discovery recall/precision benchmarks, Prompt vs Skill ablations, hook latency microbenchmarks, and large-sample live LLM extension security evaluations (tracked in `docs/evaluation/DEFERRED_EXPERIMENTS.md`).
