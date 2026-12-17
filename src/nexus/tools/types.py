"""Trusted execution configuration and implementation contracts."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from nexus.core.errors import ErrorCategory, ErrorInfo, RetryHint
from nexus.core.tools import EffectCertainty, ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue


class ToolFault(Exception):
    def __init__(
        self,
        code: str,
        status: ToolStatus = ToolStatus.FAILED,
        *,
        category: ErrorCategory = ErrorCategory.TOOL,
        retry: bool = False,
    ) -> None:
        self.status = status
        self.info = ErrorInfo(
            category=category, code=code, retry=RetryHint.POSSIBLE if retry else RetryHint.NEVER
        )
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    content: JsonValue = None
    certainty: EffectCertainty = EffectCertainty.NONE
    evidence_ref: str | None = None
    external_transaction_id: str | None = None


class ToolImplementation(Protocol):
    async def execute(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome: ...


@dataclass(frozen=True, slots=True)
class AsyncTool:
    function: Callable[[dict[str, JsonValue], ToolExecutionContext], Awaitable[ToolOutcome]]

    async def execute(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome:
        return await self.function(arguments, context)


@dataclass(frozen=True, slots=True)
class SyncTool:
    function: Callable[[dict[str, JsonValue], ToolExecutionContext], ToolOutcome]

    async def execute(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome:
        from asyncio import to_thread

        return await to_thread(self.function, arguments, context)


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    namespace: str = "builtin"
    queue_timeout: float = 2
    attempts: int = 1
    retry_delay: float = 0.015
    serial_read: bool = False
    role: str | None = None
    approval: bool = False
    domain: str | None = None
    tenants: frozenset[str] = field(default_factory=frozenset)
    trusted_intent_required: bool = False
