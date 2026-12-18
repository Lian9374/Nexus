"""Atomic Shared Budget Manager across Root Run and Parallel Subagents."""

import asyncio
from dataclasses import dataclass


class SharedBudgetExhaustedError(RuntimeError):
    """Raised when a subagent allocation cannot be satisfied from the root budget."""


@dataclass(frozen=True, slots=True)
class RootBudgetLimits:
    max_total_tokens: int = 40_000
    max_model_calls: int = 24
    max_tool_calls: int = 48
    max_child_tasks: int = 12
    max_execution_seconds: float = 120.0


@dataclass(frozen=True, slots=True)
class BudgetAllocation:
    allocation_id: str
    task_id: str
    reserved_tokens: int
    reserved_model_calls: int
    reserved_tool_calls: int


class SharedBudgetManager:
    """Atomically reserves, settles, and releases shared budget across parallel subagents."""

    def __init__(self, limits: RootBudgetLimits | None = None) -> None:
        self.limits = limits or RootBudgetLimits()
        self._lock = asyncio.Lock()
        self.reserved_tokens: int = 0
        self.consumed_tokens: int = 0
        self.reserved_model_calls: int = 0
        self.consumed_model_calls: int = 0
        self.reserved_tool_calls: int = 0
        self.consumed_tool_calls: int = 0
        self.child_tasks_created: int = 0
        self._active: dict[str, BudgetAllocation] = {}

    @property
    def remaining_tokens(self) -> int:
        return max(0, self.limits.max_total_tokens - self.consumed_tokens - self.reserved_tokens)

    @property
    def remaining_model_calls(self) -> int:
        return max(
            0, self.limits.max_model_calls - self.consumed_model_calls - self.reserved_model_calls
        )

    @property
    def remaining_tool_calls(self) -> int:
        return max(
            0, self.limits.max_tool_calls - self.consumed_tool_calls - self.reserved_tool_calls
        )

    async def reserve(
        self,
        task_id: str,
        *,
        tokens: int,
        model_calls: int,
        tool_calls: int,
    ) -> BudgetAllocation:
        """Atomically reserve budget for a child task; never lets parallel tasks oversubscribe."""
        async with self._lock:
            if self.child_tasks_created >= self.limits.max_child_tasks:
                raise SharedBudgetExhaustedError("Root max_child_tasks budget exhausted")
            if tokens > self.remaining_tokens:
                raise SharedBudgetExhaustedError(
                    f"Root token budget exhausted (requested={tokens}, remaining={self.remaining_tokens})"
                )
            if model_calls > self.remaining_model_calls:
                raise SharedBudgetExhaustedError(
                    f"Root model_calls budget exhausted (requested={model_calls}, remaining={self.remaining_model_calls})"
                )
            if tool_calls > self.remaining_tool_calls:
                raise SharedBudgetExhaustedError(
                    f"Root tool_calls budget exhausted (requested={tool_calls}, remaining={self.remaining_tool_calls})"
                )
            alloc = BudgetAllocation(
                allocation_id=f"alloc-{task_id}",
                task_id=task_id,
                reserved_tokens=tokens,
                reserved_model_calls=model_calls,
                reserved_tool_calls=tool_calls,
            )
            self.reserved_tokens += tokens
            self.reserved_model_calls += model_calls
            self.reserved_tool_calls += tool_calls
            self.child_tasks_created += 1
            self._active[task_id] = alloc
            return alloc

    async def settle(
        self,
        task_id: str,
        *,
        actual_tokens: int | None,
        actual_model_calls: int,
        actual_tool_calls: int,
    ) -> None:
        """Settle actual consumption and release unused reservation.

        Security invariant: unknown token usage (None) is treated conservatively as full
        reserved_tokens rather than 0!
        """
        async with self._lock:
            alloc = self._active.pop(task_id, None)
            if alloc is None:
                return
            self.reserved_tokens -= alloc.reserved_tokens
            self.reserved_model_calls -= alloc.reserved_model_calls
            self.reserved_tool_calls -= alloc.reserved_tool_calls

            charged_tokens = alloc.reserved_tokens if actual_tokens is None else max(0, actual_tokens)
            self.consumed_tokens += charged_tokens
            self.consumed_model_calls += max(0, actual_model_calls)
            self.consumed_tool_calls += max(0, actual_tool_calls)

    def snapshot(self) -> dict[str, int]:
        return {
            "max_total_tokens": self.limits.max_total_tokens,
            "consumed_tokens": self.consumed_tokens,
            "reserved_tokens": self.reserved_tokens,
            "remaining_tokens": self.remaining_tokens,
            "consumed_model_calls": self.consumed_model_calls,
            "remaining_model_calls": self.remaining_model_calls,
            "consumed_tool_calls": self.consumed_tool_calls,
            "remaining_tool_calls": self.remaining_tool_calls,
            "child_tasks_created": self.child_tasks_created,
            "max_child_tasks": self.limits.max_child_tasks,
        }
