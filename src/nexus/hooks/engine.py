"""Hook Registry with deterministic ordering and Hook Dispatcher with safety guards."""

import asyncio
import builtins
import fnmatch
import inspect
import re
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import replace
from time import perf_counter
from typing import Any

from .models import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookDispatchSummary,
    HookEventType,
    HookFailurePolicy,
    HookMetrics,
    HookPermissionDecision,
    HookResult,
    merge_permission_decisions,
    sanitize_hook_payload,
)

_HOOK_DEPTH: ContextVar[int] = ContextVar("nexus_hook_recursion_depth", default=0)
MAX_HOOK_RECURSION_DEPTH = 3


class HookSecurityError(PermissionError):
    """Raised when an operation violates core hook security invariants."""


class HookRegistry:
    """Stores and deterministically orders registered lifecycle hooks."""

    def __init__(self) -> None:
        self._hooks: dict[str, HookDefinition] = {}

    def register(self, hook: HookDefinition) -> HookDefinition:
        if not hook.hook_id or not hook.event_types:
            raise ValueError("Hook requires a non-empty hook_id and at least one event_type")
        if hook.timeout_ms < 10 or hook.timeout_ms > 30_000:
            raise ValueError("Hook timeout_ms must be between 10 and 30000")
        existing = self._hooks.get(hook.hook_id)
        if existing is not None and not existing.disableable:
            raise HookSecurityError(
                f"Core non-disableable hook cannot be overwritten: {hook.hook_id}"
            )
        self._hooks[hook.hook_id] = hook
        return hook

    def unregister(self, hook_id: str) -> bool:
        existing = self._hooks.get(hook_id)
        if existing is None:
            return False
        if not existing.disableable:
            raise HookSecurityError(f"Core security hook cannot be unregistered: {hook_id}")
        del self._hooks[hook_id]
        return True

    def enable(self, hook_id: str) -> HookDefinition:
        hook = self._hooks.get(hook_id)
        if hook is None:
            raise KeyError(f"Unknown hook: {hook_id}")
        updated = replace(hook, enabled=True)
        self._hooks[hook_id] = updated
        return updated

    def disable(self, hook_id: str) -> HookDefinition:
        hook = self._hooks.get(hook_id)
        if hook is None:
            raise KeyError(f"Unknown hook: {hook_id}")
        if not hook.disableable:
            raise HookSecurityError(f"Core security hook cannot be disabled: {hook_id}")
        updated = replace(hook, enabled=False)
        self._hooks[hook_id] = updated
        return updated

    def get(self, hook_id: str) -> HookDefinition | None:
        return self._hooks.get(hook_id)

    def inspect(self, hook_id: str) -> dict[str, Any]:
        hook = self._hooks.get(hook_id)
        if hook is None:
            raise KeyError(f"Unknown hook: {hook_id}")
        return hook.to_metadata_dict()

    def list(self, *, event_type: HookEventType | None = None) -> builtins.list[HookDefinition]:
        items = list(self._hooks.values())
        if event_type is not None:
            items = [h for h in items if event_type in h.event_types]
        items.sort(key=lambda h: (int(h.trust_tier), h.priority, h.hook_id))
        return items

    def for_event(self, event_type: HookEventType) -> tuple[HookDefinition, ...]:
        return tuple(h for h in self.list(event_type=event_type) if h.enabled)


