"""Content-free attempt and logical-request telemetry."""

from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from time import monotonic

from nexus.core.model import ModelRequest, TokenUsage


@dataclass
class Attempt:
    phase: str = "connecting"
    http_status: int | None = None
    provider_request_id: str | None = None
    headers_at: float | None = None
    first_frame_at: float | None = None
    first_content_at: float | None = None
    last_content_at: float | None = None
    consumer_pause: float = 0.0
    raw_reason: str | None = None
    extensions: int = 0
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    reported_total_tokens: int | None = None


current_attempt: ContextVar[Attempt | None] = ContextVar("nexus_model_attempt", default=None)


@dataclass(frozen=True, slots=True)
class Observation:
    event: str
    provider: str
    model: str
    request_id: str
    run_id: str
    session_id: str
    trace_id: str | None
    span_id: str | None
    attempt: int
    duration: float
    queue_seconds: float
    active_requests: int
    outcome: str
    error_code: str | None
    usage: TokenUsage | None
    http_status: int | None
    provider_request_id: str | None
    first_content_seconds: float | None
    headers_seconds: float | None
    first_frame_seconds: float | None
    last_content_seconds: float | None
    finish_reason: str | None
    ignored_extensions: int
    cache_read_tokens: int | None
    cache_creation_tokens: int | None
    reported_total_tokens: int | None
    usage_provenance: str
    recorded_at_utc: str
    started_at_utc: str

    def as_dict(self) -> dict[str, object]:
        record = asdict(self)
        record["usage"] = self.usage.model_dump(mode="json") if self.usage else None
        return record


Observer = Callable[[Observation], None]


def observation(
    request: ModelRequest,
    provider: str,
    number: int,
    started: float,
    *,
    event: str,
    outcome: str,
    queue: float,
    active: int,
    error: str | None = None,
    stats: Attempt | None = None,
    usage: TokenUsage | None = None,
    reason: str | None = None,
) -> Observation:
    trace = request.context.trace
    now = datetime.now(UTC)
    duration = monotonic() - started
    attempt = stats or Attempt()

    def elapsed(value: float | None) -> float | None:
        return None if value is None else value - started

    return Observation(
        event,
        provider,
        request.model_id,
        request.request_id,
        request.context.run_id,
        request.context.session_id,
        trace.trace_id if trace else None,
        trace.span_id if trace else None,
        number,
        duration,
        queue,
        active,
        outcome,
        error,
        usage,
        attempt.http_status,
        attempt.provider_request_id,
        elapsed(attempt.first_content_at),
        elapsed(attempt.headers_at),
        elapsed(attempt.first_frame_at),
        elapsed(attempt.last_content_at),
        reason,
        attempt.extensions,
        attempt.cache_read_tokens,
        attempt.cache_creation_tokens,
        attempt.reported_total_tokens,
        (
            "reported"
            if usage.total_tokens is not None
            else "partial"
            if usage.input_tokens is not None
            or usage.output_tokens is not None
            or usage.cached_input_tokens is not None
            else "unknown"
        )
        if usage is not None
        else "unknown",
        now.isoformat(),
        (now - timedelta(seconds=duration)).isoformat(),
    )


class InMemoryTelemetry:
    def __init__(self, capacity: int = 1024) -> None:
        if capacity < 1:
            raise ValueError("Telemetry capacity must be positive")
        self.records: deque[Observation] = deque(maxlen=capacity)
        self.counters: dict[tuple[str, str, str], int] = {}
        self.totals: dict[str, float] = {}

    def __call__(self, item: Observation) -> None:
        self.records.append(item)
        key = (item.provider, item.event, item.outcome)
        self.counters[key] = self.counters.get(key, 0) + 1
        if item.event == "logical":
            self._add("model_requests_total", 1)
            self._add("model_request_duration", item.duration)
            self._add("model_queue_wait_duration", item.queue_seconds)
            if item.outcome != "completed":
                self._add("model_request_errors_total", 1)
            if item.outcome == "cancelled":
                self._add("model_cancellation_total", 1)
            if item.outcome == "interrupted":
                self._add("model_stream_interrupted_total", 1)
        if item.event == "retry":
            self._add("model_retry_total", 1)
        if item.event == "attempt":
            self._add("model_attempts_total", 1)
            if item.first_content_seconds is not None:
                self._add("model_first_content_latency", item.first_content_seconds)
            if item.usage:
                self._add("model_input_tokens_total", item.usage.input_tokens or 0)
                self._add("model_output_tokens_total", item.usage.output_tokens or 0)
                if item.usage.total_tokens is None:
                    self._add("model_usage_unknown_total", 1)
                if item.usage.cost_microusd is not None:
                    self._add("model_estimated_cost_microusd", item.usage.cost_microusd)
            else:
                self._add("model_usage_unknown_total", 1)
        self.totals["model_active_requests"] = item.active_requests

    def _add(self, metric: str, quantity: float) -> None:
        self.totals[metric] = self.totals.get(metric, 0) + quantity
