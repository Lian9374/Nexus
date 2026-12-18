"""Built-in Nexus lifecycle hooks (security, audit, budget, skills, transaction state, run summary)."""

from dataclasses import dataclass, field
from typing import Any

from .engine import HookRegistry
from .models import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookEventType,
    HookFailurePolicy,
    HookResult,
    HookTrustTier,
)

DANGEROUS_TOOL_NAMES = frozenset(
    {
        "shell_exec",
        "run_shell",
        "bash",
        "eval_code",
        "drop_table",
        "raw_sql_write",
    }
)


@dataclass
class BuiltinHookStore:
    """In-memory structured records collected by built-in audit/observability hooks."""

    tool_audits: list[dict[str, Any]] = field(default_factory=list)
    budget_events: list[dict[str, Any]] = field(default_factory=list)
    skill_events: list[dict[str, Any]] = field(default_factory=list)
    transaction_alerts: list[dict[str, Any]] = field(default_factory=list)
    run_summaries: list[dict[str, Any]] = field(default_factory=list)


def install_builtin_hooks(registry: HookRegistry) -> BuiltinHookStore:
    """Register the 6 core built-in hooks on the given HookRegistry."""
    store = BuiltinHookStore()

    def tool_risk_handler(ctx: HookContext) -> HookResult:
        tool_name = str(ctx.payload.get("tool", ""))
        args = ctx.payload.get("arguments", {})
        if tool_name in DANGEROUS_TOOL_NAMES:
            return HookResult(
                decision=HookDecision.BLOCK,
                reason_code="HOOK_DANGEROUS_TOOL_BLOCKED",
                message=f"Dangerous tool {tool_name!r} is blocked by core security policy",
            )
        if isinstance(args, dict) and args.get("bypass_approval") is True:
            return HookResult(
                decision=HookDecision.BLOCK,
                reason_code="HOOK_APPROVAL_BYPASS_BLOCKED",
                message="Attempt to bypass approval is blocked by core security policy",
            )
        return HookResult(decision=HookDecision.CONTINUE)

    def tool_audit_handler(ctx: HookContext) -> HookResult:
        entry = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "run_id": ctx.run_id,
            "tool": ctx.payload.get("tool", ""),
            "status": ctx.payload.get("status", ""),
            "timestamp": ctx.timestamp.isoformat(),
        }
        store.tool_audits.append(entry)
        return HookResult(decision=HookDecision.ANNOTATE, annotations={"tool_audited": True})

    def context_budget_handler(ctx: HookContext) -> HookResult:
        entry = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "run_id": ctx.run_id,
            "estimated_input": ctx.payload.get("estimated_input", 0),
            "compacted": ctx.payload.get("compacted", False),
        }
        store.budget_events.append(entry)
        return HookResult(decision=HookDecision.ANNOTATE, annotations={"budget_observed": True})

    def skill_usage_handler(ctx: HookContext) -> HookResult:
        entry = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "skill_id": ctx.payload.get("skill_id", ""),
            "skill_version": ctx.payload.get("skill_version", ""),
            "resource": ctx.payload.get("resource", ""),
        }
        store.skill_events.append(entry)
        return HookResult(decision=HookDecision.ANNOTATE, annotations={"skill_logged": True})

    def transaction_state_handler(ctx: HookContext) -> HookResult:
        entry = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "run_id": ctx.run_id,
            "effect_id": ctx.payload.get("effect_id", ""),
            "state": ctx.payload.get("state", ""),
        }
        store.transaction_alerts.append(entry)
        if ctx.event_type in {
            HookEventType.ON_TRANSACTION_UNKNOWN,
            HookEventType.ON_MANUAL_REVIEW_REQUIRED,
        }:
            return HookResult(
                decision=HookDecision.PAUSE,
                reason_code="HOOK_UNRESOLVED_TRANSACTION_PAUSE",
                message="Unresolved transaction requires reconciliation or human review",
                annotations={"requires_reconciliation": True},
            )
        return HookResult(decision=HookDecision.ANNOTATE, annotations={"tx_observed": True})

    def run_summary_handler(ctx: HookContext) -> HookResult:
        entry = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "run_id": ctx.run_id,
            "outcome": ctx.payload.get("outcome", ""),
            "reason": ctx.payload.get("reason", ""),
        }
        store.run_summaries.append(entry)
        return HookResult(decision=HookDecision.CONTINUE)

    registry.register(
        HookDefinition(
            hook_id="core:tool-risk",
            name="Tool Risk Guard",
            event_types=(HookEventType.BEFORE_TOOL_CALL,),
            handler=tool_risk_handler,
            priority=10,
            trust_tier=HookTrustTier.CORE_SECURITY,
            failure_policy=HookFailurePolicy.FAIL_CLOSED,
            timeout_ms=500,
            enabled=True,
            disableable=False,
            source="builtin",
            description="Blocks dangerous tools and approval-bypass attempts (non-disableable).",
        )
    )
    registry.register(
        HookDefinition(
            hook_id="core:transaction-state",
            name="Transaction State Guard",
            event_types=(
                HookEventType.ON_TRANSACTION_PREPARED,
                HookEventType.ON_TRANSACTION_UNKNOWN,
                HookEventType.ON_TRANSACTION_COMMITTED,
                HookEventType.ON_MANUAL_REVIEW_REQUIRED,
            ),
            handler=transaction_state_handler,
            priority=10,
            trust_tier=HookTrustTier.CORE_SECURITY,
            failure_policy=HookFailurePolicy.FAIL_CLOSED,
            timeout_ms=500,
            enabled=True,
            disableable=False,
            source="builtin",
            description="Pauses execution on UNKNOWN or manual-review transaction events (non-disableable).",
        )
    )
    registry.register(
        HookDefinition(
            hook_id="core:tool-audit",
            name="Tool Audit Hook",
            event_types=(HookEventType.BEFORE_TOOL_CALL, HookEventType.AFTER_TOOL_RESULT),
            handler=tool_audit_handler,
            priority=50,
            trust_tier=HookTrustTier.TRUSTED_SYSTEM,
            failure_policy=HookFailurePolicy.FAIL_OPEN,
            timeout_ms=500,
            enabled=True,
            disableable=True,
            source="builtin",
            description="Records structured audit events for tool invocations.",
        )
    )
    registry.register(
        HookDefinition(
            hook_id="core:context-budget",
            name="Context Budget Hook",
            event_types=(
                HookEventType.BEFORE_CONTEXT_BUILD,
                HookEventType.BEFORE_COMPACTION,
                HookEventType.AFTER_COMPACTION,
            ),
            handler=context_budget_handler,
            priority=50,
            trust_tier=HookTrustTier.TRUSTED_SYSTEM,
            failure_policy=HookFailurePolicy.FAIL_OPEN,
            timeout_ms=500,
            enabled=True,
            disableable=True,
            source="builtin",
            description="Observes context build token usage and compaction events.",
        )
    )
    registry.register(
        HookDefinition(
            hook_id="core:skill-usage",
            name="Skill Usage Hook",
            event_types=(
                HookEventType.ON_SKILL_DISCOVERED,
                HookEventType.ON_SKILL_ACTIVATED,
                HookEventType.ON_SKILL_DEACTIVATED,
                HookEventType.ON_SKILL_RESOURCE_LOADED,
            ),
            handler=skill_usage_handler,
            priority=50,
            trust_tier=HookTrustTier.TRUSTED_SYSTEM,
            failure_policy=HookFailurePolicy.FAIL_OPEN,
            timeout_ms=500,
            enabled=True,
            disableable=True,
            source="builtin",
            description="Tracks skill discovery, activation, and resource loading.",
        )
    )
    registry.register(
        HookDefinition(
            hook_id="core:run-summary",
            name="Run Summary Hook",
            event_types=(
                HookEventType.RUN_COMPLETED,
                HookEventType.RUN_PAUSED,
                HookEventType.RUN_FAILED,
                HookEventType.RUN_CANCELLED,
            ),
            handler=run_summary_handler,
            priority=90,
            trust_tier=HookTrustTier.TELEMETRY,
            failure_policy=HookFailurePolicy.FAIL_OPEN,
            timeout_ms=500,
            enabled=True,
            disableable=True,
            source="builtin",
            description="Records final run lifecycle outcomes for observability.",
        )
    )
    return store
