# Nexus Hook Lifecycle Contract (v1.0)

## 1. Supported Lifecycle Events (`HookEventType`)

- **Session**: `SESSION_STARTED`, `SESSION_RESUMED`, `SESSION_ENDED`
- **Run**: `RUN_STARTED`, `RUN_COMPLETED`, `RUN_PAUSED`, `RUN_FAILED`, `RUN_CANCELLED`
- **Model**: `BEFORE_MODEL_CALL`, `AFTER_MODEL_RESPONSE`, `ON_MODEL_ERROR`
- **Tool**: `BEFORE_TOOL_CALL`, `AFTER_TOOL_RESULT`, `ON_TOOL_ERROR`, `ON_TOOL_BLOCKED`
- **Context**: `BEFORE_CONTEXT_BUILD`, `BEFORE_COMPACTION`, `AFTER_COMPACTION`
- **Skill**: `ON_SKILL_DISCOVERED`, `ON_SKILL_ACTIVATED`, `ON_SKILL_DEACTIVATED`, `ON_SKILL_RESOURCE_LOADED`
- **Transaction**: `ON_TRANSACTION_PREPARED`, `ON_TRANSACTION_UNKNOWN`, `ON_TRANSACTION_COMMITTED`, `ON_MANUAL_REVIEW_REQUIRED`

## 2. Hook Input & Output Contract

- **Input (`HookContext`)**: `event_type`, `session_id`, `run_id`, `tenant_id`, `actor_id`, sanitized `payload`, `timestamp`.
- **Output (`HookResult`)**: `decision` (`CONTINUE | BLOCK | PAUSE | ANNOTATE | ADD_CONTEXT`), `reason_code`, `message`, `annotations`, `added_context`.

## 3. Built-in Hooks

| Hook ID | Trust Tier | Failure Policy | Disableable | Purpose |
|---|---|---|---|---|
| `core:tool-risk` | `CORE_SECURITY` | `FAIL_CLOSED` | No | Blocks dangerous tools and `bypass_approval` flags |
| `core:transaction-state` | `CORE_SECURITY` | `FAIL_CLOSED` | No | Pauses on `UNKNOWN` / manual-review transaction events |
| `core:tool-audit` | `TRUSTED_SYSTEM` | `FAIL_OPEN` | Yes | Records structured tool invocation audit logs |
| `core:context-budget` | `TRUSTED_SYSTEM` | `FAIL_OPEN` | Yes | Observes context token usage and compaction |
| `core:skill-usage` | `TRUSTED_SYSTEM` | `FAIL_OPEN` | Yes | Tracks skill activations and resource loads |
| `core:run-summary` | `TELEMETRY` | `FAIL_OPEN` | Yes | Records final run lifecycle outcomes |

## 4. Non-Bypassable Security Boundaries

Hooks **cannot**:
1. Override a `PermissionEngine` denial (`DENIED` → `ALLOWED`).
2. Override a `BLOCK` decision from an earlier/higher-tier hook.
3. Disable or unregister a `disableable=False` core security hook.
4. Forge an independent Approval or clear an `UNKNOWN` transaction state.
