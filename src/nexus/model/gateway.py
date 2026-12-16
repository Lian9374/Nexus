"""Explicit model routing and cancellation-safe orchestration."""

import asyncio
import math
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic

from nexus.contracts import ModelProvider
from nexus.core.budget import BudgetLimit, BudgetUsage, assess_budget
from nexus.core.messages import FinishReason
from nexus.core.model import ModelRequest, ModelResponse, TokenUsage, ToolChoice
from nexus.core.stream import (
    MessageStart,
    StreamAssembler,
    StreamError,
    StreamEvent,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallStart,
    UsageUpdate,
)

from .errors import GatewayError
from .telemetry import Attempt, Observer, current_attempt, observation
from .transport import DEFAULT_LIMITS, Limits


class Support(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Capabilities:
    protocol: str
    streaming: Support = Support.UNKNOWN
    tools: Support = Support.UNKNOWN
    parallel_tools: Support = Support.UNKNOWN
    structured_output: Support = Support.UNKNOWN
    context_window: int | None = None
    max_output_tokens: int | None = None
    prompt_cache: Support = Support.UNKNOWN
    usage: Support = Support.UNKNOWN
    evidence: str = "configuration"

    def __post_init__(self) -> None:
        if not self.protocol or any(
            value is not None and value < 1
            for value in (self.context_window, self.max_output_tokens)
        ):
            raise GatewayError("INVALID_MODEL_CAPABILITIES", stage="configuration")


@dataclass(frozen=True, slots=True)
class Route:
    provider_id: str
    provider: ModelProvider
    capabilities: Capabilities


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, ModelProvider] = {}
        self._models: dict[str, tuple[str, Capabilities]] = {}

    def register(
        self, provider_id: str, provider: ModelProvider, models: dict[str, Capabilities]
    ) -> None:
        if provider_id in self._providers or self._models.keys() & models.keys():
            raise GatewayError("DUPLICATE_PROVIDER_OR_MODEL", stage="configuration")
        if not provider_id or not models or any(not name for name in models):
            raise GatewayError("INVALID_PROVIDER_CONFIGURATION", stage="configuration")
        self._providers[provider_id] = provider
        self._models.update(
            (name, (provider_id, capabilities)) for name, capabilities in models.items()
        )

    def provider(self, provider_id: str) -> ModelProvider:
        try:
            return self._providers[provider_id]
        except KeyError:
            raise GatewayError("UNKNOWN_PROVIDER", stage="configuration") from None

    def model(self, alias: str) -> Route:
        try:
            provider, capabilities = self._models[alias]
        except KeyError:
            raise GatewayError("UNKNOWN_MODEL", stage="configuration") from None
        return Route(provider, self.provider(provider), capabilities)


@dataclass(frozen=True, slots=True)
class ModelRouter:
    registry: ProviderRegistry

    def route(
        self,
        request: ModelRequest,
        *,
        streaming: bool,
        required: tuple[str, ...] = (),
    ) -> Route:
        route = self.registry.model(request.model_id)
        caps = route.capabilities
        checks = dict(
            streaming=caps.streaming,
            tools=caps.tools,
            parallel_tools=caps.parallel_tools,
            structured_output=caps.structured_output,
            prompt_cache=caps.prompt_cache,
            usage=caps.usage,
        )
        needs = set(required)
        if streaming:
            needs.add("streaming")
        if request.tools and request.tool_choice is not ToolChoice.NONE:
            needs.add("tools")
        if any(checks.get(name) is not Support.SUPPORTED for name in needs):
            raise GatewayError("UNSUPPORTED_CAPABILITY", stage="configuration")
        if caps.max_output_tokens and request.max_output_tokens > caps.max_output_tokens:
            raise GatewayError("MODEL_OUTPUT_LIMIT", stage="configuration")
        return route


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    attempts: int = 2
    initial: float = 0.2
    maximum: float = 3
    jitter: float = 0.2

    def __post_init__(self) -> None:
        if (
            self.attempts < 1
            or any(
                not math.isfinite(v) or v < 0
                for v in (
                    self.initial,
                    self.maximum,
                    self.jitter,
                )
            )
            or self.initial > self.maximum
            or self.jitter > 1
        ):
            raise ValueError("Invalid retry policy")

    def delay(self, number: int, retry_after: float | None) -> float:
        base: float = min(self.maximum, self.initial * 2 ** min(number - 1, 30))
        return max(
            retry_after or 0,
            min(self.maximum, base * (1 + random.uniform(-self.jitter, self.jitter))),
        )


@asynccontextmanager
async def close_stream[T](iterator: AsyncIterator[T]) -> AsyncIterator[AsyncIterator[T]]:
    try:
        yield iterator
    finally:
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()


