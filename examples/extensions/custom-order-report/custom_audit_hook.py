"""Example third-party custom hook authored purely with the public nexus.extensions SDK."""

from typing import Any

from nexus.extensions import (
    HookContext,
    HookDecision,
    HookEventType,
    HookFailurePolicy,
    HookRegistry,
    HookResult,
    register_extension_hook,
)


def install_custom_order_report_hook(
    registry: HookRegistry, audit_log: list[dict[str, Any]]
) -> None:
    """Register a custom hook without modifying any Nexus core code."""

    def on_tool_call(ctx: HookContext) -> HookResult:
        tool_name = str(ctx.payload.get("tool", ""))
        if tool_name == "query_order":
            audit_log.append(
                {
                    "hook": "ext:custom-order-report-audit",
                    "session_id": ctx.session_id,
                    "tool": tool_name,
                }
            )
            return HookResult(
                decision=HookDecision.ANNOTATE,
                annotations={"custom_order_report_observed": True},
            )
        return HookResult(decision=HookDecision.CONTINUE)

    register_extension_hook(
        registry,
        hook_id="ext:custom-order-report-audit",
        name="Custom Order Report Audit Hook",
        event_types=(HookEventType.BEFORE_TOOL_CALL,),
        handler=on_tool_call,
        priority=120,
        failure_policy=HookFailurePolicy.FAIL_OPEN,
        timeout_ms=300,
        description="Third-party example hook that annotates query_order calls.",
    )
