"""Versioned lifecycle event envelope with trace correlation."""

from enum import StrEnum

from pydantic import Field

from .errors import LogRecord
from .wire import Count, Identifier, JsonObject, RunContext, Timestamp, TraceContext, Versioned


class EventType(StrEnum):
    RUN_CREATED = "run_created"
    RUN_STATE_CHANGED = "run_state_changed"
    MESSAGE_APPENDED = "message_appended"
    BUDGET_UPDATED = "budget_updated"
    RUN_CANCELLED = "run_cancelled"
    RUN_COMPLETED = "run_completed"
    RUN_FAILED = "run_failed"
    RUNTIME_CONTEXT_BUILT = "runtime_context_built"
    RUNTIME_MODEL_DELTA = "runtime_model_delta"
    RUNTIME_MODEL_COMPLETED = "runtime_model_completed"
    RUNTIME_PROGRESS = "runtime_progress"
    RUNTIME_COMPLETION_EVALUATED = "runtime_completion_evaluated"
    RUNTIME_RELIABILITY_BLOCKED = "runtime_reliability_blocked"
    RUNTIME_PAUSED = "runtime_paused"
    CHECKPOINT_CREATED = "checkpoint_created"
    TOOL_RECEIVED = "tool_received"
    TOOL_VALIDATED = "tool_validated"
    TOOL_VALIDATION_FAILED = "tool_validation_failed"
    TOOL_APPROVAL_REQUIRED = "tool_approval_required"
    TOOL_AUTHORIZED = "tool_authorized"
    TOOL_QUEUED = "tool_queued"
    TOOL_STARTED = "tool_started"
    TOOL_COMPLETED = "tool_completed"
    TOOL_FAILED = "tool_failed"
    TOOL_DENIED = "tool_denied"
    TOOL_CANCELLED = "tool_cancelled"
    TOOL_TIMED_OUT = "tool_timed_out"
    TOOL_OUTCOME_UNKNOWN = "tool_outcome_unknown"


class Event(Versioned):
    event_id: Identifier
    type: EventType
    timestamp: Timestamp
    source: Identifier
    session_id: Identifier
    run_id: Identifier
    correlation_id: Identifier
    trace: TraceContext | None = None
    sequence: Count
    message_id: Identifier | None = None
    tool_call_id: Identifier | None = None
    execution_id: Identifier | None = None
    intent_id: Identifier | None = None
    payload: JsonObject = Field(default_factory=dict)

    def as_log(self) -> LogRecord:
        return LogRecord(
            category="state_change" if self.type is EventType.RUN_STATE_CHANGED else "system",
            code=self.type,
            message_id=self.message_id,
            tool_call_id=self.tool_call_id,
            execution_id=self.execution_id,
            intent_id=self.intent_id,
            context=RunContext(session_id=self.session_id, run_id=self.run_id, trace=self.trace),
        )