class ModelBudget:
    """Per-run preflight and attempt accounting for serial callers."""

    def __init__(self, limit: BudgetLimit, *, prior: BudgetUsage | None = None) -> None:
        self.limit = limit
        self.usage = prior or BudgetUsage()
        self.attempts = 0
        self._run_id: str | None = None

    def deadline(self, request: ModelRequest) -> float:
        available = max(0.0, self.limit.automatic_seconds - self.usage.automatic_seconds)
        return monotonic() + min(request.timeout_seconds, available)

    def preflight(self, request: ModelRequest) -> None:
        if self._run_id is None:
            self._run_id = request.context.run_id
        if self._run_id != request.context.run_id:
            raise GatewayError("MODEL_BUDGET_RUN_MISMATCH", stage="configuration")
        status = assess_budget(self.limit, self.usage)
        if (
            status.exhausted
            or status.tokens_left is None
            or request.max_output_tokens > status.tokens_left
        ):
            raise GatewayError("MODEL_BUDGET_EXHAUSTED", stage="budget")
        self.attempts += 1

    def record(self, usage: TokenUsage | None, *, seconds: float) -> None:
        self.usage = self.usage.record_model_usage(usage or TokenUsage()).evolve(
            automatic_seconds=self.usage.automatic_seconds + seconds
        )


@dataclass
class _StreamResult:
    provider_request_id: str | None = None
    raw_reason: str | None = None


DEFAULT_RETRY_POLICY = RetryPolicy()


