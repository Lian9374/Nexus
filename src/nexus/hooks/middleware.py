"""ToolDispatcher Middleware bridge for HookDispatcher.

Blocked tool calls raise ToolFault(..., ToolStatus.DENIED) so ToolDispatcher produces
a structured ToolResult, keeping the ToolCall/ToolResult protocol intact.
"""

from nexus.core.errors import ErrorCategory
from nexus.core.tools import EffectCertainty, ToolStatus
from nexus.core.wire import JsonValue
from nexus.tools.middleware import ExecutionFrame, ToolHooks
from nexus.tools.types import ToolFault, ToolOutcome

from .engine import HookDispatcher
from .models import HookEventType


class HookMiddleware(ToolHooks):
    """Connects HookDispatcher into ToolDispatcher's ordered middleware chain."""

    def __init__(self, dispatcher: HookDispatcher) -> None:
        self.dispatcher = dispatcher

    async def before(self, frame: ExecutionFrame) -> dict[str, JsonValue] | None:
        summary = await self.dispatcher.dispatch(
            HookEventType.BEFORE_TOOL_CALL,
            session_id=frame.context.run.session_id,
            run_id=frame.context.run.run_id,
            tenant_id=frame.context.tenant_ref,
            actor_id=frame.context.actor_ref,
            payload={
                "tool": frame.tool,
                "version": frame.version,
                "execution_id": frame.execution_id,
                "arguments": dict(frame.arguments),
            },
        )
        if summary.blocked:
            await self.dispatcher.dispatch(
                HookEventType.ON_TOOL_BLOCKED,
                session_id=frame.context.run.session_id,
                run_id=frame.context.run.run_id,
                tenant_id=frame.context.tenant_ref,
                actor_id=frame.context.actor_ref,
                payload={
                    "tool": frame.tool,
                    "blocking_hook_id": summary.blocking_hook_id or "",
                    "reason_code": summary.reason_code,
                    "message": summary.message,
                },
            )
            raise ToolFault(
                summary.reason_code or "HOOK_BLOCKED",
                ToolStatus.DENIED,
                category=ErrorCategory.PERMISSION,
            )
        return None

    async def after(self, frame: ExecutionFrame, outcome: ToolOutcome) -> None:
        await self.dispatcher.dispatch(
            HookEventType.AFTER_TOOL_RESULT,
            session_id=frame.context.run.session_id,
            run_id=frame.context.run.run_id,
            tenant_id=frame.context.tenant_ref,
            actor_id=frame.context.actor_ref,
            payload={
                "tool": frame.tool,
                "execution_id": frame.execution_id,
                "certainty": outcome.certainty.value,
                "status": "UNKNOWN" if outcome.certainty is EffectCertainty.UNKNOWN else "OK",
            },
        )
        if outcome.certainty is EffectCertainty.UNKNOWN:
            effect_id = (
                str(outcome.content.get("effect_id", ""))
                if isinstance(outcome.content, dict)
                else ""
            )
            await self.dispatcher.dispatch(
                HookEventType.ON_TRANSACTION_UNKNOWN,
                session_id=frame.context.run.session_id,
                run_id=frame.context.run.run_id,
                tenant_id=frame.context.tenant_ref,
                actor_id=frame.context.actor_ref,
                payload={
                    "tool": frame.tool,
                    "effect_id": effect_id,
                    "state": "UNKNOWN",
                },
            )

    async def error(self, frame: ExecutionFrame, code: str) -> None:
        await self.dispatcher.dispatch(
            HookEventType.ON_TOOL_ERROR,
            session_id=frame.context.run.session_id,
            run_id=frame.context.run.run_id,
            tenant_id=frame.context.tenant_ref,
            actor_id=frame.context.actor_ref,
            payload={
                "tool": frame.tool,
                "execution_id": frame.execution_id,
                "error_code": code,
            },
        )
