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