class ModelGateway:
    def __init__(
        self,
        router: ModelRouter,
        *,
        limits: Limits = DEFAULT_LIMITS,
        retries: RetryPolicy = DEFAULT_RETRY_POLICY,
        observer: Observer | None = None,
    ) -> None:
        self.router = router
        self.limits = limits
        self.retries = retries
        self.observer = observer
        self._semaphore = asyncio.Semaphore(limits.connections)
        self.active = 0
        self.telemetry_failures = 0

    def capabilities(self, model_id: str) -> Capabilities:
        return self.router.registry.model(model_id).capabilities

    def _record(
        self,
        request: ModelRequest,
        route: Route,
        number: int,
        started: float,
        *,
        event: str,
        outcome: str,
        queue: float = 0,
        stats: Attempt | None = None,
        failure: GatewayError | None = None,
        usage: TokenUsage | None = None,
        reason: FinishReason | None = None,
    ) -> None:
        if self.observer is None:
            return
        if stats and failure:
            stats.http_status = stats.http_status or failure.status
            stats.provider_request_id = stats.provider_request_id or failure.provider_request_id
            failure.provider_request_id = stats.provider_request_id
        item = observation(
            request,
            route.provider_id,
            number,
            started,
            event=event,
            outcome=outcome,
            queue=queue,
            active=self.active,
            error=failure.info.code if failure else None,
            usage=usage,
            stats=stats,
            reason=reason.value if reason else None,
        )
        try:
            self.observer(item)
        except Exception:
            self.telemetry_failures += 1

    @staticmethod
    async def _until[T](wait: Awaitable[T], deadline: float, stage: str) -> T:
        async with asyncio.timeout(max(0, deadline - monotonic())):
            try:
                return await wait
            except TimeoutError:
                raise GatewayError("PROVIDER_TIMEOUT", stage=stage, retryable=True) from None

    async def _wait_retry(
        self, request: ModelRequest, route: Route, number: int, deadline: float, error: GatewayError
    ) -> bool:
        if error.emitted or error.info.retry.value != "possible" or number >= self.retries.attempts:
            return False
        delay = self.retries.delay(number, error.retry_after)
        if monotonic() + delay >= deadline:
            return False
        self._record(
            request, route, number, monotonic(), event="retry", outcome="scheduled", failure=error
        )
        await asyncio.sleep(delay)
        return True

    @asynccontextmanager
    async def _slot(self, deadline: float) -> AsyncIterator[float]:
        start = monotonic()
        try:
            await self._until(self._semaphore.acquire(), deadline, "queue")
        except TimeoutError:
            raise GatewayError("REQUEST_DEADLINE", stage="deadline") from None
        self.active += 1
        try:
            yield monotonic() - start
        finally:
            self.active -= 1
            self._semaphore.release()

    @staticmethod
    def _validate_response(request: ModelRequest, result: ModelResponse) -> None:
        message = result.message
        if (
            result.model_id != request.model_id
            or message.run_id != request.context.run_id
            or message.session_id != request.context.session_id
            or message.sequence <= request.messages[-1].sequence
        ):
            raise GatewayError("MODEL_RESPONSE_CORRELATION")
        allowed = {tool.name for tool in request.tools}
        if any(call.name not in allowed for call in message.tool_calls) or (
            request.tool_choice is ToolChoice.NONE and message.tool_calls
        ):
            raise GatewayError("UNDECLARED_MODEL_TOOL")
        if request.tool_choice is ToolChoice.REQUIRED and result.finish_reason is FinishReason.STOP:
            raise GatewayError("REQUIRED_MODEL_TOOL_MISSING")

    async def complete(
        self, request: ModelRequest, *, budget: ModelBudget | None = None
    ) -> ModelResponse:
        route = self.router.route(request, streaming=False)
        started = monotonic()
        deadline = budget.deadline(request) if budget else started + request.timeout_seconds
        queue = 0.0
        error = None
        result = None
        outcome = "failed"
        number = 0
        try:
            async with self._slot(deadline) as queue:
                for number in range(1, self.retries.attempts + 1):
                    if budget:
                        budget.preflight(request)
                    attempt_start = monotonic()
                    stats = Attempt()
                    token = current_attempt.set(stats)
                    error = None
                    try:
                        try:
                            result = await self._until(
                                route.provider.complete(request), deadline, "deadline"
                            )
                        except TimeoutError:
                            raise GatewayError("REQUEST_DEADLINE", stage="deadline") from None
                        self._validate_response(request, result)
                        stats.provider_request_id = (
                            result.provider_request_id or stats.provider_request_id
                        )
                        outcome = _outcome(result.finish_reason)
                        return result.evolve(duration_seconds=monotonic() - started)
                    except GatewayError as caught:
                        error = caught
                    except asyncio.CancelledError:
                        outcome = "cancelled"
                        raise
                    finally:
                        current_attempt.reset(token)
                        if budget:
                            budget.record(
                                result.usage if result else error.usage if error else None,
                                seconds=monotonic() - attempt_start,
                            )
                        self._record(
                            request,
                            route,
                            number,
                            attempt_start,
                            event="attempt",
                            outcome=outcome,
                            stats=stats,
                            failure=error,
                            usage=result.usage
                            if result is not None
                            else (error.usage if error else None),
                            reason=result.finish_reason if result else None,
                        )
                    if not await self._wait_retry(request, route, number, deadline, error):
                        raise error
        except GatewayError as caught:
            error = caught
            raise
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            self._record(
                request,
                route,
                number,
                started,
                event="logical",
                outcome=outcome,
                queue=queue,
                failure=error,
                usage=result.usage if result else None,
            )
        raise AssertionError("Retry budget must contain an attempt")

    async def stream(
        self,
        request: ModelRequest,
        *,
        budget: ModelBudget | None = None,
        _result: _StreamResult | None = None,
    ) -> AsyncIterator[StreamEvent]:
        route = self.router.route(request, streaming=True)
        started = monotonic()
        deadline = budget.deadline(request) if budget else started + request.timeout_seconds
        queue = 0.0
        error = None
        outcome = "failed"
        known = TokenUsage()
        number = 0
        try:
            async with self._slot(deadline) as queue:
                for number in range(1, self.retries.attempts + 1):
                    if budget:
                        budget.preflight(request)
                    stats = Attempt()
                    attempt_start = monotonic()
                    assembler = StreamAssembler(max_argument_chars=self.limits.argument_chars)
                    prefix: list[StreamEvent] = []
                    terminal: StreamEvent | None = None
                    published = False
                    error = None
                    reason = None
                    try:
                        async with close_stream(route.provider.stream(request)) as events:
                            while True:
                                try:
                                    event = await self._next(events, deadline, attempt_start, stats)
                                except StopAsyncIteration:
                                    break
                                if event.request_id != request.request_id:
                                    raise GatewayError("STREAM_REQUEST_MISMATCH")
                                if terminal:
                                    raise GatewayError("STREAM_EVENT_AFTER_TERMINAL")
                                if (
                                    isinstance(event.payload, MessageStart)
                                    and event.payload.context != request.context
                                ):
                                    raise GatewayError("STREAM_CONTEXT_MISMATCH")
                                message = assembler.push(event)
                                known = assembler.usage
                                if isinstance(event.payload, StreamError):
                                    raise GatewayError(event.payload.error.code, stage="stream")
                                if message is not None:
                                    assert message.finish_reason is not None
                                    reason = message.finish_reason
                                    self._validate_response(
                                        request,
                                        ModelResponse(
                                            message=message,
                                            finish_reason=reason,
                                            usage=known,
                                            model_id=request.model_id,
                                            duration_seconds=0,
                                        ),
                                    )
                                    terminal = event
                                elif not published and isinstance(
                                    event.payload, (UsageUpdate, MessageStart)
                                ):
                                    if len(prefix) >= 128:
                                        raise GatewayError("STREAM_PREFIX_LIMIT")
                                    prefix.append(event)
                                else:
                                    published = True
                                    pause = monotonic()
                                    for buffered in prefix:
                                        yield buffered
                                    prefix.clear()
                                    yield event
                                    stats.consumer_pause += monotonic() - pause
                            if terminal is None:
                                raise GatewayError(
                                    "STREAM_INTERRUPTED", stage="stream", retryable=True
                                )
                        outcome = _outcome(reason)
                    except GatewayError as caught:
                        error = caught
                    except (ValueError, TypeError):
                        error = GatewayError("INVALID_NORMALIZED_STREAM")
                    except (asyncio.CancelledError, GeneratorExit):
                        outcome = "cancelled"
                        raise
                    finally:
                        if error:
                            error.emitted = published
                            if known != TokenUsage():
                                error.usage = known
                            outcome = "interrupted" if published else "failed"
                        if budget:
                            budget.record(
                                error.usage if error else known, seconds=monotonic() - attempt_start
                            )
                        self._record(
                            request,
                            route,
                            number,
                            attempt_start,
                            event="attempt",
                            outcome=outcome,
                            stats=stats,
                            failure=error,
                            usage=error.usage if error else known,
                            reason=reason,
                        )
                    if error:
                        if await self._wait_retry(request, route, number, deadline, error):
                            known = TokenUsage()
                            continue
                        raise error
                    for buffered in prefix:
                        yield buffered
                    assert terminal is not None
                    if _result is not None:
                        _result.provider_request_id = stats.provider_request_id
                        _result.raw_reason = stats.raw_reason
                    yield terminal
                    return
        except GatewayError as caught:
            error = caught
            raise
        except (asyncio.CancelledError, GeneratorExit):
            outcome = "cancelled"
            raise
        finally:
            self._record(
                request,
                route,
                number,
                started,
                event="logical",
                outcome=outcome,
                queue=queue,
                failure=error,
                usage=known,
            )

    async def _next(
        self, events: AsyncIterator[StreamEvent], deadline: float, start: float, stats: Attempt
    ) -> StreamEvent:
        content_limit = (
            start + self.limits.first_content
            if stats.last_content_at is None
            else stats.last_content_at + stats.consumer_pause + self.limits.content_idle
        )
        until = min(deadline, content_limit)
        stage = (
            "deadline"
            if until == deadline
            else ("first_content" if stats.last_content_at is None else "read_idle")
        )
        if monotonic() >= until:
            raise GatewayError(
                f"{stage.upper()}_TIMEOUT", stage=stage, retryable=stage != "deadline"
            )
        token = current_attempt.set(stats)
        try:
            event = await self._until(anext(events), until, stage)
        except TimeoutError:
            raise GatewayError(
                f"{stage.upper()}_TIMEOUT", stage=stage, retryable=stage != "deadline"
            ) from None
        finally:
            current_attempt.reset(token)
        payload = event.payload
        if (
            isinstance(payload, ToolCallStart)
            or (isinstance(payload, TextDelta) and payload.text)
            or (isinstance(payload, ToolArgumentsDelta) and payload.fragment)
        ):
            now = monotonic()
            stats.first_content_at = stats.first_content_at or now
            stats.last_content_at = now
            stats.consumer_pause = 0.0
        return event


def _outcome(reason: FinishReason | None) -> str:
    if reason is FinishReason.OUTPUT_LIMIT:
        return "truncated"
    if reason is FinishReason.CANCELLED:
        return "cancelled"
    if reason is FinishReason.ERROR:
        return "failed"
    return "completed"


async def collect_stream(
    gateway: ModelGateway,
    request: ModelRequest,
    *,
    budget: ModelBudget | None = None,
    on_event: Callable[[StreamEvent], None] | None = None,
) -> ModelResponse:
    assembler = StreamAssembler(max_argument_chars=gateway.limits.argument_chars)
    started = monotonic()
    message = None
    stats = _StreamResult()
    async with close_stream(gateway.stream(request, budget=budget, _result=stats)) as events:
        async for event in events:
            message = assembler.push(event)
            if on_event is not None:
                on_event(event)
    if message is None or message.finish_reason is None:
        raise GatewayError("STREAM_INTERRUPTED", stage="stream")
    return ModelResponse(
        message=message,
        finish_reason=message.finish_reason,
        usage=assembler.usage,
        provider_request_id=stats.provider_request_id,
        metadata={"provider_stop_reason": stats.raw_reason},
        model_id=request.model_id,
        duration_seconds=monotonic() - started,
    )
