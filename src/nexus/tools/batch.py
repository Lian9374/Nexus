"""Bounded batch submission with ordered results and write barriers."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from nexus.core.tools import (
    EffectCertainty,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)

from .dispatcher import ToolDispatcher
from .types import ToolFault


@dataclass(frozen=True, slots=True)
class BatchResult:
    results: tuple[ToolResult, ...]
    status: str


async def dispatch_batch(
    dispatcher: ToolDispatcher,
    calls: Sequence[tuple[ToolCall, ToolExecutionContext]],
    *,
    parallel: bool = True,
    width: int = 16,
) -> BatchResult:
    if not 1 <= width <= 64 or len(calls) > 256:
        raise ToolFault("TOOL_BATCH_LIMIT", ToolStatus.DENIED)
    results: list[ToolResult] = []
    group: list[tuple[ToolCall, ToolExecutionContext]] = []

    async def flush() -> None:
        if group:
            results.extend(
                await asyncio.gather(*(dispatcher.dispatch(call, ctx) for call, ctx in group))
            )
            group.clear()

    for call, ctx in calls:
        try:
            is_read = dispatcher.registry.get(call.name).definition.effect is EffectClass.READ_ONLY
        except ToolFault:
            is_read = False
        if parallel and is_read:
            group.append((call, ctx))
            if len(group) == width:
                await flush()
        else:
            await flush()
            results.append(await dispatcher.dispatch(call, ctx))
    await flush()
    states = {row.status for row in results}
    if any(row.certainty is EffectCertainty.UNKNOWN for row in results):
        status = "unknown"
    elif len(states) > 1:
        status = "partial"
    elif states:
        status = next(iter(states)).value
    else:
        status = "empty"
    return BatchResult(tuple(results), status)
