# Nexus Extension Developer Guide (P4.2)

Developers can author custom Skills and Lifecycle Hooks outside Nexus core using `nexus.extensions`.

## 1. Authoring a Custom Skill

Create a directory with `SKILL.md`, optional `nexus.skill.yaml`, and optional `references/` or `assets/` (see `examples/extensions/custom-order-report/`):

```python
from pathlib import Path
from nexus.extensions import validate_skill_package, register_extension_skill

report = validate_skill_package(Path("examples/extensions/custom-order-report"))
assert report.valid
register_extension_skill(skill_registry, Path("examples/extensions/custom-order-report"), enable=True)
```

## 2. Authoring a Custom Hook

```python
from nexus.extensions import (
    HookContext,
    HookDecision,
    HookEventType,
    HookFailurePolicy,
    HookResult,
    register_extension_hook,
)

def my_audit_hook(ctx: HookContext) -> HookResult:
    return HookResult(decision=HookDecision.ANNOTATE, annotations={"audited_by": "my-ext"})

register_extension_hook(
    hook_registry,
    hook_id="ext:my-audit",
    name="My Audit Hook",
    event_types=(HookEventType.BEFORE_TOOL_CALL,),
    handler=my_audit_hook,
    failure_policy=HookFailurePolicy.FAIL_OPEN,
)
```

All external hooks are registered at `HookTrustTier.USER` and remain operator-disableable.

## 3. CLI Inspection & Management

- `/skills` — list discovered skills and status.
- `/skill inspect <name>` — inspect metadata, digest, required tools, and resources.
- `/skill use <name>` — activate a skill for the current session.
- `/skill disable <name>` — disable a skill and deactivate it in the current session.
- `/skill reload` — reload skill definitions without mutating pinned active runs.
- `/hooks` — list registered hooks, trust tier, and failure policy.
- `/hook inspect|enable|disable <hook_id>` — manage disableable hooks (core security hooks are protected).
- `/extensions` — combined overview of skills, hooks, and runtime metrics.