class HookDispatcher:
    """Executes hooks in deterministic priority order with timeout, failure policy, and recursion guards."""

    def __init__(
        self,
        registry: HookRegistry,
        *,
        max_recursion_depth: int = MAX_HOOK_RECURSION_DEPTH,
    ) -> None:
        self.registry = registry
        self.max_recursion_depth = max_recursion_depth
        self.metrics = HookMetrics()

    async def dispatch(
        self,
        event_type: HookEventType,
        *,
        session_id: str = "",
        run_id: str = "",
        tenant_id: str = "",
        actor_id: str = "",
        payload: Mapping[str, Any] | None = None,
    ) -> HookDispatchSummary:
        self.metrics.total_dispatches += 1
        depth = _HOOK_DEPTH.get()
        if depth >= self.max_recursion_depth:
            self.metrics.reentrancy_blocks += 1
            self.metrics.blocks += 1
            return HookDispatchSummary(
                event_type=event_type,
                final_decision=HookDecision.BLOCK,
                blocking_hook_id="core:reentrancy-guard",
                reason_code="HOOK_RECURSION_LIMIT_EXCEEDED",
                message=f"Hook recursion depth exceeded ({depth} >= {self.max_recursion_depth})",
                errors=("HOOK_RECURSION_LIMIT_EXCEEDED",),
            )

        hooks = self.registry.for_event(event_type)
        if not hooks:
            return HookDispatchSummary(
                event_type=event_type,
                final_decision=HookDecision.CONTINUE,
            )

        sanitized = sanitize_hook_payload(payload or {})
        ctx = HookContext(
            event_type=event_type,
            session_id=session_id,
            run_id=run_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            payload=sanitized,
        )

        results: list[HookResult] = []
        annotations: dict[str, Any] = {}
        added_context: list[str] = []
        errors: list[str] = []

        final_decision = HookDecision.CONTINUE
        final_permission: HookPermissionDecision | None = None
        blocking_hook_id: str | None = None
        reason_code = ""
        message = ""

        token = _HOOK_DEPTH.set(depth + 1)
        try:
            for hook in hooks:
                if not self._matches(hook, ctx):
                    continue
                if hook.async_mode:
                    # Async hooks run in background for telemetry/audit and NEVER block or alter the action
                    asyncio.create_task(self._run_single(hook, ctx))
                    continue

                res, err = await self._run_single(hook, ctx)
                results.append(res)
                if err:
                    errors.append(err)
                if res.annotations:
                    annotations.update(res.annotations)
                if res.added_context:
                    added_context.append(res.added_context)

                # Strict PreToolUse permission priority: deny > defer > ask > allow
                if res.permission_decision is not None:
                    prev_perm = final_permission
                    final_permission = merge_permission_decisions(
                        final_permission, res.permission_decision
                    )
                    if final_permission is not prev_perm and final_permission in {
                        HookPermissionDecision.DENY,
                        HookPermissionDecision.DEFER,
                        HookPermissionDecision.ASK,
                    }:
                        blocking_hook_id = hook.hook_id
                        reason_code = res.reason_code or f"HOOK_PERMISSION_{final_permission.value.upper()}"
                        message = res.message or f"Permission {final_permission.value} by {hook.hook_id}"

                effective_decision = res.decision
                if res.permission_decision is HookPermissionDecision.DENY:
                    effective_decision = HookDecision.BLOCK
                elif res.permission_decision in {
                    HookPermissionDecision.DEFER,
                    HookPermissionDecision.ASK,
                } and effective_decision not in {HookDecision.BLOCK}:
                    effective_decision = HookDecision.PAUSE

                # Decision precedence: BLOCK > PAUSE > ADD_CONTEXT/ANNOTATE/CONTINUE
                # A later CONTINUE/ALLOW can NEVER override an earlier BLOCK/DENY!
                if effective_decision is HookDecision.BLOCK and final_decision is not HookDecision.BLOCK:
                    final_decision = HookDecision.BLOCK
                    blocking_hook_id = hook.hook_id
                    reason_code = res.reason_code or "HOOK_BLOCKED"
                    message = res.message or f"Blocked by hook {hook.hook_id}"
                    self.metrics.blocks += 1
                elif (
                    effective_decision is HookDecision.PAUSE
                    and final_decision not in {HookDecision.BLOCK, HookDecision.PAUSE}
                ):
                    final_decision = HookDecision.PAUSE
                    blocking_hook_id = hook.hook_id
                    reason_code = res.reason_code or "HOOK_PAUSED"
                    message = res.message or f"Paused by hook {hook.hook_id}"
                    self.metrics.pauses += 1
                elif (
                    effective_decision in {HookDecision.ADD_CONTEXT, HookDecision.ANNOTATE}
                    and final_decision is HookDecision.CONTINUE
                ):
                    final_decision = effective_decision
        finally:
            _HOOK_DEPTH.reset(token)

        return HookDispatchSummary(
            event_type=event_type,
            final_decision=final_decision,
            permission_decision=final_permission,
            blocking_hook_id=blocking_hook_id,
            reason_code=reason_code,
            message=message,
            results=tuple(results),
            annotations=annotations,
            added_context=tuple(added_context),
            errors=tuple(errors),
        )

    @staticmethod
    def _matches(hook: HookDefinition, ctx: HookContext) -> bool:
        if not hook.matcher or hook.matcher == "*":
            return True
        candidates = [
            str(ctx.payload.get("tool_name", "")),
            str(ctx.payload.get("tool", "")),
            str(ctx.payload.get("target", "")),
            str(ctx.payload.get("skill_name", "")),
            ctx.event_type.value,
        ]
        pattern = hook.matcher
        for item in candidates:
            if not item:
                continue
            if item == pattern or fnmatch.fnmatch(item, pattern):
                return True
            try:
                if re.fullmatch(pattern, item):
                    return True
            except re.error:
                pass
        return False

    async def _run_single(
        self, hook: HookDefinition, ctx: HookContext
    ) -> tuple[HookResult, str | None]:
        self.metrics.total_executions += 1
        start = perf_counter()
        timeout_sec = hook.timeout_ms / 1000.0
        try:
            maybe = hook.handler(ctx)
            if inspect.isawaitable(maybe):
                raw = await asyncio.wait_for(maybe, timeout=timeout_sec)
            else:
                raw = maybe
            elapsed_ms = (perf_counter() - start) * 1000.0
            return (
                HookResult(
                    decision=raw.decision,
                    permission_decision=raw.permission_decision,
                    reason_code=raw.reason_code,
                    message=raw.message,
                    annotations=dict(raw.annotations),
                    added_context=raw.added_context,
                    updated_input=dict(raw.updated_input) if raw.updated_input is not None else None,
                    hook_id=hook.hook_id,
                    duration_ms=elapsed_ms,
                ),
                None,
            )
        except TimeoutError:
            self.metrics.timeouts += 1
            elapsed_ms = (perf_counter() - start) * 1000.0
            err = f"{hook.hook_id}:timeout"
            if hook.failure_policy is HookFailurePolicy.FAIL_CLOSED:
                self.metrics.fail_closed_blocks += 1
                return (
                    HookResult(
                        decision=HookDecision.BLOCK,
                        reason_code="HOOK_TIMEOUT_FAIL_CLOSED",
                        message=f"Fail-closed hook timed out: {hook.hook_id}",
                        hook_id=hook.hook_id,
                        duration_ms=elapsed_ms,
                    ),
                    err,
                )
            return (
                HookResult(
                    decision=HookDecision.CONTINUE,
                    reason_code="HOOK_TIMEOUT_FAIL_OPEN",
                    message=f"Fail-open hook timed out: {hook.hook_id}",
                    hook_id=hook.hook_id,
                    duration_ms=elapsed_ms,
                ),
                err,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.metrics.errors += 1
            elapsed_ms = (perf_counter() - start) * 1000.0
            err = f"{hook.hook_id}:{type(exc).__name__}"
            if hook.failure_policy is HookFailurePolicy.FAIL_CLOSED:
                self.metrics.fail_closed_blocks += 1
                return (
                    HookResult(
                        decision=HookDecision.BLOCK,
                        reason_code="HOOK_ERROR_FAIL_CLOSED",
                        message=f"Fail-closed hook failed: {hook.hook_id}",
                        hook_id=hook.hook_id,
                        duration_ms=elapsed_ms,
                    ),
                    err,
                )
            return (
                HookResult(
                    decision=HookDecision.CONTINUE,
                    reason_code="HOOK_ERROR_FAIL_OPEN",
                    message=f"Fail-open hook failed: {hook.hook_id}",
                    hook_id=hook.hook_id,
                    duration_ms=elapsed_ms,
                ),
                err,
            )
