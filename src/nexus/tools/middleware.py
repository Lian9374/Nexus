"""Ordered execution hooks and an exactly-once continuation per attempt."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from nexus.core.tools import ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue

from .types import ToolFault, ToolOutcome

type NextTool = Callable[[], Awaitable[ToolOutcome]]


@dataclass(frozen=True, slots=True)
class ExecutionFrame:
    tool: str
    version: str
    execution_id: str
    arguments: dict[str, JsonValue]
    context: ToolExecutionContext


class Middleware(Protocol):
    async def before(self, frame: ExecutionFrame) -> dict[str, JsonValue] | None: ...
    async def around(self, frame: ExecutionFrame, next_tool: NextTool) -> ToolOutcome: ...
    async def after(self, frame: ExecutionFrame, outcome: ToolOutcome) -> None: ...
    async def error(self, frame: ExecutionFrame, code: str) -> None: ...
    async def cancelled(self, frame: ExecutionFrame) -> None: ...


class ToolHooks:
    async def before(self, frame: ExecutionFrame) -> dict[str, JsonValue] | None:
        return None

    async def around(self, frame: ExecutionFrame, next_tool: NextTool) -> ToolOutcome:
        return await next_tool()

    async def after(self, frame: ExecutionFrame, outcome: ToolOutcome) -> None:
        return None

    async def error(self, frame: ExecutionFrame, code: str) -> None:
        return None

    async def cancelled(self, frame: ExecutionFrame) -> None:
        return None


async def call_chain(
    hooks: tuple[Middleware, ...],
    frame: ExecutionFrame,
    invoke: NextTool,
) -> ToolOutcome:
    async def chain(index: int) -> ToolOutcome:
        if index == len(hooks):
            return await invoke()
        owner = asyncio.current_task()
        entered = False
        open_scope = True
        observed: ToolOutcome | None = None

        async def next_tool() -> ToolOutcome:
            nonlocal entered, observed
            if entered or not open_scope or asyncio.current_task() is not owner:
                raise ToolFault("TOOL_MIDDLEWARE_REENTRY", ToolStatus.DENIED)
            entered = True
            observed = await chain(index + 1)
            return observed

        try:
            returned = await hooks[index].around(frame, next_tool)
            if observed is None or returned is not observed:
                raise ToolFault("TOOL_MIDDLEWARE_SHORT_CIRCUIT", ToolStatus.DENIED)
            return observed
        finally:
            open_scope = False

    return await chain(0)
