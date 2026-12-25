"""Enterprise-safe Speculative Execution: Prompt Suggestion, CoW Overlay, Promote & Discard.

Strictly enforces read-only & isolated Copy-on-Write boundaries:
- READ_ONLY investigations are allowed in background speculative tasks.
- Draft outputs stay inside an isolated CopyOnWriteOverlay until explicitly promoted.
- Production writes (refunds, stock mutations, deletions, deployments) are ALWAYS blocked.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from time import perf_counter
from typing import Any
from uuid import uuid4

from nexus.core.tools import EffectClass


class SpeculativeSecurityError(PermissionError):
    """Raised when speculative execution attempts a forbidden write or unsafe side-effect tool."""


class SpeculativeStatus(StrEnum):
    RUNNING = "RUNNING"
    READY = "READY"
    PROMOTED = "PROMOTED"
    DISCARDED = "DISCARDED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class PromptSuggestion:
    """Predicted likely next read-only user request (advisory only; never auto-commits)."""

    suggestion_id: str
    predicted_prompt: str
    rationale: str
    target_order_id: str | None = None
    allowed_tools: tuple[str, ...] = ("query_order", "query_inventory", "query_sagas")
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class PromptSuggestionEngine:
    """Lightweight deterministic next-turn predictor for enterprise commerce investigations."""

    def predict(self, last_prompt: str, last_summary: str) -> PromptSuggestion | None:
        combined = f"{last_prompt} {last_summary}"
        if "ORD-1024" in combined and "库存" not in last_prompt and "stock" not in last_prompt.lower():
            return PromptSuggestion(
                suggestion_id="sug-" + uuid4().hex[:8],
                predicted_prompt="核查 ORD-1024 换货目标库存 SKU-HEADPHONES-WHITE 与在途 Saga 状态",
                rationale="上一轮查了 ORD-1024，用户下一步大概率会核查替换库存与换货提案",
                target_order_id="ORD-1024",
            )
        if "ORD-2048" in combined and "Saga" not in last_prompt:
            return PromptSuggestion(
                suggestion_id="sug-" + uuid4().hex[:8],
                predicted_prompt="核查 ORD-2048 关联的待审批提案、退款安全边界与 Saga 账本",
                rationale="上一轮查了 ORD-2048，用户下一步大概率会复核取消提案与退款安全",
                target_order_id="ORD-2048",
            )
        return None


class CopyOnWriteOverlay:
    """Isolated draft overlay ensuring speculative work never pollutes main workspace state."""

    def __init__(self, base_version: int = 0) -> None:
        self.base_version = base_version
        self._drafts: dict[str, Any] = {}
        self._cleared = False

    def write(self, key: str, value: Any) -> None:
        if self._cleared:
            raise RuntimeError("Cannot write to a discarded CopyOnWriteOverlay")
        self._drafts[key] = value

    def read(self, key: str, default: Any = None) -> Any:
        return self._drafts.get(key, default)

    def snapshot(self) -> dict[str, Any]:
        return dict(self._drafts)

    def clear(self) -> None:
        self._drafts.clear()
        self._cleared = True

    def merge_into(self, target: dict[str, Any], *, current_version: int) -> bool:
        """Promote overlay into main workspace only if base_version still matches (no conflict)."""
        if self._cleared or current_version != self.base_version:
            return False
        target.update(self._drafts)
        return True


class SpeculativePolicy:
    """Tool boundary gate for speculative execution."""

    FORBIDDEN_PREFIXES = ("delete_", "drop_", "deploy_", "execute_refund", "approve_", "draft_")

    @classmethod
    def assert_tool_allowed(cls, tool_name: str, effect: EffectClass) -> None:
        if effect is not EffectClass.READ_ONLY:
            raise SpeculativeSecurityError(
                f"Speculative execution forbids non-READ_ONLY tool '{tool_name}' ({effect.value})"
            )
        lowered = tool_name.lower()
        if any(lowered.startswith(prefix) for prefix in cls.FORBIDDEN_PREFIXES):
            raise SpeculativeSecurityError(
                f"Speculative execution forbids high-risk tool '{tool_name}'"
            )


@dataclass
class SpeculativeMetrics:
    started_count: int = 0
    promoted_count: int = 0
    discarded_count: int = 0
    useful_completions: int = 0
    total_time_saved_ms: float = 0.0
    wasted_tokens: int = 0
    total_discard_latency_ms: float = 0.0

    @property
    def acceptance_rate(self) -> float:
        decided = self.promoted_count + self.discarded_count
        return round(self.promoted_count / decided, 4) if decided > 0 else 0.0

    @property
    def useful_completion_rate(self) -> float:
        return (
            round(self.useful_completions / self.promoted_count, 4)
            if self.promoted_count > 0
            else 0.0
        )

    @property
    def avg_discard_latency_ms(self) -> float:
        return (
            round(self.total_discard_latency_ms / self.discarded_count, 3)
            if self.discarded_count > 0
            else 0.0
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "started_count": self.started_count,
            "promoted_count": self.promoted_count,
            "discarded_count": self.discarded_count,
            "acceptance_rate": self.acceptance_rate,
            "useful_completion_rate": self.useful_completion_rate,
            "total_time_saved_ms": round(self.total_time_saved_ms, 2),
            "wasted_tokens": self.wasted_tokens,
            "avg_discard_latency_ms": self.avg_discard_latency_ms,
        }


@dataclass
class SpeculativeHandle:
    session_id: str
    suggestion: PromptSuggestion
    overlay: CopyOnWriteOverlay
    started_at: float
    ttl_seconds: float
    budget_tokens: int
    status: SpeculativeStatus = SpeculativeStatus.RUNNING
    task: asyncio.Task[dict[str, Any]] | None = None
    result: dict[str, Any] | None = None
    tokens_spent: int = 0
    elapsed_ms: float = 0.0
    error: str | None = None


SpeculativeWorkFn = Callable[[CopyOnWriteOverlay], Awaitable[tuple[dict[str, Any], int]]]


class SpeculativeExecutor:
    """Manages bounded background speculative tasks with Promote / Discard lifecycle & metrics."""

    def __init__(self, *, max_concurrent: int = 2) -> None:
        self._sem = asyncio.Semaphore(max(1, max_concurrent))
        self._active: dict[str, SpeculativeHandle] = {}
        self.metrics = SpeculativeMetrics()

    async def start(
        self,
        session_id: str,
        suggestion: PromptSuggestion,
        work_fn: SpeculativeWorkFn,
        *,
        base_version: int = 0,
        budget_tokens: int = 2000,
        ttl_seconds: float = 60.0,
    ) -> SpeculativeHandle:
        # Discard any prior speculative job for this session before starting a new one
        if session_id in self._active:
            await self.discard(session_id)

        overlay = CopyOnWriteOverlay(base_version=base_version)
        handle = SpeculativeHandle(
            session_id=session_id,
            suggestion=suggestion,
            overlay=overlay,
            started_at=perf_counter(),
            ttl_seconds=ttl_seconds,
            budget_tokens=budget_tokens,
        )
        self.metrics.started_count += 1

        async def _runner() -> dict[str, Any]:
            async with self._sem:
                t0 = perf_counter()
                try:
                    data, tokens = await work_fn(overlay)
                    handle.tokens_spent = max(0, tokens)
                    handle.elapsed_ms = (perf_counter() - t0) * 1000.0
                    if handle.tokens_spent > handle.budget_tokens:
                        handle.status = SpeculativeStatus.FAILED
                        handle.error = "SPECULATIVE_BUDGET_EXCEEDED"
                        overlay.clear()
                        return {}
                    handle.result = data
                    handle.status = SpeculativeStatus.READY
                    return data
                except asyncio.CancelledError:
                    handle.status = SpeculativeStatus.DISCARDED
                    overlay.clear()
                    raise
                except Exception as exc:  # noqa: BLE001
                    handle.status = SpeculativeStatus.FAILED
                    handle.error = str(exc)
                    overlay.clear()
                    return {}

        handle.task = asyncio.create_task(_runner())
        self._active[session_id] = handle
        return handle

    async def promote(
        self,
        session_id: str,
        target_workspace: dict[str, Any],
        *,
        current_version: int = 0,
        accept_check: Callable[[PromptSuggestion], bool] | None = None,
    ) -> dict[str, Any] | None:
        """Promote ready speculative work if accepted, fresh, and version-conflict-free."""
        handle = self._active.get(session_id)
        if handle is None:
            return None
        if accept_check is not None and not accept_check(handle.suggestion):
            await self.discard(session_id)
            return None

        age = perf_counter() - handle.started_at
        if age > handle.ttl_seconds:
            await self.discard(session_id)
            return None

        if handle.task is not None and not handle.task.done():
            with suppress(asyncio.CancelledError, Exception):
                await handle.task

        if handle.status is not SpeculativeStatus.READY or handle.result is None:
            await self.discard(session_id)
            return None

        merged = handle.overlay.merge_into(target_workspace, current_version=current_version)
        if not merged:
            await self.discard(session_id)
            return None

        handle.status = SpeculativeStatus.PROMOTED
        self._active.pop(session_id, None)
        self.metrics.promoted_count += 1
        self.metrics.useful_completions += 1
        self.metrics.total_time_saved_ms += handle.elapsed_ms
        return handle.result

    async def discard(self, session_id: str) -> bool:
        """Immediately cancel background speculative task and clean up CopyOnWriteOverlay."""
        t0 = perf_counter()
        handle = self._active.pop(session_id, None)
        if handle is None:
            return False
        if handle.task is not None and not handle.task.done():
            handle.task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await handle.task
        handle.overlay.clear()
        handle.status = SpeculativeStatus.DISCARDED
        self.metrics.discarded_count += 1
        self.metrics.wasted_tokens += handle.tokens_spent
        self.metrics.total_discard_latency_ms += (perf_counter() - t0) * 1000.0
        return True
